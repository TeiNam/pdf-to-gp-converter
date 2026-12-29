"""타브 없이 오선·코드·가사만 있는 악보(멜로디 악보)를 IR 로 만든다.

기타 파트가 적혀 있지 않으므로 코드명에서 반주를 만든다 (accompaniment).
"""

import re
from itertools import zip_longest

from . import accompaniment, chords, durations, geometry, glyphs, header, marks, smufl, staves, vocal
from .durations import EPSILON

# 아래는 줄 간격의 배수다
CHORD_BAND = 6.5
SYMBOL_BAND = 9.0           # 세뇨·코다와 진행 문구를 찾는 오선 밖 거리
OFF_BEAT_COST = 0.6
NO_NOTE_COST = 0.5
CHORD_GRID = 0.25           # 코드가 바뀔 수 있는 가장 잔 박 (16분음표)
LEAD_REACH = 1.5            # 마디선에 이만큼 붙은 코드는 다음 마디의 것이다
MAX_VOLTA_MEASURES = 32     # 앞 회차가 이어질 수 있는 마디 수
# 메트로놈 표기 — 음표 글자(q=4분, h=2분, e=8분), 점, 숫자
_TEMPO = re.compile(r"([qhe])(\.?)=(\d{2,3})(?!\d)")
_TEMPO_UNITS = {"q": 1.0, "h": 2.0, "e": 0.5}
MAJOR_KEYS = {0: "C", 1: "G", 2: "D", 3: "A", 4: "E", 5: "B", 6: "F#", 7: "C#",
              -1: "F", -2: "Bb", -3: "Eb", -4: "Ab", -5: "Db", -6: "Gb", -7: "Cb"}


def extract_measures(pages, warn, default_sig, tuning, *, style=accompaniment.AUTO,
                     tempo: int | None = None, default_tempo: int = 80) -> dict | None:
    """모든 쪽의 오선을 읽는다. 음이 있는 오선이 없으면 None."""
    collector = vocal.Collector()
    measures: list[dict] = []
    codas: list[tuple[int, float]] = []
    first = None
    time_sig = default_sig
    for geo in pages:
        page_staves = staves.find_staves(geo)
        for staff, below in zip_longest(page_staves, page_staves[1:]):
            bars = staves.find_bars(geo, staff)
            bounds = staves.measure_bounds(geo, staff, bars)
            if not bounds:
                continue
            first = first or (geo, staff)
            opens, closes, dots = staves.repeat_dots(geo, staff, bars)
            raws = collector.add(geo, staff, bounds, len(measures), ignore=dots,
                                 limit=below.top - below.spacing if below else None)
            signatures = marks.detect_time_signatures(
                geo, geometry.System(staff.ys, ()), len(measures), warn)
            doubled = {bar.left for bar in bars if bar.right > bar.left}
            line = []
            for raw in raws:
                x0, x1 = raw.bounds
                # 마디 끝의 예고 박자표는 다음 마디부터다
                last = raw.events[-1].x if raw.events else x1
                while signatures and signatures[0][0] < min(x1, last):
                    time_sig = signatures.pop(0)[1]
                line.append({
                    "index": len(measures) + len(line), "time_sig": list(time_sig),
                    "kind": "chord", "beats": [], "glyphs": [], "chord_row": [],
                    "chord_in_effect": None, "key_fifths": raw.fifths,
                    **({"repeat_open": True} if x0 in opens else {}),
                    **({"repeat_close": True} if x1 in closes else {}),
                    **({"_double_end": True} if x1 in doubled else {}),
                    "_raw": raw, "_spacing": staff.spacing})
            if signatures:
                time_sig = signatures[-1][1]
            voltas, numbers = staves.find_voltas(geo, staff)
            _read_chords(geo, staff, line, numbers)
            codas += _read_directions(geo, staff, line)
            _mark_voltas(voltas, staff, line)
            measures += line
    if not collector.has_notes:
        return None
    _place_codas(measures, codas)
    _extend_voltas(measures)
    _shorten_boundaries(measures, warn)
    extra = collector.finish(measures, warn)
    tempo = tempo or read_tempo(*first)
    _accompany(measures, tuning, style, tempo or default_tempo, warn)
    return {"measures": measures, "extra_lyric_rows": extra, "first": first,
            "tempo": tempo}


# ── 표기 읽기 ────────────────────────────────────────────────────────────────
def _measure_at(line: list[dict], x: float) -> dict:
    """x 가 든 마디. 단의 양 끝 밖이면 첫·끝 마디다."""
    return next((m for m in line if x < m["_raw"].bounds[1]), line[-1])


def _read_chords(geo, staff, line, ignore) -> None:
    system = geometry.System(staff.ys, ())
    for x, text in glyphs._chord_tokens(geo, system, staff.x1 + staff.spacing,
                                        band=CHORD_BAND * staff.spacing,
                                        ignore=ignore):
        # 성질을 모르는 낱말은 코드가 아니라 문구일 수 있다 ('Flute')
        if chords.parse(text) is not None:
            _measure_at(line, x)["chord_row"].append({"x": round(x, 1), "name": text})


def _read_directions(geo, staff, line) -> list[tuple[int, float]]:
    """세뇨와 진행 문구를 마디에 적고, 코다 기호는 (마디, 마디 안 비율) 로 돌려준다."""
    sp = staff.spacing
    codas = []
    rows: dict[int, list] = {}
    for glyph in geo.glyphs:
        if staff.top - SYMBOL_BAND * sp < glyph.y < staff.top + sp:
            name = smufl.name(glyph.char)
            measure = _measure_at(line, glyph.x)
            if name == "segno":
                measure["direction"] = "Segno"
            elif name == "coda":
                x0, x1 = measure["_raw"].bounds
                codas.append((measure["index"], (glyph.x - x0) / (x1 - x0)))
        elif staff.bottom < glyph.y < staff.bottom + SYMBOL_BAND * sp:
            rows.setdefault(round(glyph.y), []).append(glyph)
    for row in rows.values():
        row.sort(key=lambda g: g.x)
        direction, jump = marks.text_directions([{"char": g.char} for g in row])
        measure = _measure_at(line, row[-1].x)
        if direction:
            measure["direction"] = direction
        if jump:
            measure["from_direction"] = jump
    return codas


def _place_codas(measures, codas) -> None:
    """코다 기호가 둘이면 앞은 떠나는 곳(To Coda), 뒤는 도착하는 곳이다."""
    for order, (index, ratio) in enumerate(codas):
        leaving = order == 0 and len(codas) > 1
        if not leaving:
            measures[index]["direction"] = "Coda"
            continue
        # 마디 앞에 찍힌 To Coda 는 앞 마디를 마치고 떠나라는 뜻이다
        source = index - 1 if ratio < marks.DIRECTION_TARGET_RATIO and index else index
        measures[source]["from_direction"] = "Da Coda"


def _mark_voltas(voltas, staff, line) -> None:
    for x0, x1, number in voltas:
        for measure in line:
            a, b = measure["_raw"].bounds
            if x0 - staff.spacing <= (a + b) / 2 <= x1:
                measure["volta"] = number


def _extend_voltas(measures) -> None:
    """짧게 그은 앞 회차 괄호를 닫는 도돌이표까지 늘린다.

    도돌이표 바로 뒤에 다음 회차 괄호가 있으면 그 사이는 모두 앞 회차다. 늘리지 않으면
    두 번째 연주에서 첫 마디만 건너뛰고 나머지를 다시 친다.
    """
    for index, measure in enumerate(measures):
        if "volta" not in measure or measure.get("repeat_close"):
            continue
        ahead = measures[index + 1:index + 1 + MAX_VOLTA_MEASURES]
        stop = next((i for i, m in enumerate(ahead) if m.get("repeat_close")), None)
        if (stop is None or "volta" not in (ahead[stop + 1:stop + 2] or [{}])[0]
                or any(m.get("volta", measure["volta"]) != measure["volta"]
                       or m.get("repeat_open") for m in ahead[:stop + 1])):
            continue
        for following in ahead[:stop + 1]:
            following["volta"] = measure["volta"]


def _shorten_boundaries(measures, warn) -> None:
    """음가 합이 박자표보다 짧은 첫·끝 마디는 못갖춘마디다."""
    for measure in (measures[0], measures[-1]):
        numerator, denominator = measure["time_sig"]
        total = vocal.melody.length_of(measure["_raw"])
        if not total or total >= durations.target_quarters(numerator, denominator) - EPSILON:
            continue
        shorter = total * denominator / 4
        if abs(shorter - round(shorter)) < EPSILON:
            measure["time_sig"] = [round(shorter), denominator]
            warn.add(measure["index"], "pickup_measure",
                     f"음가 합이 {total:g}박뿐인 경계 마디 — 박자표를 "
                     f"{round(shorter)}/{denominator} 로 줄였다")


# ── 반주 ─────────────────────────────────────────────────────────────────────
def _accompany(measures, tuning, style, tempo, warn) -> None:
    """코드 구간을 정하고 구간별 주법으로 기타 beat 을 채운다."""
    breaks = {i for i, measure in enumerate(measures) if i and (
        measures[i - 1].pop("_double_end", False) or measures[i - 1].get("repeat_close")
        or {"repeat_open", "direction"} & measure.keys())}
    measures[-1].pop("_double_end", None)
    styles = (accompaniment.choose_styles(measures, breaks, tempo)
              if style == accompaniment.AUTO else [style] * len(measures))
    current, carried = None, None
    for measure, chosen in zip(measures, styles):
        raw = measure.pop("_raw")
        target = durations.target_quarters(*measure["time_sig"])
        onsets, lead = _chord_onsets(measure, raw, target, measure.pop("_spacing"))
        if carried is not None:
            onsets.setdefault(0.0, carried)
        carried = lead
        onsets.setdefault(0.0, current)
        measure["chord_in_effect"] = current
        times = sorted(onsets)
        segments = []
        for start, stop in zip(times, times[1:] + [target]):
            current = onsets[start]
            voicing = chords.voicing_for(current, tuning) if current else None
            if current and voicing is None:
                warn.add(measure["index"], "unknown_chord",
                         f"{current} — 이 튜닝에서 쓸 보이싱을 모른다")
            segments.append(accompaniment.Segment(start, stop, current, voicing or ()))
        measure["style"] = chosen
        measure["beats"] = accompaniment.play(segments, chosen, measure["time_sig"], tempo)
        x0, x1 = raw.bounds
        for beat in measure["beats"]:
            beat["x"] = round(x0 + (x1 - x0) * beat.pop("start") / target, 2)


def _chord_onsets(measure, raw, target, sp) -> tuple[dict[float, str], str | None]:
    """코드명의 x 를 박 위치로 바꾼다. Returns: (박 → 코드명, 다음 마디로 넘길 코드명)."""
    row = measure["chord_row"]
    numerator, denominator = measure["time_sig"]
    unit = 1.5 if denominator == 8 and numerator % 3 == 0 else 4.0 / denominator
    melody = [beat for beat in measure["melody"] if beat["voice"] == 0]
    if all(beat["rest"] for beat in melody) and len(raw.events) <= 1:
        # 온쉼표 마디에는 기준 삼을 음이 없다 — 코드를 고르게 나눈다
        here = [t for t in row if raw.bounds[1] - t["x"] > LEAD_REACH * sp]
        return ({round(i * target / len(here) / unit) * unit: token["name"]
                 for i, token in enumerate(here)},
                row[-1]["name"] if len(here) < len(row) else None)
    points, time = [], 0.0
    for beat in melody:
        points.append((time, beat["x"]))
        time += durations.quarters_of(beat)
    points.append((target, raw.bounds[1] + sp / 2))
    # 셋잇단 위에서 코드가 바뀌면 남는 길이를 음표로 적을 수 없다 — 16분 격자에만 둔다
    candidates = {t: x + (0 if _on_grid(t, unit) else OFF_BEAT_COST * sp * 1j)
                  for t, x in points if _on_grid(t, CHORD_GRID)}
    for (t0, x0), (t1, x1) in zip(points, points[1:]):
        step = (int(t0 / unit + EPSILON) + 1) * unit
        while step < t1 - EPSILON:
            candidates[step] = x0 + (x1 - x0) * (step - t0) / (t1 - t0) + NO_NOTE_COST * sp * 1j
            step += unit
    onsets, lead = {}, None
    for token in row:
        time = min(candidates, key=lambda t: abs(
            candidates[t].real - token["x"] - sp / 3) + candidates[t].imag)
        if time >= target - EPSILON:
            lead = token["name"]
        else:
            onsets[time] = token["name"]
    return onsets, lead


def _on_grid(time: float, unit: float) -> bool:
    return abs(time / unit - round(time / unit)) < EPSILON


# ── 머리글 ───────────────────────────────────────────────────────────────────
def read_header(geo, staff, fifths: int) -> dict[str, str]:
    """머리글 항목. 조성은 조표가 정하고, 단조라는 말은 글자에서 읽는다."""
    fields = header.header_fields(geo, geometry.System(staff.ys, ()))
    if header.parse_key(fields.get("key", "")) != (fifths, 1):
        fields["key"] = MAJOR_KEYS[fifths]
    return fields


def read_tempo(geo, staff) -> int | None:
    """첫 오선 위의 '♩=92'. 점이 붙은 음표면 4분음표 기준으로 바꾼다."""
    above = sorted((g for g in geo.glyphs if g.y < staff.top), key=lambda g: g.x)
    for anchor in (g for g in above if g.char == "="):
        row = "".join(g.char for g in above if abs(g.y - anchor.y) <= staff.spacing)
        match = _TEMPO.search(row)
        if match:
            note, dot, number = match.groups()
            return round(int(number) * _TEMPO_UNITS[note] * (1.5 if dot else 1.0))
    return None

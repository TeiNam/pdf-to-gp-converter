"""스캔 악보를 IR 로 만든다. 음표는 Audiveris, 글자와 의심스러운 마디는 AI 가 읽는다."""

import collections
import concurrent.futures
import dataclasses
import tempfile
from dataclasses import dataclass
from types import SimpleNamespace

import pymupdf

from . import (accompaniment, ai, chords, durations, leadsheet, marks, musicxml, omr,
               scan_reader, vocal)
from .musicxml import TOLERANCE, ScanMeasure

WORKERS = 6
MAX_VOICES = 2
MAX_PICKUP_UNIT = 32
READ_ATTEMPTS = 2
MAX_FIRST_ENDING = 8                # 도돌이표를 놓쳤다고 볼 1번 괄호의 최대 마디 수


@dataclass(frozen=True)
class ScanScore:
    """읽기가 끝난 악보. 빠르기와 주법만 정하면 IR 이 된다."""
    measures: tuple[ScanMeasure, ...]
    readings: tuple[tuple[int, int, dict], ...]     # (첫 마디, 끝 마디 다음, 한 단의 글자)
    notes: tuple[tuple[int, str, str], ...]         # (마디, 경고 종류, 내용)


def read(document, pages, ask, on_step=lambda _: None) -> ScanScore:
    """곡 하나의 쪽들을 읽는다. `ask` 가 None 이면 음표와 Audiveris 의 코드만 쓴다."""
    with tempfile.TemporaryDirectory() as workdir, pymupdf.open() as excerpt:
        for page in pages:
            excerpt.insert_pdf(document, from_page=page, to_page=page)
        path = f"{workdir}/song.pdf"
        excerpt.save(path)
        on_step(f"음표 인식 ({len(pages)}쪽)")
        staves, scores = omr.recognize(path, workdir, len(pages))
        measures = musicxml.read_measures(scores, staves)
        if not any(b["notes"] for m in measures for v in m.voices for b in v):
            raise omr.OmrUnavailable("오선에서 음표를 찾지 못했습니다")
        if ask is None:
            measures, notes = _expand_rests(measures), []
        else:
            measures, notes = _repair(excerpt, measures, ask, on_step)
        readings = () if ask is None else _read_staves(
            excerpt, measures, staves, ask, on_step, notes)
        measures = _number_voltas(_with_repeats(measures, readings))
    return ScanScore(tuple(measures), tuple(readings), tuple(notes))


# ── 의심스러운 마디 다시 읽기 ────────────────────────────────────────────────
def _is_doubtful(measures: list[ScanMeasure], index: int) -> bool:
    measure = measures[index]
    if index and measure.time_sig != measures[index - 1].time_sig:
        return True                     # 박자표를 잘못 읽으면 합이 맞아도 틀린 마디다
    voices = _main_voices(measure)
    if not voices:
        return measure.rests == 1 and not measure.voices
    return not _is_whole_rest(voices[0]) and abs(
        musicxml.voice_length(voices[0]) - measure.target) > TOLERANCE


def _repair(document, measures, ask, on_step) -> tuple[list[ScanMeasure], list]:
    doubtful = [i for i in range(len(measures)) if _is_doubtful(measures, i)]
    if doubtful:
        on_step(f"의심스러운 마디 {len(doubtful)}개 다시 읽기")
    answers = _reread(document, {i: measures[i] for i in doubtful}, ask)
    merged = {i: _joined(measures[i], measures[i + 1]) for i, answer in answers.items()
              if isinstance(answer, dict) and answer.get("merge_next") is True
              and i + 1 < len(measures) and measures[i].staff == measures[i + 1].staff}
    second = _reread(document, merged, ask)
    result, notes, carried, skip = [], [], None, False
    for index, measure in enumerate(measures):
        if skip:
            skip = False
            continue
        answer = answers.get(index)
        if index in merged and _is_reading(second[index]):
            measure, answer, skip = merged[index], second[index], True
        if carried is not None:
            measure = dataclasses.replace(measure, x0=carried)
            carried = None
        if (isinstance(answer, dict) and answer.get("empty") is True
                and not any(b["notes"] for v in measure.voices for b in v)):
            carried = measure.x0        # 음자리표뿐인 자리 — 다음 마디의 머리다
            continue
        number = len(result)
        if _is_reading(answer):
            fixed = _applied(measure, answer)
            if musicxml.to_text(fixed.voices) != musicxml.to_text(measure.voices):
                notes.append((number + answer["rests"] - 1, "scan_reread",
                              "그림을 다시 읽어 고친 마디"))
            result += _expand_rests([fixed])
        else:
            if index in answers:
                reason = answer if isinstance(answer, str) else "음표가 있는데 비었다고 답했다"
                notes.append((number, "melody_mismatch", f"선율: 마디를 확정하지 못했다 ({reason})"))
            result += _expand_rests([measure])
    return result, notes


def _is_reading(answer) -> bool:
    return isinstance(answer, dict) and "voices" in answer


def _reread(document, wanted: dict[int, ScanMeasure], ask) -> dict[int, dict | str]:
    """마디마다 답 또는 실패 이유. 그림은 미리 만든다 — PyMuPDF 는 스레드에 안전하지 않다."""
    images = {i: scan_reader.measure_image(document[m.staff.page], m)
              for i, m in wanted.items()}

    def one(index: int) -> dict | str:
        note = ""
        for _ in range(READ_ATTEMPTS):
            try:
                return scan_reader.reread_measure(ask, images[index], wanted[index], note)
            except ValueError as exc:
                note = f"직전 답은 쓸 수 없었다: {exc}"
            except ai.AiUnavailable as exc:
                return str(exc)
        return note

    with concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
        return dict(zip(wanted, pool.map(one, wanted)))


def _joined(left: ScanMeasure, right: ScanMeasure) -> ScanMeasure:
    return dataclasses.replace(
        left, x1=right.x1, voices=(*left.voices, *right.voices),
        repeat_close=right.repeat_close, double_end=right.double_end,
        volta_stop=right.volta_stop, graces=left.graces + right.graces)


def _applied(measure: ScanMeasure, answer: dict) -> ScanMeasure:
    measure = dataclasses.replace(measure, time_sig=answer["time_sig"], rests=answer["rests"])
    measure = musicxml.replace_voices(measure, answer["voices"])
    if answer["pickup"]:
        measure = _shortened(measure, musicxml.voice_length(measure.voices[0]))
    return measure


def _shortened(measure: ScanMeasure, length) -> ScanMeasure:
    """못갖춘마디의 박자표를 실제 길이로 줄인다."""
    unit = measure.time_sig[1]
    while (length * unit / 4).denominator != 1 and unit < MAX_PICKUP_UNIT:
        unit *= 2
    count = length * unit / 4
    return (dataclasses.replace(measure, time_sig=(int(count), unit))
            if count.denominator == 1 and count else measure)


def _expand_rests(measures) -> list[ScanMeasure]:
    """여러 마디 쉼표를 편다. 뒤따르는 음은 마지막 마디의 것이다."""
    result = []
    for measure in measures:
        extra = measure.rests - 1
        width = (measure.x1 - measure.x0) * 0.6 / max(extra, 1)
        for i in range(extra):
            result.append(dataclasses.replace(
                measure, voices=(), rests=1, x0=measure.x0 + width * i,
                x1=measure.x0 + width * (i + 1), repeat_open=measure.repeat_open and i == 0,
                repeat_close=False, double_end=False, volta_stop=False,
                volta_start=measure.volta_start and i == 0))
        result.append(dataclasses.replace(
            measure, rests=1, x0=measure.x0 + (width * extra if extra else 0),
            repeat_open=measure.repeat_open and not extra,
            volta_start=measure.volta_start and not extra))
    return result


def _with_repeats(measures: list[ScanMeasure], readings) -> list[ScanMeasure]:
    """도돌이표와 회차 괄호는 그림에서 읽은 것이 낫다 — Audiveris 는 점을 자주 놓친다."""
    result = list(measures)
    for first, last, reading in readings:
        found = set(reading["repeats"])
        for index in range(first, last):
            result[index] = dataclasses.replace(
                measures[index], repeat_open=(index + 1, "open") in found,
                repeat_close=(index + 1, "close") in found,
                volta_start=(index + 1, "ending") in found)
    return result


def _number_voltas(measures: list[ScanMeasure]) -> list[ScanMeasure]:
    """회차 괄호의 번호와 범위. 1번은 닫는 도돌이표까지, 바로 뒤가 2번이다.

    Audiveris 는 괄호의 번호를 자주 틀리고 끝을 놓친다. 순서는 틀릴 수 없다.
    """
    voltas: dict[int, int] = {}
    closes = {i for i, m in enumerate(measures) if m.repeat_close}
    starts = [i for i, m in enumerate(measures) if m.volta_start]
    for start, following in zip(starts, [*starts[1:], None]):
        if start in voltas:
            continue
        end = min(start + leadsheet.MAX_VOLTA_MEASURES, len(measures))
        close = next((i for i in range(start, end) if i in closes), None)
        if following is not None and (close is None or following <= close):
            if following - start > MAX_FIRST_ENDING:
                continue
            close = following - 1       # 괄호가 잇달아 있으면 그 사이는 도돌이표다
            closes.add(close)
        if close is None:
            continue
        voltas.update(dict.fromkeys(range(start, close + 1), 1))
        if close + 1 < len(measures):
            voltas[close + 1] = 2
    return [dataclasses.replace(m, volta=voltas.get(i), repeat_close=i in closes)
            for i, m in enumerate(measures)]


# ── 단마다 글자 읽기 ─────────────────────────────────────────────────────────
def _by_staff(measures) -> list[tuple[int, int]]:
    edges = [i for i, m in enumerate(measures) if not i or m.staff != measures[i - 1].staff]
    return list(zip(edges, [*edges[1:], len(measures)]))


def _read_staves(document, measures, staves, ask, on_step, notes):
    spans = _by_staff(measures)
    on_step(f"코드와 가사 읽기 ({len(spans)}단)")
    calls = []
    for first, last in spans:
        staff = measures[first].staff
        below = next((s for s in staves if s.page == staff.page and s.top > staff.bottom), None)
        events = _events(measures[first:last])
        bars = [(i + 1, measures[i].x0) for i in range(first, last)]
        calls.append((scan_reader.staff_image(document[staff.page], staff, below, events, bars),
                      len(events), [number for number, _ in bars]))

    def one(call) -> dict | str:
        try:
            return scan_reader.read_staff(ask, *call)
        except ai.AiUnavailable as exc:
            return str(exc)

    with concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
        answers = list(pool.map(one, calls))
    readings = []
    for (first, last), answer in zip(spans, answers):
        if isinstance(answer, str):
            notes.append((first, "ai_batch_failed", f"코드와 가사를 읽지 못했다: {answer}"))
            continue
        if answer["dropped"]:
            notes.append((first, "scan_unread", "쓸 수 없는 값을 뺐다: "
                          + ", ".join(answer["dropped"])))
        # 다시 읽은 마디는 사선을 이미 쉼표로 적었다 — 섞여 있는 음을 지우지 않는다
        strum = [n for n in answer["strum"] if not measures[n - 1].fixed]
        readings.append((first, last, {**answer, "strum": strum}))
    return readings


def _events(measures) -> list[dict]:
    """번호를 붙일 첫 성부의 음과 쉼표."""
    return [beat for measure in measures for beat in _beats(measure)[0]]


# ── IR ───────────────────────────────────────────────────────────────────────
def _main_voices(measure: ScanMeasure) -> list[tuple[dict, ...]]:
    sounding = [v for v in measure.voices if any(b["notes"] for b in v)]
    if measure.fixed:
        return sounding or list(measure.voices[:1])
    # 오래 울리는 성부가 선율이다. 같으면 음이 많은 쪽 — 베이스는 한 음을 끈다
    return sorted(sounding, key=lambda v: (
        -sum(musicxml.length_of(b) for b in v if b["notes"]),
        -sum(bool(b["notes"]) for b in v)))[:MAX_VOICES]


def _is_whole_rest(voice) -> bool:
    return not any(b["notes"] for b in voice) and any(b["whole"] for b in voice)


def _rests(length, x: float) -> list[dict]:
    return [{"x": x, "duration": d.value, "dotted": d.dotted,
             "tuplet": list(d.tuplet) if d.tuplet else None, "rest": True, "lyric": None,
             "notes": []} for d in durations.rest_durations(float(length))]


def _beats(measure: ScanMeasure) -> list[list[dict]]:
    """성부마다 마디를 쉼표로 채운 beat 목록. 적어도 하나를 준다."""
    voices = [v for v in _main_voices(measure) if not _is_whole_rest(v)]
    if not voices:
        return [_rests(measure.target, (measure.x0 + measure.x1) / 2)]
    result = []
    for voice in voices:
        time, beats = 0, []
        for beat in sorted(voice, key=lambda b: b["onset"]):
            if beat["onset"] - time > TOLERANCE:
                beats += _rests(beat["onset"] - time, beat["x"] - measure.staff.spacing)
                time = beat["onset"]
            beats.append({k: v for k, v in beat.items() if k not in ("onset", "whole")})
            time += musicxml.length_of(beat)
        if measure.target - time > TOLERANCE:
            beats += _rests(measure.target - time, beats[-1]["x"] + measure.staff.spacing)
        result.append(beats)
    return result


def to_ir(score: ScanScore, warn, *, title: str, artist: str, credits: dict, tuning,
          capo: int = 0, style: str = accompaniment.AUTO, tempo: int,
          tempo_source: str) -> dict:
    measures = [_measure_ir(i, m) for i, m in enumerate(score.measures)]
    for index, kind, detail in score.notes:
        warn.add(index, kind, detail)
    codas: list[tuple[int, float]] = []
    if score.readings:
        for first, last, reading in score.readings:
            codas += _apply_reading(measures[first:last], reading, warn)
    else:
        for measure, scan in zip(measures, score.measures):
            measure["chord_row"] = [{"x": round(x, 1), "name": name} for x, name in scan.chords
                                    if chords.parse(name) is not None]
    leadsheet._place_codas(measures, codas)
    vocal._drop_broken_ties(measures, warn)
    extra = vocal._extra_rows(measures)
    for measure in measures:
        for beat in measure["melody"]:
            beat.pop("verses", None)
    leadsheet._accompany(measures, tuning, style, tempo, warn)
    ir = {
        "title": title, "artist": artist, "tempo": tempo, "tempo_source": tempo_source,
        "credits": credits, "key": leadsheet.MAJOR_KEYS.get(score.measures[0].fifths, "C"),
        "rhythm": "", "tuning": list(tuning), "capo": capo, "measures": measures,
        "warnings": warn.items,
    }
    return {**ir, "extra_lyric_rows": extra} if extra else ir


def _measure_ir(index: int, measure: ScanMeasure) -> dict:
    melody = [{**beat, "voice": voice, "notes": [dict(n) for n in beat["notes"]]}
              for voice, beats in enumerate(_beats(measure)) for beat in beats]
    return {
        "index": index, "time_sig": list(measure.time_sig), "kind": "chord", "beats": [],
        "glyphs": [], "chord_row": [], "chord_in_effect": None,
        "key_fifths": measure.fifths, "melody": melody,
        **({"repeat_open": True} if measure.repeat_open else {}),
        **({"repeat_close": True} if measure.repeat_close else {}),
        **({"_double_end": True} if measure.double_end else {}),
        **({"volta": measure.volta} if measure.volta else {}),
        "_raw": SimpleNamespace(bounds=(measure.x0, measure.x1), events=[
            SimpleNamespace(x=b["x"]) for b in melody if b["voice"] == 0]),
        "_spacing": measure.staff.spacing,
    }


def _apply_reading(measures: list[dict], reading: dict, warn) -> list[tuple[int, float]]:
    """한 단의 글자를 마디에 적고 코다의 (마디, 마디 안 비율)을 돌려준다."""
    events = [(m, b) for m in measures for b in m["melody"] if b["voice"] == 0]
    for number, name in reading["chords"]:
        measure, beat = events[number]
        measure["chord_row"].append({"x": round(beat["x"], 1), "name": name})
    codas = []
    for number, kind in reading["signs"]:
        measure, beat = events[number]
        x0, x1 = measure["_raw"].bounds
        if kind == "segno":
            measure["direction"] = "Segno"
        elif kind == "coda":
            codas.append((measure["index"], (beat["x"] - x0) / (x1 - x0)))
        elif kind == "To Coda":
            measure["from_direction"] = "Da Coda"
        else:
            direction, jump = marks.text_directions([{"char": kind}])
            if direction:
                measure["direction"] = direction
            if jump:
                measure["from_direction"] = jump
    crowded = collections.Counter()
    for verse, row in enumerate(reading["verses"]):
        for number, syllable in sorted(row.items()):
            target = _sung_event(events, number)
            if target is None:
                warn.add(events[number][0]["index"], "lyric_lost", f"음이 없는 자리의 가사 {syllable!r}")
                continue
            sung = events[target][1].setdefault("verses", {})
            crowded[events[target][0]["index"]] += verse in sung
            sung[verse] = sung.get(verse, "") + syllable
    for index, count in crowded.items():
        if count:
            warn.add(index, "lyric_crowding", f"음절 {count}개가 앞 음절과 같은 음에 묶였다")
    for _, beat in events:
        beat["lyric"] = beat.get("verses", {}).get(0)
    for measure in measures:
        if measure["index"] + 1 in reading["strum"]:
            target = durations.target_quarters(*measure["time_sig"])
            measure["melody"] = [{**beat, "voice": 0} for beat in _rests(
                target, sum(measure["_raw"].bounds) / 2)]
    return codas


def _sung_event(events, number: int) -> int | None:
    """가사가 붙을 수 있는 음 — 쉼표나 붙임줄로 이어진 음이면 바로 앞 음이 품는다."""
    return next((i for i in range(number, -1, -1) if vocal._sung(events[i][1])), None)

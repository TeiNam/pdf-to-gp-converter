"""오선의 선율을 읽는다 — 음높이·음가·임시표·붙임줄.

음가는 음표 머리·빔·꼬리·점이 모두 말해 주므로 x 간격으로 추측하지 않는다. 마디 합이
박자표와 다를 때만 셋잇단·다른 성부를 시도하고, 그래도 안 맞으면 x 간격으로 맞춘 뒤
`melody_mismatch` 경고를 남긴다.
"""

from dataclasses import dataclass, field
from itertools import product

from . import durations, smufl
from .durations import EPSILON, LegalDuration
from .staves import Staff

# 음자리표 → 맨 아랫줄의 온음계 위치 (C0 = 0, 옥타브마다 7)
CLEF_BOTTOM_STEP = {"gClef": 30, "gClef8vb": 23, "fClef": 18, "cClef": 24}
_SEMITONES = (0, 2, 4, 5, 7, 9, 11)
_ACCIDENTALS = {"accidentalSharp": 1, "accidentalFlat": -1, "accidentalNatural": 0}
_SHARP_ORDER = (3, 0, 4, 1, 5, 2, 6)        # F C G D A E B
_HEAD_QUARTERS = {"noteheadWhole": 1, "noteheadHalf": 2,
                  "noteheadBlack": 4, "noteheadXBlack": 4}
_REST_VALUES = {"restWhole": 1, "restHalf": 2, "restQuarter": 4,
                "rest8th": 8, "rest16th": 16, "rest32nd": 32}
# 꾸밈음은 보통 음의 60~65%, 작은 음표(cue)는 80% 크기다
GRACE_SIZE_RATIO = 0.75
CUE_SIZE_RATIO = 0.92
# 아래는 모두 줄 간격의 배수다
HEAD_REACH = 7.0            # 덧줄 음까지 찾는 오선 밖 거리
STEM_X_SLACK = 0.15
STEM_Y_SLACK = 0.7
MIN_STEM = 1.2
DOT_REACH = 1.9
ACCIDENTAL_REACH = 1.2      # 이보다 멀면 조표다
CURVE_X_SLACK = 1.3
CURVE_Y_REACH = 3.0
# 두 성부로 가를 때 쉼표를 나눠 볼 최대 개수 — 넘으면 조합을 다 보지 않는다
MAX_SPLIT_RESTS = 8


@dataclass
class Head:
    x: float
    x_end: float
    y: float
    step: int
    alter: int
    dead: bool


@dataclass
class Event:
    x: float
    x_end: float
    duration: LegalDuration | None
    heads: list[Head] = field(default_factory=list)
    size: float = 0.0
    stem_up: bool | None = None
    whole_rest: bool = False
    y: float = 0.0
    tied: set[int] = field(default_factory=set)      # 앞 음에서 이어진 step


@dataclass
class RawMeasure:
    bounds: tuple[float, float]
    events: list[Event]
    marks: list[float]              # 셋잇단 '3' 의 x
    fifths: int
    middle: float = 0.0             # 오선 가운데 줄의 y
    graces: int = 0


@dataclass
class ReaderState:
    """오선이 바뀌어도 이어지는 것."""

    clef: str = "gClef"
    fifths: int = 0
    dangling: Event | None = None   # 오선 끝을 넘어가는 붙임줄의 음


def pitch_of(step: int, alter: int) -> int:
    return 12 * (step // 7 + 1) + _SEMITONES[step % 7] + alter


def key_alterations(fifths: int) -> dict[int, int]:
    """조표가 바꾸는 음이름 → 반음."""
    if fifths >= 0:
        return {letter: 1 for letter in _SHARP_ORDER[:fifths]}
    return {letter: -1 for letter in _SHARP_ORDER[::-1][:-fifths]}


def read_staff(geo, staff: Staff, bounds, state: ReaderState, *,
               limit: float | None = None, ignore=frozenset()) -> list[RawMeasure]:
    """오선 하나를 마디별로 읽는다. `state` 를 다음 오선을 위해 갱신한다."""
    sp = staff.spacing
    low = staff.bottom + HEAD_REACH * sp
    low = min(low, limit) if limit is not None else low
    glyphs = [g for g in geo.glyphs if staff.top - HEAD_REACH * sp < g.y < low
              and g not in ignore]
    named = [(g, smufl.name(g.char)) for g in glyphs]
    heads = [g for g, name in named if name in _HEAD_QUARTERS]
    if not heads and not any(name in _REST_VALUES for _, name in named):
        return [RawMeasure(b, [], [], state.fifths) for b in bounds]
    normal = _common_size(heads) or _common_size(glyphs)
    clefs = sorted((g.x, name) for g, name in named if name in CLEF_BOTTOM_STEP)
    dots = [g for g, name in named if name == "augmentationDot"]
    accidentals = [(g, _ACCIDENTALS[name]) for g, name in named if name in _ACCIDENTALS]
    inline = {a: head for a, _ in accidentals for head in heads
              if abs(a.y - head.y) <= sp / 3
              and -1 <= head.x - a.x_end <= ACCIDENTAL_REACH * sp}
    signature = [(a, alter) for a, alter in accidentals if a not in inline
                 and staff.top - sp <= a.y <= staff.bottom + sp and a.size >= CUE_SIZE_RATIO * normal]
    edges = [x for bound in bounds for x in bound]
    stems = [v for v in geo.vlines if v.y1 - v.y0 >= MIN_STEM * sp
             and all(abs(v.x - x) > 0.5 for x in edges)]

    def clef_at(x):
        return next((name for cx, name in reversed(clefs) if cx < x), state.clef)

    fifths = _signature_fifths([s for s in signature if s[0].x < _first_x(
        heads, named, bounds[0])]) or 0
    measures = []
    for index, (x0, x1) in enumerate(bounds):
        inside = [g for g in heads if x0 <= g.x < x1]
        rests = [(g, name) for g, name in named if name in _REST_VALUES and x0 <= g.x < x1]
        first = min([g.x for g in inside] + [g.x for g, _ in rests], default=x1)
        if index:
            changed = _signature_fifths(
                [s for s in signature if x0 <= s[0].x < first])
            fifths = fifths if changed is None else changed
        altered = {}
        key = key_alterations(fifths)
        read = {}
        for head in sorted(inside, key=lambda g: g.x):
            bottom = CLEF_BOTTOM_STEP[clef_at(head.x)]
            step = bottom + round((staff.bottom - head.y) / (sp / 2))
            for accidental, alter in accidentals:
                if inline.get(accidental) is head:
                    altered[step] = alter
            read[head] = Head(head.x, head.x_end, head.y, step,
                              altered.get(step, key.get(step % 7, 0)),
                              smufl.name(head.char) == "noteheadXBlack")
        full = [g for g in inside if g.size >= GRACE_SIZE_RATIO * normal]
        events = _note_events(geo, staff, full, read, stems, dots, glyphs)
        for glyph, name in rests:
            events.append(Event(
                glyph.x, glyph.x_end, _legal(_REST_VALUES[name], _dot_count(glyph, dots, sp)),
                size=normal, whole_rest=name == "restWhole", y=glyph.y))
        events.sort(key=lambda e: e.x)
        measures.append(RawMeasure(
            (x0, x1), events, _triplet_marks(glyphs, staff, events), fifths,
            middle=(staff.top + staff.bottom) / 2, graces=len(inside) - len(full)))
        # 마디 끝의 예고 조표는 다음 마디부터 적용된다
        coming = _signature_fifths(
            [s for s in signature if s[0].x < x1 and events and s[0].x > events[-1].x])
        fifths = fifths if coming is None else coming
    _tie_events(geo, staff, [e for m in measures for e in m.events], state)
    state.clef = clefs[-1][1] if clefs else state.clef
    state.fifths = fifths
    return measures


def _common_size(glyphs) -> float:
    sizes = [g.size for g in glyphs]
    return max(set(sizes), key=lambda s: (sizes.count(s), s)) if sizes else 0.0


def _first_x(heads, named, bounds) -> float:
    return min([g.x for g in heads if g.x >= bounds[0]]
               + [g.x for g, name in named if name in _REST_VALUES and g.x >= bounds[0]],
               default=bounds[1])


def _signature_fifths(found) -> int | None:
    """조표 기호들이 말하는 # 개수(음수면 b). 기호가 없으면 None."""
    if not found:
        return None
    return sum(alter for _, alter in found)


def _dot_count(glyph, dots, sp) -> int:
    return len({round(d.x, 1) for d in dots
                if -0.5 <= d.x - glyph.x_end <= DOT_REACH * sp and abs(d.y - glyph.y) <= sp})


def _legal(value: int, dots: int) -> LegalDuration | None:
    """음표 모양과 점으로 정한 길이. 겹점은 GP5 에 자리가 없다."""
    if dots > 1:
        return None
    return LegalDuration(value, bool(dots), 4.0 / value * (1.5 if dots else 1.0))


def _note_events(geo, staff, heads, read, stems, dots, glyphs) -> list[Event]:
    """기둥을 공유하는 머리를 한 화음으로 묶고 음가를 읽는다."""
    sp = staff.spacing
    largest = max((h.size for h in heads), default=0.0)
    groups: dict = {}
    for head in heads:
        touching = [v for v in stems
                    if head.x - STEM_X_SLACK * sp <= v.x <= head.x_end + STEM_X_SLACK * sp
                    and v.y0 - STEM_Y_SLACK * sp <= head.y <= v.y1 + STEM_Y_SLACK * sp]
        if smufl.name(head.char) == "noteheadWhole":
            touching = []
        # 위 기둥은 머리 오른쪽, 아래 기둥은 왼쪽에 붙는다 — 바짝 붙은 옆 음의 기둥을 피한다
        stem = min(touching, key=lambda v: abs(v.x - (
            head.x_end if head.y - v.y0 > v.y1 - head.y else head.x)), default=None)
        # 기둥을 나눠 써도 크기나 머리 모양이 다르면 다른 성부의 음이다
        kind = (head.size >= CUE_SIZE_RATIO * largest,
                _HEAD_QUARTERS[smufl.name(head.char)])
        key = (*kind, "stem", round(stem.x)) if stem else (*kind, "x", round(head.x / sp))
        groups.setdefault(key, (stem, []))[1].append(head)
    events = []
    for stem, members in groups.values():
        value = _HEAD_QUARTERS[smufl.name(members[0].char)]
        stem_up = None
        if stem is not None:
            middle = sum(h.y for h in members) / len(members)
            stem_up = abs(stem.y0 - middle) > abs(stem.y1 - middle)
            if value == 4:
                value *= 2 ** _beam_levels(geo, glyphs, stem, stem_up, sp)
        events.append(Event(
            min(h.x for h in members), max(h.x_end for h in members),
            _legal(value, max(_dot_count(h, dots, sp) for h in members)),
            # 두 절의 음이 겹쳐 찍히면 같은 자리에 머리가 둘이다
            list({read[h].step: read[h] for h in members}.values()), max(h.size for h in members), stem_up))
    return events


def _beam_levels(geo, glyphs, stem, stem_up, sp) -> int:
    """기둥 끝에 쌓인 빔 또는 꼬리의 수."""
    end = stem.y0 if stem_up else stem.y1
    levels: list[float] = []
    for distance in sorted(abs(b.y_at(stem.x) - end) for b in geo.beams
                           if b.x0 - STEM_X_SLACK * sp - 0.3 <= stem.x <= b.x1 + STEM_X_SLACK * sp + 0.3
                           and stem.y0 - sp <= b.y_at(stem.x) <= stem.y1 + sp):
        if distance > (levels[-1] if levels else 0) + 1.2 * sp:
            break
        if not levels or distance - levels[-1] > 0.3 * sp:
            levels.append(distance)
    flags = [(ord(g.char) - smufl.FLAG[0]) // 2 + 1 for g in glyphs
             if smufl.in_range(g.char, smufl.FLAG) and abs(g.x - stem.x) <= 0.4 * sp
             and stem.y0 - sp <= g.y <= stem.y1 + sp]
    return min(4, max(len(levels), max(flags, default=0)))


def _triplet_marks(glyphs, staff, events) -> list[float]:
    """외따로 놓인 '3'. 마디 번호나 코드명 속 숫자는 이웃 글자가 있거나 음보다 앞이다."""
    if not events:
        return []
    sp = staff.spacing
    marks = []
    for glyph in glyphs:
        if glyph.char not in ("3", chr(0xE883)) or not (
                events[0].x <= glyph.x <= events[-1].x_end + 2 * sp):
            continue
        beside = any(g is not glyph and abs(g.y - glyph.y) < sp / 2
                     and not smufl.in_range(g.char, smufl.PRIVATE_USE)
                     and -sp / 2 < max(g.x - glyph.x_end, glyph.x - g.x_end) < sp / 2
                     for g in glyphs)
        if not beside:
            marks.append((glyph.x + glyph.x_end) / 2)
    return marks


def _tie_events(geo, staff, events: list[Event], state: ReaderState) -> None:
    """같은 자리의 이웃한 두 음을 잇는 곡선은 붙임줄이다. 다른 높이면 이음줄이라 둔다."""
    sp = staff.spacing
    curves = [c for c in geo.curves if staff.top - HEAD_REACH * sp < c.y0
              < staff.bottom + HEAD_REACH * sp]

    def leaves(curve, head):
        return (head.x - sp / 3 <= curve.x0 <= head.x_end + CURVE_X_SLACK * sp
                and abs(curve.y0 - head.y) <= CURVE_Y_REACH * sp)

    def arrives(curve, head):
        return (head.x - CURVE_X_SLACK * sp <= curve.x1 <= head.x_end + sp / 3
                and abs(curve.y1 - head.y) <= CURVE_Y_REACH * sp)

    def join(before, after, connected):
        for head in after.heads:
            source = next((h for h in before.heads if h.step == head.step), None)
            if source is not None and connected(source, head):
                after.tied.add(head.step)
                head.alter = source.alter       # 임시표는 붙임줄을 따라 마디를 넘는다

    if state.dangling is not None and events and events[0].heads:
        join(state.dangling, events[0], lambda _, __: True)
    for before, after in zip(events, events[1:]):
        if before.heads and after.heads:
            join(before, after, lambda a, b: any(
                leaves(c, a) and arrives(c, b) for c in curves))
    last = events[-1] if events else None
    hanging = last is not None and any(
        leaves(c, h) and c.x1 > staff.x1 - 3 * sp for c in curves for h in last.heads)
    state.dangling = last if hanging else None


# ── 마디 합 맞추기 ───────────────────────────────────────────────────────────
def length_of(raw: RawMeasure) -> float | None:
    """음가를 그대로 더한 길이(박). 모르는 음가가 있으면 None."""
    if any(e.duration is None or e.whole_rest for e in raw.events):
        return None
    return sum(e.duration.quarters for e in raw.events)


def fit_measure(raw: RawMeasure, target: float) -> tuple[list[dict], str | None]:
    """마디를 beat 목록으로. Returns: (beat 목록, 못 맞춘 이유 | None)."""
    events = raw.events
    sounding = [e for e in events if e.heads]
    if not sounding and (len(events) <= 1 or all(e.whole_rest for e in events)):
        return [_beat(raw.bounds[0], d, None) for d in durations.rest_durations(target)], None
    fitted = _exact(events, raw, target)
    voices = [(events, fitted)] if fitted is not None else _split_voices(raw, target)
    if voices:
        lost = (sum(len(e.heads) for e in events)
                - sum(len(e.heads) for voice, _ in voices for e in voice))
        return ([{**_beat(e.x, d, e), "voice": number}
                 for number, (voice, lengths) in enumerate(voices)
                 for e, d in zip(voice, lengths)],
                f"겹친 두 성부 중 하나만 옮겼다 (음 {lost}개 제외)" if lost else None)
    total = length_of(raw)
    if total is not None and total < target - EPSILON:
        try:
            rests = durations.rest_durations(target - total)
        except ValueError:
            rests = None
        if rests is not None:
            beats = [_beat(e.x, e.duration, e) for e in events]
            return (beats + [_beat(raw.bounds[1], d, None) for d in rests],
                    f"음가 합 {total:g}박이 {target:g}박보다 짧아 뒤를 쉼표로 채웠다")
    xs = [e.x for e in events]
    fitted, _ = durations.fit_durations(
        durations.proportions(xs, raw.bounds[1], target), target)
    return ([_beat(e.x, d, e) for e, d in zip(events, fitted)],
            f"음가 합이 {target:g}박과 달라 x 간격으로 추정했다")


def _split_voices(raw: RawMeasure, target: float) -> list[tuple[list[Event], list]]:
    """겹친 두 성부를 기둥 방향이나 음표 크기로 가른다. 음이 많은 쪽이 첫 성부다.

    쉼표는 어느 성부 것인지 적혀 있지 않다 — 두 성부가 모두 마디를 꼭 채우는 나눔을
    찾고, 여럿이면 위 성부의 쉼표가 위에 놓인 쪽을 고른다. 한 성부만 맞으면 그것만 준다.
    """
    notes = [e for e in raw.events if e.heads]
    rests = [e for e in raw.events if not e.heads]
    if len(rests) > MAX_SPLIT_RESTS:
        return []
    largest = max(e.size for e in notes)
    best: tuple[tuple, list] | None = None
    for is_upper in (lambda e: e.size >= CUE_SIZE_RATIO * largest,
                     lambda e: e.stem_up is not False, lambda e: e.stem_up is True):
        parts = [[e for e in notes if is_upper(e)], [e for e in notes if not is_upper(e)]]
        if not all(parts):
            continue
        for sides in product((0, 1), repeat=len(rests)):
            voices = []
            for side, part in enumerate(parts):
                voice = sorted(part + [r for r, s in zip(rests, sides) if s == side],
                               key=lambda e: e.x)
                lengths = _exact(voice, raw, target)
                if lengths is not None and all(
                        b.x - a.x > 1 for a, b in zip(voice, voice[1:])):
                    voices.append((voice, lengths))
            if not voices:
                continue
            misplaced = sum((r.y > raw.middle) != bool(s) for r, s in zip(rests, sides))
            kept = sum(len(e.heads) for voice, _ in voices for e in voice)
            rank = (-kept, misplaced)
            if best is None or rank < best[0]:
                best = rank, sorted(voices, key=lambda v: -sum(bool(e.heads) for e in v[0]))
    return best[1] if best else []


def _exact(events, raw, target) -> list[LegalDuration] | None:
    if not events or any(e.duration is None or e.whole_rest for e in events):
        return None
    pins = {i: e.duration for i, e in enumerate(events)}
    total = sum(d.quarters for d in pins.values())
    if abs(total - target) < EPSILON:
        return list(pins.values())
    if total < target or not raw.marks or len(events) < 2:
        return None
    props = durations.proportions([e.x for e in events], raw.bounds[1], target)
    for size in (3, 5):
        windows = []
        for mark in raw.marks:
            count = min(size, len(events))
            start = min(range(len(events) - count + 1), key=lambda i: abs(
                (events[i].x + events[i + count - 1].x_end) / 2 - mark))
            windows.append(tuple(range(start, start + count)))
        fitted, exact, _ = durations.fit_with_triplets(props, target, pins, set(), windows)
        if exact:
            return fitted
    return None


def _beat(x: float, duration: LegalDuration, event: Event | None) -> dict:
    heads = event.heads if event is not None else []
    return {
        "x": round(x, 2), "duration": duration.value, "dotted": duration.dotted,
        "tuplet": list(duration.tuplet) if duration.tuplet else None,
        "rest": not heads, "lyric": None, "voice": 0,
        "notes": [{"pitch": pitch_of(h.step, h.alter), "tie": h.step in event.tied,
                   "dead": h.dead} for h in heads],
    }

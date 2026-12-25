"""코드명만 있는 자리의 기타 반주 — 핑거스타일과 스트로크를 구간별로 나눈다.

멜로디 악보에는 기타 파트가 없으므로 여기서 만드는 것은 편곡이지 옮겨 적기가 아니다.
패턴은 같은 편곡자의 타브 악보(`나는반딧불`)에서 가져왔다 — 절은 8분 아르페지오, 선율이
높아지는 후렴은 2·4박에 악센트를 둔 16비트 스트로크다.
"""

from dataclasses import dataclass

from . import durations
from .durations import EPSILON

FINGER, STRUM, HOLD, AUTO = "finger", "strum", "hold", "auto"
STYLES = (AUTO, FINGER, STRUM, HOLD)
STYLE_NAMES = {FINGER: "Fingerstyle", STRUM: "Stroke", HOLD: "Chords"}

# 두 음역의 차이가 이만큼(반음)은 돼야 절과 후렴이 갈린다고 본다
MIN_REGISTER_GAP = 2.5
# 구간을 바꾸는 비용. 음역이 통째로 어긋난 한 마디를 1로 친다 — 겹세로줄·도돌이표에서
# 가장 싸고, 그다음이 거기서 센 네 마디 악구의 첫머리다
SWITCH_COST = 2.0
SWITCH_COST_AT_PHRASE = 1.2
SWITCH_COST_AT_BAR = 0.6
PHRASE_MEASURES = 4
# 음역으로 못 가르는 곡은 이 빠르기부터 스트로크로 본다 (4분음표/분)
STRUM_TEMPO = 110
# 이보다 빠르면 16분 스트로크를 치기 어렵다
SIXTEENTH_MAX_TEMPO = 104
UP_STROKE_STRINGS = 4           # 올려 칠 때는 고음 줄만 스친다

# 한 마디 안의 (박, 악센트). 4/4 16비트는 나는반딧불 25마디 그대로다
_STRUM_16 = ((0, 0), (1, 1), (1.75, 0), (2, 0), (2.25, 0), (2.5, 0), (3, 1), (3.5, 0), (3.75, 0))
_STRUM_8 = ((0, 0), (1, 1), (1.5, 0), (2, 0), (2.5, 0), (3, 1), (3.5, 0))
# 아르페지오 순서 — b 베이스, 3·2·1 은 줄, 't' 는 1·2번줄 함께
_ARPEGGIO_SHORT = "b3t3"        # 두 박짜리 코드
_ARPEGGIO_LONG = "b3231323"     # 네 박짜리 코드
_ARPEGGIO_COMPOUND = "b32123"   # 점음표 박자 (6/8·12/8)


@dataclass(frozen=True)
class Segment:
    """한 코드가 울리는 구간(박)."""

    start: float
    stop: float
    name: str | None
    voicing: tuple[tuple[int, int], ...]


# ── 구간 나누기 ──────────────────────────────────────────────────────────────
def choose_styles(measures: list[dict], breaks: set[int], tempo: int) -> list[str]:
    """마디마다 핑거스타일·스트로크를 정한다. 선율이 높은 구간이 스트로크다.

    `breaks` 는 그 앞에 겹세로줄이나 도돌이표가 있는 마디 번호다.
    """
    heights = [_height(m) for m in measures]
    # 음역은 악구 평균으로 잰다 — 한 음만 튀는 마디가 '높은 음역' 을 차지하지 않게
    phrases = [[h for h in heights[i:i + PHRASE_MEASURES] if h is not None]
               for i in range(len(heights))]
    known = [sum(p) / len(p) for p in phrases if len(p) > PHRASE_MEASURES / 2]
    low, high = _two_levels(known) if known else (0.0, 0.0)
    if high - low < MIN_REGISTER_GAP:
        return [STRUM if tempo >= STRUM_TEMPO else FINGER] * len(measures)
    levels = {FINGER: low, STRUM: high}
    # 구간 비용이 가장 작은 나눔 — 한두 마디 높은 음에 주법이 오락가락하지 않게 한다
    best = {FINGER: (0.0, [FINGER]), STRUM: (SWITCH_COST_AT_BAR, [STRUM])}
    section = 0
    for index, height in enumerate(heights):
        price = SWITCH_COST
        if index in breaks:
            price, section = SWITCH_COST_AT_BAR, index
        elif (index - section) % PHRASE_MEASURES == 0:
            price = SWITCH_COST_AT_PHRASE
        step = {}
        for style, level in levels.items():
            other = STRUM if style == FINGER else FINGER
            stay, move = best[style], best[other]
            cost, path = (stay if stay[0] <= move[0] + price or index == 0
                          else (move[0] + price, move[1]))
            # 두 음역 밖의 음은 가까운 쪽 음역으로 본다 — 튀는 한 음이 구간을 가르지 않게
            here = 0.0 if height is None else abs(
                min(max(height, low), high) - level) / (high - low)
            step[style] = (cost + here, path + [style] if index else [style])
        best = step
    return min(best.values(), key=lambda item: item[0])[1]


def _height(measure: dict) -> float | None:
    """마디 선율의 평균 높이. 쉬는 마디는 None."""
    notes = [(max(n["pitch"] for n in b["notes"]), durations.quarters_of(b))
             for b in measure.get("melody", ()) if b["notes"] and b["voice"] == 0]
    total = sum(q for _, q in notes)
    return sum(p * q for p, q in notes) / total if total else None


def _two_levels(values: list[float]) -> tuple[float, float]:
    """값들을 낮은 무리와 높은 무리로 갈라 각 평균을 준다."""
    ordered = sorted(values)

    def spread(cut):
        groups = ordered[:cut], ordered[cut:]
        return sum(abs(v - sum(g) / len(g)) ** 2 for g in groups for v in g)

    if len(ordered) < 2:
        return ordered[0], ordered[0]
    cut = min(range(1, len(ordered)), key=spread)
    return sum(ordered[:cut]) / cut, sum(ordered[cut:]) / (len(ordered) - cut)


# ── 반주 만들기 ──────────────────────────────────────────────────────────────
def play(segments: list[Segment], style: str, time_sig, tempo: int) -> list[dict]:
    """한 마디 반주. beat 의 길이 합은 구간 길이 합과 같다."""
    numerator, denominator = time_sig
    compound = denominator == 8 and numerator % 3 == 0
    beats: list[dict] = []
    for segment in segments:
        if not segment.voicing or style == HOLD:
            beats += _held(segment)
        elif style == FINGER:
            beats += _arpeggio(segment, compound)
        else:
            beats += _strummed(segment, compound, tempo, segments[-1].stop)
    return beats


def _beat(segment: Segment, start: float, length: durations.LegalDuration, strings,
          *, stroke=None, techniques=(), tie=False) -> dict:
    return {
        "start": start, "duration": length.value, "dotted": length.dotted,
        "tuplet": list(length.tuplet) if length.tuplet else None,
        "rest": segment.name is None, "chord": segment.name,
        "from_chord": segment.name is not None, "stroke": stroke, "lyric": None,
        "techniques": [{"string": None, "kind": kind} for kind in techniques],
        "notes": [{"string": s, "fret": f, **({"tie": True} if tie else {})}
                  for s, f in strings],
    }


def _spread(segment, start, stop, strings, **marks) -> list[dict]:
    """한 음가로 못 적는 길이는 붙임줄로 잇는다."""
    beats, now = [], start
    for order, length in enumerate(durations.rest_durations(stop - start)):
        extra = {} if order else marks
        beats.append(_beat(segment, now, length, strings, tie=order > 0, **extra))
        now += length.quarters
    return beats


def _held(segment) -> list[dict]:
    return _spread(segment, segment.start, segment.stop, segment.voicing)


def _arpeggio(segment, compound: bool) -> list[dict]:
    """8분 아르페지오. 8분 자리에서 벗어나 시작한 코드는 첫 음만 짧다."""
    points = _grid(segment, 0.5)
    if compound:
        order = _ARPEGGIO_COMPOUND
    elif segment.stop - segment.start > 2 + EPSILON:
        order = _ARPEGGIO_LONG
    else:
        order = _ARPEGGIO_SHORT
    beats = []
    for index, (start, stop) in enumerate(zip(points, points[1:])):
        strings = _picked(segment.voicing, order[index % len(order)])
        beats += _spread(segment, start, stop, strings, techniques=("let_ring",))
    return beats


def _picked(voicing, role: str) -> list[tuple[int, int]]:
    """아르페지오 역할을 이 폼의 줄로. 그 줄이 없으면 가장 가까운 윗줄을 쓴다."""
    bass = max(voicing)
    upper = sorted(pair for pair in voicing if pair != bass) or [bass]
    if role == "b":
        return [bass]
    if role == "t":
        return upper[:2]
    return [min(upper, key=lambda pair: abs(pair[0] - int(role)))]


def _strummed(segment, compound: bool, tempo: int, measure_end: float) -> list[dict]:
    if compound:
        # 점4분 한 박을 '길게 내리고 짧게 올리는' 셔플 — 짝수 박에 악센트
        hits = [(b * 1.5 + offset, int(offset == 0 and b % 2 == 1))
                for b in range(int(measure_end / 1.5 + EPSILON)) for offset in (0, 1.0)]
    elif abs(measure_end - 4) < EPSILON:
        hits = _STRUM_16 if tempo <= SIXTEENTH_MAX_TEMPO else _STRUM_8
    else:
        hits = [(half / 2, 0) for half in range(round(measure_end * 2)) if half != 1]
    accents = {time for time, accent in hits if accent}
    points = sorted({segment.start, segment.stop}
                    | {float(t) for t, _ in hits if segment.start < t < segment.stop})
    beats = []
    for start, stop in zip(points, points[1:]):
        direction = ("down" if abs(start / 1.5 - round(start / 1.5)) < EPSILON else "up"
                     ) if compound else stroke_at(
            start, sixteenths=hits is _STRUM_16)
        strings = (segment.voicing if direction == "down" else
                   sorted(segment.voicing)[:UP_STROKE_STRINGS])
        beats += _spread(segment, start, stop, strings, stroke=direction,
                         techniques=("accent",) if start in accents else ())
    return beats


def _grid(segment, step: float) -> list[float]:
    first = int(segment.start / step + EPSILON) + 1
    points, time = [segment.start], first * step
    while time < segment.stop - EPSILON:
        points.append(time)
        time += step
    return points + [segment.stop]


def stroke_at(time: float, *, sixteenths: bool) -> str:
    """손은 쉬지 않고 오르내린다 — 짝수 번째 칸은 내려 치고 홀수 번째는 올려 친다."""
    unit = 0.25 if sixteenths else 0.5
    return "down" if round(time / unit) % 2 == 0 else "up"


# ── 타브 악보의 스트로크 ─────────────────────────────────────────────────────
def continue_strokes(measures: list[dict]) -> int:
    """첫 마디에만 적힌 스트로크 방향을 뒤의 슬래시 마디로 이어 간다. 채운 수를 준다.

    악보는 관례대로 방향을 한 마디만 적고 생략한다. 적힌 방향이 전부 16비트 오르내림과
    맞을 때만 채운다 — 하나라도 다르면 다른 주법이라 추측하지 않는다.
    """
    written, blank = [], []
    for measure in measures:
        time = 0.0
        for beat in measure["beats"]:
            if beat.get("voice", 0) == 0:
                if beat["from_chord"] and beat["notes"]:
                    (written if beat["stroke"] else blank).append((measure["index"], time, beat))
                time += durations.quarters_of(beat)
    if not written or any(beat["stroke"] != stroke_at(time, sixteenths=True)
                          for _, time, beat in written):
        return 0
    first = written[0][0]
    filled = [(time, beat) for index, time, beat in blank if index >= first]
    for time, beat in filled:
        beat["stroke"] = stroke_at(time, sixteenths=True)
    return len(filled)

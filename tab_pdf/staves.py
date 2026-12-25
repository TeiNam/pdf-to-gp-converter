"""오선 하나의 구조 — 다섯 줄, 마디선, 도돌이표, 회차 괄호.

타브 없이 오선만 있는 악보는 배율과 여백이 제각각이라 모든 문턱을 줄 간격의 배수로 잰다.
"""

from dataclasses import dataclass

from . import geometry, smufl

LINE_COUNT = geometry.MELODY_LINE_COUNT
# 같은 오선의 줄들은 양 끝이 맞는다 — 긴 빔·밑줄이 끼어도 오선만 고른다 (pt)
EDGE_TOLERANCE = 1.5
# 줄 간격이 고르다고 볼 오차 (pt)
GAP_TOLERANCE = 0.6
# 겹세로줄·끝세로줄을 한 마디선으로 묶을 간격 (줄 간격 배수)
BAR_MERGE = 1.2
# 마디선과 도돌이표 점의 거리 (줄 간격 배수)
REPEAT_DOT_REACH = 1.0


@dataclass(frozen=True)
class Staff:
    ys: tuple[float, ...]
    x0: float
    x1: float

    @property
    def top(self) -> float:
        return self.ys[0]

    @property
    def bottom(self) -> float:
        return self.ys[-1]

    @property
    def spacing(self) -> float:
        return (self.ys[-1] - self.ys[0]) / (len(self.ys) - 1)


@dataclass(frozen=True)
class Bar:
    """마디선 하나. 겹줄이면 왼쪽·오른쪽 끝이 다르다."""

    left: float
    right: float


def melody_staff(geo, system: geometry.System) -> Staff:
    """타브와 묶인 시스템의 멜로디 오선."""
    lines = [h for h in geo.hlines
             if abs(h.y - system.melody_ys[0]) < geometry.SAME_LINE_TOLERANCE]
    return Staff(system.melody_ys, min(h.x0 for h in lines), max(h.x1 for h in lines))


def find_staves(geo) -> list[Staff]:
    """등간격 다섯 줄 묶음. 여섯 줄이 이어지면 타브라 받지 않는다."""
    extents: dict[float, tuple[float, float]] = {}
    for line in geo.hlines:
        y = round(line.y, 1)
        x0, x1 = extents.get(y, (line.x0, line.x1))
        extents[y] = (min(x0, line.x0), max(x1, line.x1))
    lines = sorted((y, x0, x1) for y, (x0, x1) in extents.items()
                   if x1 - x0 > geometry.MIN_STAFF_LINE_WIDTH)
    staves, start = [], 0
    while start < len(lines):
        y, x0, x1 = lines[start]
        ys = [line[0] for line in lines[start:] if abs(line[1] - x0) < EDGE_TOLERANCE
              and abs(line[2] - x1) < EDGE_TOLERANCE][:LINE_COUNT + 1]
        gaps = [b - a for a, b in zip(ys, ys[1:])]
        even = [gap for gap in gaps if abs(gap - gaps[0]) < GAP_TOLERANCE]
        if len(gaps) >= LINE_COUNT - 1 and gaps[0] < geometry.MAX_INTRA_STAFF_GAP \
                and all(abs(g - gaps[0]) < GAP_TOLERANCE for g in gaps[:LINE_COUNT - 1]):
            if len(even) == LINE_COUNT - 1:
                staves.append(Staff(tuple(ys[:LINE_COUNT]), x0, x1))
            last = ys[len(even)] if len(even) >= LINE_COUNT else ys[LINE_COUNT - 1]
            start = next(i for i, line in enumerate(lines) if line[0] == last)
        start += 1
    return staves


def find_bars(geo, staff: Staff) -> list[Bar]:
    """오선을 꼭 맞게 관통하는 세로선. 길이가 같은 음표 기둥은 뺀다."""
    slack = staff.spacing / 4
    heads = [g for g in geo.glyphs if smufl.in_range(g.char, smufl.NOTEHEAD)
             and staff.top - slack <= g.y <= staff.bottom + slack]
    xs = sorted({round(v.x, 1) for v in geo.vlines
                 if abs(v.y0 - staff.top) <= slack and abs(v.y1 - staff.bottom) <= slack
                 and v.x > staff.x0 + staff.spacing
                 and not any(h.x - 1 <= v.x <= h.x_end + 1 for h in heads)})
    bars: list[Bar] = []
    for x in xs:
        if bars and x - bars[-1].right <= BAR_MERGE * staff.spacing:
            bars[-1] = Bar(bars[-1].left, x)
        else:
            bars.append(Bar(x, x))
    return bars


def measure_bounds(geo, staff: Staff, bars: list[Bar]) -> list[tuple[float, float]]:
    """마디 경계. 음·쉼표 없는 첫 칸(음자리표만 있고 도돌이표로 시작)은 마디가 아니다."""
    starts = [staff.x0] + [bar.right for bar in bars]
    ends = [bar.left for bar in bars] + [staff.x1]
    slack = 8 * staff.spacing

    def has_music(x0, x1):
        return any(x0 <= g.x < x1 and staff.top - slack < g.y < staff.bottom + slack
                   and (smufl.in_range(g.char, smufl.NOTEHEAD)
                        or smufl.in_range(g.char, smufl.REST)) for g in geo.glyphs)

    bounds = [(a, b) for a, b in zip(starts, ends) if b - a > staff.spacing]
    if bounds and not has_music(*bounds[0]):
        bounds = bounds[1:]
    if bounds and not has_music(*bounds[-1]) and bounds[-1][1] == staff.x1:
        bounds = bounds[:-1]
    return bounds


def repeat_dots(geo, staff: Staff, bars: list[Bar]):
    """마디선에 붙은 도돌이표 점. Returns: (여는 마디선 x, 닫는 마디선 x, 점 글리프)."""
    sp = staff.spacing
    rows = [staff.top + 1.5 * sp, staff.top + 2.5 * sp]
    dots = [g for g in geo.glyphs if smufl.name(g.char) == "augmentationDot"
            and staff.top < g.y < staff.bottom + sp / 2]
    opens, closes, used = set(), set(), set()
    for upper in dots:
        lower = next((g for g in dots if abs(g.x - upper.x) < 0.5
                      and abs(g.y - upper.y - (rows[1] - rows[0])) < sp / 4), None)
        if lower is None:
            continue
        for bar in bars:
            if 0 <= upper.x - bar.right <= REPEAT_DOT_REACH * sp:
                opens.add(bar.right)
            elif 0 <= bar.left - upper.x_end <= REPEAT_DOT_REACH * sp:
                closes.add(bar.left)
            else:
                continue
            used |= {upper, lower}
    return opens, closes, used


def find_voltas(geo, staff: Staff):
    """'1.'·'2.' 회차 괄호. Returns: ([(왼쪽, 오른쪽, 회차)], 번호 글리프)."""
    sp = staff.spacing
    result, used = set(), set()
    for line in geo.hlines:
        if not (staff.top - 10 * sp < line.y < staff.top - sp / 2
                and line.width > 4 * sp):
            continue
        for glyph in geo.glyphs:
            if not (glyph.char in "1234" and 0 < glyph.y - line.y <= 3.5 * sp
                    and -1 <= glyph.x - line.x0 <= 5 * sp):
                continue
            dot = next((g for g in geo.glyphs if g.char == "." and abs(g.y - glyph.y) < 1
                        and 0 <= g.x - glyph.x_end + 1 <= sp), None)
            if dot is not None:
                result.add((line.x0, line.x1, int(glyph.char)))
                used |= {glyph, dot}
                break
    return sorted(result), used

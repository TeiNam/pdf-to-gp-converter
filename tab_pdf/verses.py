"""오선 아래 가사를 절별로 읽어 선율의 음에 하나씩 붙인다."""

import re
from dataclasses import dataclass

from . import marks, smufl
from .staves import Staff

# 앞 음절을 끄는 표시. 붙임줄이 이미 길이를 말하므로 글자로 옮기지 않는다
HOLD_MARKS = frozenset("-－ㅡ–—\u00ad_~")
# 코드명에도 나오는 소문자 — 이것뿐이면 로마자 가사가 아니다
_CHORD_WORDS = frozenset({"sus", "add", "maj", "min", "dim", "aug"})
_WORD = re.compile(r"[a-z]{2,}")
_HANGUL = ((0x1100, 0x11FF), (0x3131, 0x318E), (0xAC00, 0xD7A3))
# 가사를 찾는 오선 아래 거리, 한 행으로 볼 높이 차, 낱말이 갈리는 간격 (줄 간격 배수)
REACH = 11.0
ROW_TOLERANCE = 0.5
WORD_GAP = 0.2
# 앞 음절과 같은 음에 겹치는 비용 (줄 간격 배수)
STACK_COST = 3.0


@dataclass(frozen=True)
class Syllable:
    x: float
    x_end: float
    text: str


def _is_hangul(char: str) -> bool:
    return any(low <= ord(char) <= high for low, high in _HANGUL)


@dataclass(frozen=True)
class Row:
    drop: float                 # 오선 맨 아랫줄에서 떨어진 거리 (줄 간격 배수)
    has_hangul: bool
    syllables: list[Syllable]


def is_lyric(row: Row, others: list[Row]) -> bool:
    """로마자뿐인 행은 다른 단의 한글 가사와 같은 높이일 때만 가사다 ('la la la').

    연주 지시('ritardando')나 진행 문구도 이 자리에 놓인다.
    """
    words = {word for s in row.syllables for word in _WORD.findall(s.text)}
    return row.has_hangul or bool(words - _CHORD_WORDS) and any(
        other.has_hangul and abs(other.drop - row.drop) <= ROW_TOLERANCE for other in others)


def read_rows(geo, staff: Staff, limit: float | None = None) -> list[Row]:
    """오선 아래 글자 행. 위에서부터 1절, 2절 … 이다."""
    sp = staff.spacing
    low = staff.bottom + REACH * sp
    low = min(low, limit) if limit is not None else low
    band = sorted((g for g in geo.glyphs if staff.bottom + sp < g.y < low
                   and not smufl.in_range(g.char, smufl.PRIVATE_USE)),
                  key=lambda g: (g.y, g.x))
    rows: list[list] = []
    for glyph in band:
        if rows and glyph.y - rows[-1][0].y <= ROW_TOLERANCE * sp:
            rows[-1].append(glyph)
        else:
            rows.append([glyph])
    result = []
    for row in rows:
        text = "".join(g.char for g in sorted(row, key=lambda g: g.x))
        syllables = _syllables(sorted(row, key=lambda g: g.x), sp)
        if syllables and marks.text_directions([{"char": text}]) == (None, None):
            result.append(Row((row[0].y - staff.bottom) / sp, any(
                _is_hangul(g.char) and g.char not in HOLD_MARKS for g in row), syllables))
    return result


def _syllables(row, sp) -> list[Syllable]:
    """한글은 한 글자가, 로마자는 붙은 낱말이 한 음절이다. 구두점은 앞 음절에 붙인다."""
    result: list[Syllable] = []
    for glyph in row:
        if glyph.char in HOLD_MARKS or glyph.char.isdigit():
            continue
        previous = result[-1] if result else None
        close = previous is not None and glyph.x - previous.x_end <= WORD_GAP * sp
        joins = close and not _is_hangul(glyph.char) and (
            not glyph.char.isalpha() or not _is_hangul(previous.text[-1]))
        if joins:
            result[-1] = Syllable(previous.x, glyph.x_end, previous.text + glyph.char)
        elif glyph.char.isalpha():
            result.append(Syllable(glyph.x, glyph.x_end, glyph.char))
    return result


def assign(syllables: list[Syllable], notes: list[float], sp: float) -> list[int]:
    """음절마다 음의 인덱스. `notes` 는 음 가운데의 x 순서다.

    순서를 지키면서 가로 거리의 합이 가장 작은 배정을 찾는다. 음절마다 가까운 음을
    따로 고르면 조판이 조금만 밀려도 두 음절이 한 음에 겹친다.
    """
    if not syllables or not notes:
        return []
    best = None
    history: list[list[int]] = []
    for syllable in syllables:
        center = (syllable.x + syllable.x_end) / 2
        costs, choice = [], []
        running, arg = float("inf"), -1      # 이보다 앞선 음에 놓은 최소 비용
        for j, x in enumerate(notes):
            here = abs(center - x) / sp
            if best is None:
                costs.append(here)
                choice.append(-1)
                continue
            stacked = best[j] + STACK_COST
            source, base = (arg, running) if running <= stacked else (j, stacked)
            costs.append(here + base)
            choice.append(source)
            if best[j] < running:
                running, arg = best[j], j
        history.append(choice)
        best = costs
    index = min(range(len(notes)), key=lambda j: best[j])
    result = [index]
    for choice in reversed(history[1:]):
        index = choice[index]
        result.append(index)
    return result[::-1]

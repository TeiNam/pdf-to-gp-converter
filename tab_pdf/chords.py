"""코드네임 → 기타 프렛 보이싱.

손으로 검증한 표(VOICINGS) → 개방현 폼 → 바레 폼 순으로 찾고, 폼에서 나온 것은
튜닝에 비춰 **음정으로 검증한 것만** 쓴다. 그래도 없으면 None 을 돌려 호출자가
경고를 남기게 한다 — 추측으로 채우면 틀린 악보가 조용히 나온다.
string 1 = 고음 E, 6 = 저음 E. fret 0 = 개방현.
"""

import re
from dataclasses import dataclass
from functools import lru_cache

# 코드명 후보 판정. A~G 로 시작해야 하므로 'H'(해머온)·'2'/'3'(페이지 번호)는 걸러지고,
# 미등록 코드('Bm7')는 통과해 unknown_chord 경고 경로가 살아난다.
# 유니코드 임시표(♯♭)도 받는다 — parse() 는 이미 받는데 여기서 거르면
# 'C♯m' 표기가 코드 행에서 통째로 사라진다.
_CHORD_PATTERN = re.compile(r"^[A-G](?:[#b♯♭])?[A-Za-z0-9#b♯♭/+()-]*$")
# A~G 로 시작하지만 코드가 아닌 악보 진행 지시어. 코드로 오인하면 chord_row 를
# 오염시키고, 이어지는 슬래시 beat 이 이 이름의 보이싱을 찾다 무음이 된다.
_PROGRESSION_WORDS = frozenset({"Fine", "Coda"})

# GP4/5 는 코드명을 22바이트 고정 필드에 쓴다 (pyguitarpro writeByteSizeString(…, 22)).
# 넘치면 조용히 잘려서 IR 과 .gp5 의 코드명이 달라진다 — 실측으로 30자가 22자로 잘렸다.
MAX_NAME_BYTES = 22

VOICINGS: dict[str, tuple[tuple[int, int], ...]] = {
    "Cadd9": ((5, 3), (4, 2), (3, 0), (2, 3), (1, 3)),
    "E7":    ((6, 0), (5, 2), (4, 0), (3, 1), (2, 0), (1, 0)),
    "Am":    ((5, 0), (4, 2), (3, 2), (2, 1), (1, 0)),
    "F":     ((4, 3), (3, 2), (2, 1), (1, 1)),
    "G":     ((6, 3), (5, 2), (4, 0), (3, 0), (2, 0), (1, 3)),
}


STANDARD_TUNING = (64, 59, 55, 50, 45, 40)      # 1=고음 E … 6=저음 E
# 개방현을 쓰는 표준 폼. 6번줄부터 적는다 (E·A 계열은 아래 바레 폼의 0프렛이다)
_OPEN_SHAPES = {
    "C": "x 3 2 0 1 0", "C7": "x 3 2 3 1 0", "Cmaj7": "x 3 2 0 0 0",
    "D": "x x 0 2 3 2", "Dm": "x x 0 2 3 1", "D7": "x x 0 2 1 2",
    "Dm7": "x x 0 2 1 1", "Dmaj7": "x x 0 2 2 2",
    "Dsus4": "x x 0 2 3 3", "Dsus2": "x x 0 2 3 0",
    "Fmaj7": "x x 3 2 1 0", "G7": "3 2 0 0 0 1", "Gmaj7": "3 2 0 0 0 2",
    "B7": "x 2 1 2 0 2",
}
# 근음이 6번줄에 있는 바레 폼 — 근음 프렛 기준 상대 위치, 6번줄부터
_E_FORMS = {
    "": "0 2 2 1 0 0", "m": "0 2 2 0 0 0", "5": "0 2 2 x x x",
    "7": "0 2 0 1 0 0", "m7": "0 2 0 0 0 0", "maj7": "0 2 1 1 0 0",
    "6": "0 2 2 1 2 0", "m6": "0 2 2 0 2 0", "sus4": "0 2 2 2 0 0",
    "7sus4": "0 2 0 2 0 0", "9": "0 2 0 1 0 2", "m9": "0 2 0 0 0 2",
    "add9": "0 2 2 1 0 2", "madd9": "0 2 2 0 0 2", "13": "0 x 0 1 2 2",
    "add4": "0 0 2 1 0 0", "m7add4": "0 0 0 0 0 0", "m11": "0 0 0 0 0 0",
}
# 근음이 5번줄에 있는 바레 폼
_A_FORMS = {
    "": "x 0 2 2 2 0", "m": "x 0 2 2 1 0", "5": "x 0 2 2 x x",
    "7": "x 0 2 0 2 0", "m7": "x 0 2 0 1 0", "maj7": "x 0 2 1 2 0",
    "6": "x 0 2 2 2 2", "m6": "x 0 2 2 1 2", "6/9": "x 0 -1 -1 0 0",
    "sus2": "x 0 2 2 0 0", "sus4": "x 0 2 2 3 0", "7sus4": "x 0 2 0 3 0",
    "7b5": "x 0 1 0 2 x", "7#5": "x 0 x 0 2 1", "7b9": "x 0 -1 0 -1 x",
    "7#9": "x 0 -1 0 1 x", "9": "x 0 -1 0 0 0", "m9": "x 0 -2 0 0 x",
    "maj9": "x 0 -1 1 0 x", "mmaj7": "x 0 2 1 1 0", "11": "x 0 0 0 0 0",
    "aug": "x 0 3 2 2 1", "+": "x 0 3 2 2 1", "dim": "x 0 1 2 1 x",
    "dim7": "x 0 1 -1 1 x", "m7b5": "x 0 1 0 1 x", "min": "x 0 2 2 1 0",
    "add4": "x 0 0 2 2 0", "m7add4": "x 0 0 0 1 0", "m11": "x 0 0 0 1 0",
}
# 분수 코드의 베이스와 나머지 음이 벌어져도 짚을 수 있는 프렛 폭
MAX_BASS_SPAN = 4
# 분수 코드 폼을 고를 때 줄 하나를 덜 치는 것을 몇 프렛 올라가는 것과 같게 볼지
MISSING_STRING_COST = 2


def looks_like_chord(token: str) -> bool:
    """코드명 형태인지. 미등록 코드도 True 여야 경고 경로가 살아난다."""
    text = token.strip()
    if text in _PROGRESSION_WORDS:
        return False
    return bool(_CHORD_PATTERN.match(text))


def name_fits(name: str, encoding: str = "cp949") -> bool:
    """GP5 의 22바이트 코드명 필드에 들어가는지."""
    return len(name.strip().encode(encoding, errors="replace")) <= MAX_NAME_BYTES


# 근음 이름 → 반음 값 (C=0). 이명동음은 같은 값으로 모인다.
_ROOTS = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
SEMITONES = 12

# 코드 성질 → 근음 기준 반음 간격. 이름은 정확히 일치해야 한다 (접두어 매칭이
# 아니다) — 'm7b5' 가 'm7' 로 잘리면 감5도가 완전5도로 바뀐다.
_QUALITIES: dict[str, tuple[int, ...]] = {
    "": (0, 4, 7),
    "5": (0, 7),
    "6": (0, 4, 7, 9),
    "6/9": (0, 2, 4, 7, 9),
    "7": (0, 4, 7, 10),
    "7b5": (0, 4, 6, 10),
    "7#5": (0, 4, 8, 10),
    "7b9": (0, 1, 4, 7, 10),
    "7#9": (0, 3, 4, 7, 10),
    "7sus4": (0, 5, 7, 10),
    "9": (0, 2, 4, 7, 10),
    "11": (0, 2, 4, 5, 7, 10),
    # 13화음은 이론상 11도까지 쌓인다. 허용은 하고 필수에서만 뺀다 —
    # 금지하면 11도를 포함한 멀쩡한 보이싱이 거부된다
    "13": (0, 2, 4, 5, 7, 9, 10),
    "add9": (0, 2, 4, 7),
    "aug": (0, 4, 8),
    "+": (0, 4, 8),
    "dim": (0, 3, 6),
    "dim7": (0, 3, 6, 9),
    "m": (0, 3, 7),
    "m6": (0, 3, 7, 9),
    "m7": (0, 3, 7, 10),
    "m7b5": (0, 3, 6, 10),
    "m9": (0, 2, 3, 7, 10),
    "madd9": (0, 2, 3, 7),
    "mmaj7": (0, 3, 7, 11),
    "maj7": (0, 4, 7, 11),
    "maj9": (0, 2, 4, 7, 11),
    "min": (0, 3, 7),
    "sus2": (0, 2, 7),
    "sus4": (0, 5, 7),
    "add4": (0, 4, 5, 7),
    "m7add4": (0, 3, 5, 7, 10),
    "m11": (0, 2, 3, 5, 7, 10),
}
# 같은 성질의 다른 표기. 대문자 M 은 장7도계, '2' 는 9도를 더한 화음이다
_QUALITY_ALIASES = {
    "M": "", "maj": "", "M7": "maj7", "M9": "maj9", "mM7": "mmaj7",
    "min7": "m7", "min9": "m9", "2": "add9", "add2": "add9", "m2": "madd9",
    "sus": "sus4",
}


PERFECT_FIFTH = 7
# 생략해도 그 코드로 인정하는 음. 기본은 완전5도 하나 — 기타에서 가장 흔한 생략이다.
# 확장 코드는 6줄에 다 담기지 않아 더 많이 뺀다: 표준 C11 은 11도와 부딪치는 3도를,
# 표준 C13 은 9도와 11도를 뺀다. 파워코드(5)는 5도가 곧 성질이라 뺄 것이 없다.
_OPTIONAL_INTERVALS: dict[str, frozenset[int]] = {
    "5": frozenset(),
    "11": frozenset({2, 4, PERFECT_FIFTH}),
    "13": frozenset({2, 5, PERFECT_FIFTH}),
    "m11": frozenset({2, PERFECT_FIFTH}),
}
_OPTIONAL_DEFAULT = frozenset({PERFECT_FIFTH})


def _required_intervals(quality: str) -> frozenset[int]:
    """이름이 주장하는 음 중 반드시 울려야 하는 것.

    코드명이 7th·9th·6th 를 말하면 그 음이 없으면 다른 코드다 — B·D·F# 를
    `Bm7` 이라 부르면 7도(A)가 없으니 그냥 Bm 이다.

    이 집합이 "근음 하나로 아무 코드나 통과" 를 막는 유일한 장치다. 별도의 최소
    음 수 조건은 두지 않는다 — 3음을 요구하면 5도를 뺀 C·E 같은 멀쩡한 부분
    보이싱이 거부되어, 5도 생략 허용 규칙과 정면으로 부딪친다.
    """
    optional = _OPTIONAL_INTERVALS.get(quality, _OPTIONAL_DEFAULT)
    return frozenset(_QUALITIES[quality]) - optional


@dataclass(frozen=True)
class ChordSpec:
    """코드명을 반음 값으로 푼 결과."""

    root: int
    classes: frozenset[int]
    required: frozenset[int]        # 없으면 다른 코드가 되는 음
    bass: int | None = None         # 분수 코드의 베이스 (`G/B` 의 B)


def _note_value(text: str) -> int | None:
    """음 이름 하나를 반음 값으로. 코드명이 아니라 단음만 받는다."""
    text = text.strip()
    if not text or text[0] not in _ROOTS:
        return None
    value, rest = _ROOTS[text[0]], text[1:]
    if rest in ("#", "♯"):
        return (value + 1) % SEMITONES
    if rest in ("b", "♭"):
        return (value - 1) % SEMITONES
    return value % SEMITONES if not rest else None


def _split(name: str) -> tuple[int, str, int | None] | None:
    """코드명을 (근음, 성질, 분수 베이스) 로 가른다. 성질을 모르면 None."""
    text = name.strip().replace("♯", "#").replace("♭", "b")
    if not text or text[0] not in _ROOTS:
        return None
    root, rest = _ROOTS[text[0]], text[1:]
    if rest[:1] == "#":
        root, rest = root + 1, rest[1:]
    elif rest[:1] == "b":
        root, rest = root - 1, rest[1:]
    rest = rest.replace("(", "").replace(")", "")       # 'Bm7(b5)' = 'Bm7b5'
    root %= SEMITONES

    # 성질 이름에 '/' 가 들어가는 것이 있다 ('6/9'). 통째로 먼저 맞춰본 뒤에
    # 분수 코드로 쪼갠다 — 무조건 쪼개면 '6/9' 항목이 영영 안 쓰인다.
    quality, bass = rest, None
    if quality not in _QUALITIES and "/" in rest:
        quality, _, bass_name = rest.rpartition("/")
        bass = _note_value(bass_name)
        if bass is None:
            return None
    quality = _QUALITY_ALIASES.get(quality, quality)
    return (root, quality, bass) if quality in _QUALITIES else None


def parse(name: str) -> ChordSpec | None:
    """코드명을 푼다. 성질을 모르면 None — 판정할 수 없다는 뜻이다."""
    parts = _split(name)
    if parts is None:
        return None
    root, quality, bass = parts
    intervals = _QUALITIES[quality]
    classes = {(root + step) % SEMITONES for step in intervals}
    required = {(root + step) % SEMITONES for step in _required_intervals(quality)}
    if bass is not None:
        classes.add(bass)
        required.add(bass)
    return ChordSpec(root=root, classes=frozenset(classes),
                     required=frozenset(required), bass=bass)


def pitch_classes(name: str) -> frozenset[int] | None:
    """코드명이 쓰는 음(반음 값 집합). 성질을 모르면 None."""
    spec = parse(name)
    return None if spec is None else spec.classes


def voicing_pitch_classes(voicing, tuning) -> frozenset[int]:
    """(줄, 프렛) 보이싱이 실제로 내는 음의 반음 값 집합. string 1 = tuning[0]."""
    return frozenset((tuning[string - 1] + fret) % SEMITONES
                     for string, fret in voicing
                     if 1 <= string <= len(tuning))


def lowest_pitch_class(voicing, tuning) -> int | None:
    pitches = [tuning[string - 1] + fret for string, fret in voicing
               if 1 <= string <= len(tuning)]
    return min(pitches) % SEMITONES if pitches else None


def voicing_matches(name: str, voicing, tuning) -> bool | None:
    """보이싱이 코드명대로 소리 나는지. 성질을 모르면 None (판정 불가).

    세 가지를 본다:
    1. 코드에 없는 음을 내지 않는다 — 실측 예: Bm7 에 개방현 6개(EADGBE)
    2. 이름이 주장하는 음이 다 있다 — B·D·F# 는 Bm7 이 아니라 Bm 이다
    3. 분수 코드면 지정된 베이스가 최저음이다 (`C/E` 의 최저음은 E)

    5도 생략은 통과시킨다 — 기타에서 가장 흔한 생략이다. 확장 코드(11·13)에서
    실제로 빼는 음도 `_OPTIONAL_INTERVALS` 에 적어 통과시킨다.
    """
    spec = parse(name)
    if spec is None:
        return None
    played = voicing_pitch_classes(voicing, tuning)
    if not played <= spec.classes or not spec.required <= played:
        return False
    if spec.bass is not None and lowest_pitch_class(voicing, tuning) != spec.bass:
        return False
    return True


def voicing_for(name: str | None,
                tuning=None) -> tuple[tuple[int, int], ...] | None:
    """코드명의 보이싱 — 검증한 표가 먼저, 없으면 표준 폼. 모르는 코드는 None.

    `tuning` 을 주면 그 튜닝에서 실제로 그 코드로 소리 나는지 음정으로
    검증한다 — 표의 모양은 표준 튜닝 기준이라, Drop-D 에서 표준 G 모양은
    6번줄이 F 가 된다. 틀린 소리를 조용히 내느니 None(경고 경로)이 낫다.
    """
    if name is None:
        return None
    voicing = VOICINGS.get(name.strip())
    if voicing is not None and (tuning is None or voicing_matches(name, voicing, tuning)):
        return voicing
    return standard_voicing(name.strip(), tuple(tuning or STANDARD_TUNING))


@lru_cache(maxsize=512)
def standard_voicing(name: str, tuning: tuple[int, ...],
                     ) -> tuple[tuple[int, int], ...] | None:
    """표준 폼에서 고른 보이싱. 이름대로 소리 나는 폼이 없으면 None."""
    parts = _split(name)
    if parts is None:
        return None
    root, quality, bass = parts
    shapes = _shapes(root, quality)
    if bass is not None:
        shapes = _with_bass(shapes, bass, tuning)
    return next((shape for shape in shapes if voicing_matches(name, shape, tuning)), None)


def _shapes(root: int, quality: str) -> list[tuple[tuple[int, int], ...]]:
    """이 코드의 폼 후보 — 개방현 폼, 그다음 근음 프렛이 낮은 바레 폼."""
    known = [voicing for name, voicing in VOICINGS.items()
             if _split(name) == (root, quality, None)]
    known += [_voicing(frets.split()) for name, frets in _OPEN_SHAPES.items()
              if _split(name) == (root, quality, None)]
    movable = []
    for open_root, forms in ((_ROOTS["E"], _E_FORMS), (_ROOTS["A"], _A_FORMS)):
        form = forms.get(quality)
        if form is None:
            continue
        offsets = [None if fret == "x" else int(fret) for fret in form.split()]
        base = (root - open_root) % SEMITONES
        if base + min(o for o in offsets if o is not None) < 0:
            base += SEMITONES           # 근음보다 낮은 프렛을 쓰는 폼은 너트를 넘는다
        movable.append((base, _voicing([None if o is None else base + o for o in offsets])))
    return known + [voicing for _, voicing in sorted(movable, key=lambda item: item[0])]


def _voicing(low_to_high) -> tuple[tuple[int, int], ...]:
    """6번줄부터 적은 프렛 목록을 (줄, 프렛) 으로."""
    return tuple((6 - i, int(fret)) for i, fret in enumerate(low_to_high)
                 if fret not in (None, "x"))


def _with_bass(shapes, bass: int, tuning) -> list[tuple[tuple[int, int], ...]]:
    """폼의 저음 줄을 분수 코드의 베이스로 바꾼 후보. 음이 많고 낮은 쪽부터 본다."""
    result = []
    for shape in shapes:
        for string in (6, 5, 4):
            fret = (bass - tuning[string - 1]) % SEMITONES
            voicing = ((string, fret), *(pair for pair in shape if pair[0] < string))
            fretted = [f for _, f in voicing if f > 0]
            if not fretted or max(fretted) - min(fretted) <= MAX_BASS_SPAN:
                result.append(voicing)
    return sorted(result, key=lambda v: max(f for _, f in v) - MISSING_STRING_COST * len(v))


def voicing_in(ir: dict, name: str | None) -> tuple[tuple[int, int], ...] | None:
    """손으로 검증한 표가 우선, 없으면 IR 에 실린 AI 보이싱.

    검증된 표를 AI 가 덮지 못하게 하는 우선순위가 여기 한 곳에만 있어야 한다 —
    build 와 corrections 가 각자 판단하면 언젠가 어긋난다.
    """
    verified = voicing_for(name, ir.get("tuning"))
    if verified is not None:
        return verified
    if name is None:
        return None
    proposed = ir.get("ai_voicings", {}).get(name.strip())
    if proposed is None:
        return None
    return tuple((string, fret) for string, fret in proposed)

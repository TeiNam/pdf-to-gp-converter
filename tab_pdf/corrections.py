"""AI 보정안을 검증해 IR 에 적용한다. 네트워크도 프롬프트도 모른다.

이 모듈이 파이프라인의 안전 장치다. AI 는 무엇이든 제안할 수 있지만, 여기를
통과하지 못한 제안은 IR 에 닿지 못하고 이유와 함께 기록된다.

핵심 불변식 — **AI 는 가사를 날조할 수 없다.** 한 마디의 가사 재배치를 적용하기
전에 그 마디 음절을 beat 순서로 이어붙인 문자열이 원본과 **완전히 같은지** 확인한다.
다르면 그 마디의 가사 보정을 통째로 버린다. 즉 AI 는 음절을 다른 beat 로 옮길
수만 있고, 글자를 더하거나 빼거나 바꾸거나 **순서를 뒤집을 수도** 없다.

AI 가 준 값은 조회에 쓰기 **전에** 타입을 검사한다. `measure: []` 는 dict 조회에서
TypeError 로 변환 전체를 죽이고, `measure: true` 는 `True == 1` 이라 1번 마디를
가리키는 멀쩡한 인덱스가 되어 조용히 잘못된 마디를 고친다.

원본 IR 은 건드리지 않는다 — 새 dict 를 돌려준다.
"""

import collections
import copy
from dataclasses import dataclass

from . import chords

# GP5 에 파라미터 없이 그대로 담을 수 있는 연주법만 받는다. 트릴·트레몰로·꾸밈음은
# 프렛·박자 인자가 필요해서 제외했다 — 인자를 AI 에 맡기면 검증할 근거가 없다.
# 타브의 한 줄에 붙는 표기 — 대상 줄이 반드시 있어야 한다. 박 전체에 걸면
# 스트럼 6음을 모두 벤딩하는 식의 말이 안 되는 악보가 된다.
STRING_TECHNIQUES = frozenset({
    "hammer",           # 해머온·풀오프. GP 는 둘을 한 플래그로 다룬다
    "slide",            # 다음 음으로 시프트 슬라이드
    "slide_out_down", "slide_out_up",
    "slide_in_below", "slide_in_above",
    "bend",             # 반음 벤드 (build 에서 기본 곡선을 만든다)
    "harmonic",         # 내추럴 하모닉스
})
# 박 전체에 걸릴 수 있는 표기 — `string` 을 생략하면 그 beat 의 모든 음에 붙는다.
# 악보 위·아래에 그려지는 아티큘레이션과 주법 지시가 여기 든다.
BEAT_TECHNIQUES = frozenset({
    "vibrato",
    "palm_mute",
    "let_ring",
    "staccato",
    "dead",             # 뮤트 노트 'x' — 한 줄에도, 6현 스트럼 전체에도 쓴다
    "accent",
    "heavy_accent",
    "ghost",
})
# 이 둘은 악보 위·아래에 그려지는 표기라 대상 줄이라는 개념이 아예 없다.
# `string` 을 받아주면 모델이 화음 중 하나를 짐작해 고른다 — 실측에서 악센트 44개가
# 1·3·4·5·6번줄로 흩어져 스트럼 6음 중 1음만 악센트가 됐다.
BEAT_ONLY_TECHNIQUES = frozenset({"accent", "heavy_accent"})
TECHNIQUE_KINDS = STRING_TECHNIQUES | BEAT_TECHNIQUES

OPS = ("technique", "lyric", "chord", "voicing")

GUITAR_STRINGS = 6
MAX_FRET = 24
UNUSED_STRING = -1
# 사람 손이 짚을 수 없는 보이싱을 거른다. 하이코드 바레가 4프렛을 쓰므로 여유를 둔다
MAX_VOICING_SPAN = 6
# `chord_row` 의 x 는 추출기가 적용될 beat 에 맞춰 둔 값이다. 반올림 오차만 봐준다
# (glyphs.CHORD_X_EPSILON 과 같다 — import 하면 계층이 뒤집혀 값만 복제한다)
CHORD_X_SLACK = 0.1
# 가사 재배치에서 음절 하나가 원래 자리에서 움직일 수 있는 최대 beat 수.
# 크라우딩 해소는 이웃 beat 으로 한두 칸이면 충분하다 — 상한이 없으면
# PDF 에 심은 프롬프트 인젝션이 마디의 가사를 전부 한 beat 에 몰 수 있다.
MAX_LYRIC_SHIFT = 2


@dataclass(frozen=True)
class Outcome:
    """적용 결과. `rejected` 항목은 {"correction": …, "reason": …} 다."""

    applied: tuple[dict, ...] = ()
    rejected: tuple[dict, ...] = ()
    # 새로 받은 보이싱으로 음을 채워 넣은 beat 수 (코드에서 음을 만드는 슬래시 beat)
    realized: int = 0


def _index_of(value, label: str) -> tuple[int | None, str | None]:
    """AI 가 준 값을 인덱스로 받는다.

    `bool` 은 `int` 의 하위형이라 따로 막는다 — `True` 를 그냥 두면 `True == 1`
    이라 1번 마디를 가리키는 멀쩡한 인덱스가 되어버린다.
    """
    if isinstance(value, bool) or not isinstance(value, int):
        return None, f"{label} 이 정수가 아니다: {value!r}"
    return value, None


def _beat_at(measures: dict,
             correction: dict) -> tuple[dict | None, dict | None, str | None]:
    """보정이 가리키는 (마디, beat). 못 찾으면 이유를 함께 돌려준다."""
    measure_index, reason = _index_of(correction.get("measure"), "measure")
    if reason:
        return None, None, reason
    measure = measures.get(measure_index)
    if measure is None:
        return None, None, f"마디 {measure_index} 가 없다"
    beat_index, reason = _index_of(correction.get("beat"), "beat")
    if reason:
        return None, None, reason
    if not 0 <= beat_index < len(measure["beats"]):
        return None, None, (f"마디 {measure['index']} 의 beat 는 "
                            f"0..{len(measure['beats']) - 1} 인데 "
                            f"{beat_index} 를 가리켰다")
    return measure, measure["beats"][beat_index], None


def _apply_technique(measures: dict, correction: dict) -> str | None:
    """연주법을 beat 에 붙인다.

    `string` 을 생략하면 그 beat 의 **모든 음**에 걸린다. 악보 위·아래에 그려지는
    아티큘레이션(악센트·마르카토·스타카토)은 한 줄이 아니라 그 박 전체에 붙는
    표기다 — 줄을 요구하면 모델이 근거 없이 하나를 고르게 되고, 스트럼 화음
    6개 음 중 1개만 악센트가 되어 원본과 다른 악보가 나온다.
    """
    _, beat, reason = _beat_at(measures, correction)
    if reason:
        return reason
    kind = correction.get("kind")
    if not isinstance(kind, str) or kind not in TECHNIQUE_KINDS:
        return f"연주법 {kind!r} 을 GP5 로 옮길 수 없다"
    if not beat["notes"]:
        return "이 beat 에는 음이 없어 연주법을 붙일 곳이 없다"

    string = correction.get("string")
    if string is None:
        if kind in STRING_TECHNIQUES:
            return (f"{kind} 는 한 줄에만 걸리는 표기다 — string 을 지정해야 한다 "
                    f"(박 전체로 걸 수 있는 것: {', '.join(sorted(BEAT_TECHNIQUES))})")
    else:
        if kind in BEAT_ONLY_TECHNIQUES:
            return (f"{kind} 는 악보 위·아래에 그려지는 박 단위 표기다 — string 을 "
                    f"짐작해서 붙이면 화음 중 한 음만 표시된다")
        string, reason = _index_of(string, "string")
        if reason:
            return reason
        if string not in {note["string"] for note in beat["notes"]}:
            return (f"이 beat 의 줄은 {sorted(n['string'] for n in beat['notes'])} "
                    f"인데 {string} 을 가리켰다")

    existing = beat.setdefault("techniques", [])
    where = f"{string}번줄" if string is not None else "beat 전체"
    if any(t["string"] == string and t["kind"] == kind for t in existing):
        return f"{where}에 {kind} 가 이미 있다"
    existing.append({"string": string, "kind": kind})
    return None


def _apply_chord(ir: dict, measures: dict, correction: dict,
                 claimed: set) -> str | None:
    """beat 의 코드명을 바꾼다.

    그 beat 의 음이 코드에서 만들어진 것(`from_chord`)이면 새 코드의 보이싱으로
    다시 만든다. 이름만 갈면 다이어그램은 새 코드인데 소리는 이전 코드가 난다.
    """
    measure, beat, reason = _beat_at(measures, correction)
    if reason:
        return reason
    name, reason = _chord_name(correction)
    if reason:
        return reason
    key = (correction.get("measure"), correction.get("beat"))
    if key in claimed:
        return f"이 beat 에 이미 다른 코드 보정을 적용했다 — {name} 은 버린다"
    if beat.get("chord") == name:
        return f"이미 {name} 다"
    readable = _readable_chord_names(measure)
    if name not in readable:
        # 추출기가 코드 행에서 읽은 이름만 받는다. 프롬프트로만 막으면 모델이
        # 낱글자를 다시 조립해 'Cadd9' 를 'C' 로 끊는 오독을 되풀이한다 —
        # 실측으로 반복된 오류라 관문에서 강제한다.
        return (f"{name} 은 이 마디 코드 행에서 읽은 이름이 아니다 "
                f"(읽은 이름: {sorted(readable) or '없음'})")
    expected = _expected_chords_at(measure, beat)
    if name not in expected:
        # 이름이 코드 행에 있어도 그 beat 위치의 표기가 아니면 거절한다 —
        # 마디 안 코드끼리 자리를 바꾸는 왜곡(인젝션 포함)을 막는다.
        return (f"{name} 은 이 beat 위치의 코드가 아니다 "
                f"(표기상 여기는 {sorted(expected) or '없음'})")
    # 보이싱이 없으면 build 가 다이어그램을 못 만들어 .gp5 에 코드가 아예 안 남는다.
    # IR 에만 남는 이름은 사용자에게 보이지 않으므로 여기서 거절해 경고로 드러낸다.
    voicing = chords.voicing_in(ir, name)
    if voicing is None:
        return (f"{name} 의 보이싱을 몰라 .gp5 에 표시할 수 없다 "
                f"— voicing 보정을 같이 내거나 chords.VOICINGS 에 넣어야 한다")
    if beat.get("from_chord"):
        # 음을 갈아치우면 이미 붙어 있던 연주법이 없는 줄을 가리킬 수 있다.
        # build 는 그런 연주법을 조용히 버리므로, 지우지 말고 보정을 거절한다 —
        # 무엇을 잃는지 사용자가 보고 결정해야 한다.
        strings = {string for string, _ in voicing}
        orphaned = [t for t in beat.get("techniques", ())
                    if t.get("string") is not None and t["string"] not in strings]
        if orphaned:
            kinds = ", ".join(f"{t['string']}번줄 {t['kind']}" for t in orphaned)
            return (f"{name} 으로 바꾸면 {kinds} 가 붙을 음이 없어진다 "
                    f"— 연주법을 버리지 않으려고 코드명 보정을 거절한다")
        beat["notes"] = [{"string": string, "fret": fret}
                         for string, fret in voicing]
    beat["chord"] = name
    claimed.add(key)
    return None


def _expected_chords_at(measure: dict, beat: dict) -> set[str]:
    """이 beat 위치에서 유효한 코드 이름.

    표기 x 가 beat 왼쪽(≤ x + slack)인 토큰 중 가장 오른쪽 것(동률 포함).
    왼쪽 토큰이 하나도 없으면 앞에서 이어지는 `chord_in_effect` 다 —
    extract 의 `_chord_at` 과 같은 가시성 규칙이다.
    """
    visible = [(token["x"], token["name"])
               for token in measure.get("chord_row", ())
               if token["x"] <= beat["x"] + CHORD_X_SLACK]
    if not visible:
        in_effect = measure.get("chord_in_effect")
        return {in_effect} if in_effect else set()
    rightmost = max(x for x, _ in visible)
    return {name for x, name in visible if x >= rightmost - 1e-6}


def _readable_chord_names(measure: dict) -> set[str]:
    """이 마디에 표기됐거나 앞에서 이어지는 코드명.

    `chord_row` 가 없으면 빈 집합이다 — 대조할 근거가 없으면 통과시키지 않는다.
    "근거 없음" 을 "무엇이든 허용" 으로 읽으면 관문에 fail-open 구멍이 남는다.
    """
    names = {token["name"] for token in measure.get("chord_row", ())}
    if measure.get("chord_in_effect"):
        names.add(measure["chord_in_effect"])
    return names


def _chord_name(correction: dict) -> tuple[str | None, str | None]:
    name = correction.get("name")
    if not isinstance(name, str) or not chords.looks_like_chord(name):
        return None, f"코드명 형태가 아니다: {name!r}"
    if not chords.name_fits(name):
        return None, (f"코드명이 GP5 의 {chords.MAX_NAME_BYTES}바이트 필드보다 길다 "
                      f"— 조용히 잘린다: {name!r}")
    return name.strip(), None


def _voicing_mismatch(name: str, voicing, tuning) -> str:
    """왜 안 맞는지 구체적으로 말한다 — '틀렸다' 만으론 고칠 수 없다.

    검사 순서는 `chords.voicing_matches` 와 같아야 한다. 어긋나면 실제로 걸린
    이유가 아닌 항목을 지목해 "최저음은 4여야 하는데 4다" 같은 모순이 나온다.
    """
    spec = chords.parse(name)
    played = chords.voicing_pitch_classes(voicing, tuning)
    extra = sorted(played - spec.classes)
    if extra:
        return f"이 프렛은 {name} 에 없는 음을 낸다 (반음값 {extra})"
    missing = sorted(spec.required - played)
    if missing:
        return (f"{name} 이 주장하는 음이 빠졌다 (반음값 {missing}) "
                f"— 다른 코드가 된다")
    lowest = chords.lowest_pitch_class(voicing, tuning)
    return (f"{name} 의 최저음은 반음값 {spec.bass} 여야 하는데 {lowest} 다")


def _validate_frets(frets) -> str | None:
    if not isinstance(frets, list) or len(frets) != GUITAR_STRINGS:
        return f"frets 는 1번줄부터 {GUITAR_STRINGS}개 배열이어야 한다: {frets!r}"
    if any(not isinstance(f, int) or isinstance(f, bool) for f in frets):
        return f"frets 에 정수가 아닌 값이 있다: {frets!r}"
    if any(f != UNUSED_STRING and not 0 <= f <= MAX_FRET for f in frets):
        return f"프렛은 {UNUSED_STRING}(미사용) 또는 0..{MAX_FRET} 여야 한다: {frets!r}"
    used = [f for f in frets if f != UNUSED_STRING]
    if not used:
        return "전부 미사용이다"
    fretted = [f for f in used if f > 0]
    if fretted and max(fretted) - min(fretted) > MAX_VOICING_SPAN:
        return f"{max(fretted) - min(fretted)}프렛에 걸쳐 있어 짚을 수 없다: {frets!r}"
    return None


def _realize_chord_beats(ir: dict) -> int:
    """코드에서 음을 만드는 beat 중 비어 있던 것을 새로 알게 된 보이싱으로 채운다.

    추출 단계에서 보이싱을 모르는 코드는 음이 하나도 없는 beat 로 남는다 —
    GP 에서 무음이다. AI 가 보이싱을 알려줬으면 그때 소리가 나야 하는데,
    다이어그램만 그리고 넘어가면 `voicing` 보정이 아무 일도 하지 않는 셈이다.
    """
    filled = 0
    for measure in ir["measures"]:
        for beat in measure["beats"]:
            if beat["notes"] or not beat.get("from_chord") or not beat.get("chord"):
                continue
            voicing = chords.voicing_in(ir, beat["chord"])
            if voicing is None:
                continue
            beat["notes"] = [{"string": string, "fret": fret}
                             for string, fret in voicing]
            filled += 1
    return filled


def _apply_voicing(ir: dict, correction: dict) -> str | None:
    """모르는 코드의 보이싱을 채운다. 검증된 기존 보이싱은 덮지 않는다."""
    name, reason = _chord_name(correction)
    if reason:
        return reason
    # 튜닝까지 맞아야 "이미 있다" 다 — Drop-D 에서 표준 모양은 무효라
    # AI 보이싱이 채울 수 있어야 한다
    if chords.voicing_for(name, ir.get("tuning")) is not None:
        return f"{name} 은 음정을 검증한 보이싱이 이미 있다"
    reason = _validate_frets(correction.get("frets"))
    if reason:
        return reason
    proposed = [[string, fret]
                for string, fret in enumerate(correction["frets"], start=1)
                if fret != UNUSED_STRING]
    # 이름과 프렛이 맞는지 음정으로 확인한다. 이름만 믿으면 악보가 조용히 틀린다
    verdict = chords.voicing_matches(name, proposed, ir["tuning"])
    if verdict is None:
        # 검증할 수 없는 것은 통과시키지 않는다. 신뢰 경계 밖의 입력에서
        # "판정 불가" 를 허용으로 읽으면 정규식만 통과하는 이름(`Cfoo`)에
        # 아무 프렛이나 붙여 검증을 통째로 우회할 수 있다.
        return (f"{name} 의 코드 성질을 몰라 보이싱을 검증할 수 없다 "
                f"— chords._QUALITIES 에 넣어야 받는다")
    if verdict is False:
        return _voicing_mismatch(name, proposed, ir["tuning"])
    voicing = ir.setdefault("ai_voicings", {})
    if name in voicing:
        return f"{name} 보이싱을 이미 받았다"
    voicing[name] = proposed
    return None


def _lyric_text(measure: dict) -> str:
    """마디의 가사를 beat 순서로 이어붙인 문자열."""
    return "".join(beat.get("lyric") or "" for beat in measure["beats"])


def _apply_lyric_group(measure: dict, group: list[dict]) -> str | None:
    """한 마디의 가사를 통째로 재배치한다. 글자열이 바뀌면 전부 버린다.

    다중집합이 아니라 **순서까지 포함한 문자열**로 비교한다. 다중집합만 보면
    '가나' 를 '나가' 로 뒤집어도 통과한다 — 가사는 순서가 뜻이다.

    부분 적용은 하지 않는다 — 절반만 옮겨진 가사는 원본보다 나쁘다.
    """
    placement: dict[int, str] = {}
    for correction in group:
        beat_index, reason = _index_of(correction.get("beat"), "beat")
        if reason:
            return reason
        if not 0 <= beat_index < len(measure["beats"]):
            return (f"beat 는 0..{len(measure['beats']) - 1} 인데 "
                    f"{beat_index} 를 가리켰다")
        text = correction.get("text")
        if text is not None and not isinstance(text, str):
            return f"text 가 문자열이 아니다: {text!r}"
        if text and measure["beats"][beat_index].get("voice", 0) != 0:
            return "가사 줄은 첫 성부에 배정해야 한다"
        placement[beat_index] = placement.get(beat_index, "") + (text or "")

    before = _lyric_text(measure)
    proposed = "".join(placement.get(position, "")
                       for position in range(len(measure["beats"])))
    if proposed != before:
        return (f"음절이 바뀌었다 — 원본 {before!r} → 제안 {proposed!r}. "
                f"가사 재배치는 그 마디의 음절을 순서 그대로 다시 나열해야 한다")

    original_positions = _char_positions(
        (beat.get("lyric") or "") for beat in measure["beats"])
    proposed_positions = _char_positions(
        placement.get(position, "") for position in range(len(measure["beats"])))
    worst = max((abs(a - b) for a, b in
                 zip(original_positions, proposed_positions)), default=0)
    if worst > MAX_LYRIC_SHIFT:
        return (f"음절이 원래 자리에서 {worst} beat 움직인다 — 재배치는 "
                f"±{MAX_LYRIC_SHIFT} beat 안에서만 받는다 (가사 몰아넣기 방지)")

    for beat_index, beat in enumerate(measure["beats"]):
        beat["lyric"] = placement.get(beat_index) or None
    return None


def _char_positions(texts) -> list[int]:
    """beat 순서의 텍스트 나열을 '글자별 beat 인덱스' 목록으로 편다."""
    positions: list[int] = []
    for index, text in enumerate(texts):
        positions.extend(index for _ in text)
    return positions


def _reject(correction: dict, reason: str) -> dict:
    return {"correction": correction, "reason": reason}


def _refresh_chord_warnings(ir: dict, measures: dict) -> None:
    """기존 코드 경고를 최종 음·보이싱으로 재판정한다. 다른 경고는 보존한다."""
    warnings, checked = [], set()
    for warning in ir.get("warnings", []):
        kind, index = warning["kind"], warning["measure"]
        measure = measures.get(index)
        if kind not in ("unknown_chord", "chord_no_voicing") or measure is None:
            warnings.append(warning)
            continue
        # 같은 마디의 일부 코드만 해결돼도 미해결 beat만 정확히 남긴다.
        key = (index, kind)
        if key in checked:
            continue
        checked.add(key)
        for position, beat in enumerate(measure["beats"]):
            name = beat.get("chord")
            voicing = chords.voicing_in(ir, name) if name else None
            if kind == "unknown_chord":
                unresolved = beat.get("from_chord") and (not beat["notes"] or voicing is None)
                detail = "코드 음을 만들 수 없다"
            else:
                unresolved = name and voicing is None
                detail = "보이싱을 몰라 다이어그램을 만들 수 없다"
            if unresolved:
                warnings.append({
                    "measure": index, "beat": position, "kind": kind,
                    "detail": f"beat {position + 1}: {name or '코드명 없음'} — {detail}",
                })
    ir["warnings"] = warnings


def apply_corrections(ir: dict, proposals: list[dict]) -> tuple[dict, Outcome]:
    """보정안을 검증해 새 IR 을 만든다. 원본은 그대로 둔다.

    처리 순서가 결과를 바꾼다:
    1. `voicing` — 코드명 보정이 새 보이싱으로 음을 다시 만들 수 있어야 한다
    2. 보이싱으로 무음 beat 를 채운다 — 그래야 그 beat 의 연주법이 통과한다
    3. 나머지 보정 (건별)
    4. 가사 (마디 단위 원자적)
    5. 다시 채우기 + 고아 연주법 정리 — 3에서 음이 바뀐 beat 를 수습한다
    """
    result = copy.deepcopy(ir)
    measures = {measure["index"]: measure for measure in result["measures"]}
    applied: list[dict] = []
    rejected: list[dict] = []
    chord_claims: set = set()

    others, lyric_groups, malformed = _sort_proposals(proposals)
    rejected.extend(malformed)

    for correction in (c for c in others if c.get("op") == "voicing"):
        reason = _apply_voicing(result, correction)
        (rejected.append(_reject(correction, reason)) if reason
         else applied.append(correction))
    realized = _realize_chord_beats(result)

    # chord 를 technique 보다 먼저 본다 — 코드명 보정이 beat 에 음을 만들어줄 수
    # 있어서, 순서가 뒤면 같은 입력이 순서에 따라 다른 결과를 낸다.
    for correction in (c for c in others if c.get("op") == "chord"):
        reason = _apply_chord(result, measures, correction, chord_claims)
        (rejected.append(_reject(correction, reason)) if reason
         else applied.append(correction))

    for correction in others:
        op = correction.get("op")
        if op in ("voicing", "chord"):
            continue
        if op == "technique":
            reason = _apply_technique(measures, correction)
        else:
            reason = f"op {op!r} 를 모른다. {' | '.join(OPS)} 중 하나여야 한다"
        if reason:
            rejected.append(_reject(correction, reason))
        else:
            applied.append(correction)

    for measure_index, group in lyric_groups.items():
        measure = measures.get(measure_index)
        if measure is None:
            reason = f"마디 {measure_index} 가 없다"
        else:
            # 원본을 복사해 시험 적용한다 — 실패 시 마디가 반쯤 바뀌면 안 된다
            trial = copy.deepcopy(measure)
            reason = _apply_lyric_group(trial, group)
            if reason is None:
                measure["beats"] = trial["beats"]
        if reason:
            rejected.extend(_reject(correction, reason) for correction in group)
        else:
            applied.extend(group)

    realized += _realize_chord_beats(result)
    _refresh_chord_warnings(result, measures)
    return result, Outcome(tuple(applied), tuple(rejected), realized)


def _sort_proposals(proposals: list) -> tuple[list[dict], dict, list[dict]]:
    """보정안을 (건별, 마디별 가사 그룹, 형식 불량) 으로 가른다.

    가사 그룹의 키는 **검증을 통과한 정수**여야 한다. `measure` 를 그대로 키로
    쓰면 `True` 와 `1` 이 같은 키가 되어 (`hash(True) == hash(1)`) boolean 보정이
    멀쩡한 마디의 그룹에 섞여 들어간다.
    """
    others: list[dict] = []
    groups: dict[int, list[dict]] = collections.defaultdict(list)
    malformed: list[dict] = []
    for correction in proposals:
        if not isinstance(correction, dict):
            malformed.append(_reject({"raw": correction}, "객체가 아니다"))
        elif correction.get("op") != "lyric":
            others.append(correction)
        else:
            measure_index, reason = _index_of(correction.get("measure"), "measure")
            if reason:
                malformed.append(_reject(correction, reason))
            else:
                groups[measure_index].append(correction)
    return others, groups, malformed

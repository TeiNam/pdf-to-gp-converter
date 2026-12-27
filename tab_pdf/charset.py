"""IR 의 글자를 GP5 가 담을 수 있는 cp949 로 맞춘다."""

import unicodedata

from .build import GP5_ENCODING

SUBSTITUTED = "text_substituted"
# 오류 메시지에 보여줄 문제 글자 앞뒤 글자 수 — 가사 줄은 곡 전체라 통째로 못 보여준다
CONTEXT = 10


class UnsupportedText(ValueError):
    """cp949 에 없고 바꿔 적을 글자도 없다."""


def _is_encodable(text: str) -> bool:
    try:
        text.encode(GP5_ENCODING)
    except UnicodeEncodeError:
        return False
    return True


def _plain(char: str) -> str:
    """악센트를 뗀 글자. 담을 수 있는 글자는 그대로 둔다."""
    if _is_encodable(char):
        return char
    return "".join(c for c in unicodedata.normalize("NFKD", char)
                   if not unicodedata.combining(c))


def fit(ir: dict) -> dict:
    """GP5 에 들어갈 글자를 모두 맞춘 새 IR. 바꾼 글자는 경고로 남긴다.

    코드명은 추출기가 이미 ASCII 로 읽으므로 보지 않는다.
    """
    warnings = []

    def fitted(text: str | None, label: str, measure: int = 0, option: str = ""):
        if not text or _is_encodable(text):
            return text
        text = unicodedata.normalize("NFC", text)
        plain = [_plain(char) for char in text]
        for position, (char, replacement) in enumerate(zip(text, plain)):
            if not _is_encodable(replacement):
                context = text[max(0, position - CONTEXT):position + CONTEXT + 1]
                raise UnsupportedText(
                    f"{label}에 GP5 로 저장할 수 없는 글자 {char!r} 가 있습니다: {context!r}"
                    + (f" — {option} 로 바꿔 적으세요" if option else ""))
        warnings.extend(
            {"measure": measure, "kind": SUBSTITUTED, "detail": f"{label} {char!r}→{new!r}"}
            for char, new in zip(text, plain) if char != new)
        return "".join(plain)

    def sung(beats: list[dict], measure: int) -> list[dict]:
        return [{**beat, "lyric": fitted(beat.get("lyric"), "가사", measure)}
                for beat in beats]

    result = {
        **ir,
        "title": fitted(ir["title"], "제목", option="--title"),
        "artist": fitted(ir["artist"], "아티스트", option="--artist"),
        "rhythm": fitted(ir.get("rhythm", ""), "리듬 지시"),
        "credits": {key: fitted(text, "크레디트")
                    for key, text in ir.get("credits", {}).items()},
        "measures": [
            {**measure, **{key: sung(measure[key], measure["index"])
                           for key in ("beats", "melody") if key in measure}}
            for measure in ir["measures"]],
    }
    if "extra_lyric_rows" in ir:
        result["extra_lyric_rows"] = [
            {**row, "text": fitted(row["text"], "가사", row["start"])}
            for row in ir["extra_lyric_rows"]]
    return {**result, "warnings": [*ir["warnings"], *warnings]}

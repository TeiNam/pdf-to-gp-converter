"""스캔 악보의 그림을 AI 에게 읽힌다. 여기서 받은 값은 모두 검증한 뒤 넘긴다.

음표는 Audiveris 가 읽고, AI 는 글자(제목·코드·가사·진행 기호)와 박자가 안 맞는 마디만
맡는다. 음표마다 번호를 그려 보내 글자가 어느 음의 것인지 번호로 답하게 한다.
"""

import json
import re

import pymupdf

from . import chords, musicxml, verses
from .musicxml import ScanMeasure
from .omr import DPI, ScanStaff

POINTS = 72 / DPI
# 오선에서 그림에 담을 범위 (줄 간격 배수)
ABOVE, BELOW, NEXT_STAFF_CLEARANCE = 6.5, 13.0, 4.0
NUMBER_BAND = 46                    # 번호를 적을 아래 여백 (픽셀)
MEASURE_MARGIN = 60                 # 마디 그림의 양옆 여백 (픽셀)
HEADER_DPI = 110
HEADER_TOP, HEADER_BOTTOM = 0.27, 0.06      # 쪽 높이에서 머리글·꼬리말이 차지하는 비율
MAX_TEXT = 60
MAX_SYLLABLE = 8
BLUE, RED = (0.1, 0.3, 0.9), (0.85, 0.1, 0.1)
REPEATS = ("open", "close", "ending")
SIGNS = {
    "segno": "segno", "coda": "coda", "fine": "Fine", "tocoda": "To Coda",
    "d.s.": "D.S.", "d.s.alcoda": "D.S.alCoda", "d.s.alfine": "D.S.alFine",
    "d.c.": "D.C.", "d.c.alcoda": "D.C.alCoda", "d.c.alfine": "D.C.alFine",
}
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_ONLY_PRINTED = "그림에 인쇄된 것만 읽는다. 아는 노래라도 기억으로 채우지 않는다. JSON 객체만 답한다."

HEADER_PROMPT = f"""\
악보집의 쪽 그림들을 순서대로 받는다. 쪽마다 윗부분과 맨 아랫부분만 이어 붙였다.
곡이 새로 시작하는 쪽에는 큰 제목이 있다. 꼬리말의 '곡명 1/2' 같은 쪽 번호도 참고한다.
{_ONLY_PRINTED}
{{"pages":[{{"page":번호,"score":true,"title":"제목 또는 null","artist":"가수 또는 null",\
"words":"작사 또는 null","music":"작곡 또는 null","tempo":4분음표 기준 빠르기 또는 null}}]}}
- score: 오선 악보가 있으면 true. 표지·목차·빈 쪽은 false.
- title: 그 쪽에서 곡이 새로 시작할 때만. 이어지는 쪽은 null. 띄어쓰기는 자연스럽게 고친다."""

STAFF_PROMPT = f"""\
오선 악보 한 단의 그림을 받는다. 음표와 쉼표마다 아래에 파란 번호가 있고 옅은 세로선이
그 음표와 번호를 잇는다. 마디 첫머리 위의 빨간 M번호는 마디 번호다.
{_ONLY_PRINTED}
{{"chords":[{{"at":번호,"name":"F#m7"}}],"verses":[{{"번호":"음절"}}],\
"signs":[{{"at":번호,"kind":"segno"}}],"repeats":[{{"measure":마디번호,"kind":"open"}}],\
"strum":[마디번호]}}
- chords: 오선 위 코드명. at 은 코드명 첫 글자에 가장 가까운 번호. 샾은 #, 플랫은 b, 분수
  코드는 G/B, m7♭5 는 m7b5, 메이저7 은 M7 로 적는다.
- verses: 오선 아래 가사 행마다 객체 하나, 위에서 아래로. 음절은 바로 위 음표의 번호에 적는다.
  앞 음절을 끄는 줄표는 적지 않는다. 가사가 없으면 [].
- signs: segno, coda, "D.S. al Coda", "D.S. al Fine", "D.C.", "D.C. al Fine", "To Coda",
  "Fine" 중에 인쇄된 것.
- repeats: 점 두 개가 붙은 굵은 마디선과 회차 괄호. 마디 왼쪽의 여는 도돌이표는 open, 오른쪽의
  닫는 도돌이표는 close, 괄호가 시작하는 마디는 ending. 점 없는 겹세로줄은 적지 않는다.
- strum: 음표 대신 사선이나 x 머리로 리듬만 적은 마디의 M번호."""

MEASURE_PROMPT = f"""\
오선 악보 한 마디의 그림과 자동 인식 결과를 받는다. 위쪽의 빨간 두 표시 사이만 읽는다.
인식 결과는 의심스럽다. 그림을 보고 바르게 다시 적는다.
{_ONLY_PRINTED}
{{"time":"4/4","voices":"C5:4 r:8 D5+F5:8 E5~:2"}}
- 음은 이름+옥타브:음가. 높은음자리표 첫째 줄이 E4 다. 조표를 적용한 실제 음을 적고, 플랫 음은
  같은 소리의 샾으로 적는다 (Bb4 → A#4). 화음은 + 로 잇고 쉼표는 r 이다.
- 음가는 1 2 4 8 16 32. 점음표는 '.', 셋잇단·여섯잇단은 't' 를 붙인다 (D5:8t).
- 앞 음에서 붙임줄로 이어진 음은 이름 뒤에 ~ 를 붙인다. 앞 마디에서 이어진 음도 같다.
- 성부가 둘이면 ' | ' 로 나누고 각각 마디를 채운다. 가사가 붙은 성부를 먼저 적는다.
- 사선이나 x 머리로 리듬만 적은 곳은 쉼표로 적는다.
- 음가의 합은 박자표와 정확히 같아야 한다. 이 마디에 박자표가 인쇄돼 있으면 그것을 따른다.
다음에 해당하면 그 항목을 더한다.
- "pickup":true — 못갖춘마디라 짧은 것이 맞다. voices 에는 인쇄된 만큼만 적는다.
- "merge_next":true — 오른쪽 표시가 마디선이 아니라 음표 기둥이다.
- "rest_measures":N — 굵은 가로줄과 숫자 N 으로 적은 여러 마디 쉼표다. voices 에는 마지막 마디를 적는다.
- "empty":true — 음자리표나 기호뿐이고 음표·쉼표·사선·x 머리가 하나도 없다. 사선뿐인 마디는 비지
  않았다. 온쉼표(r:1)로 적는다."""


def _crop(page, x0: float, y0: float, x1: float, y1: float, extra: int = 0):
    """픽셀 좌표로 잘라 낸 그림을 새 쪽에 얹는다. 1픽셀이 1포인트다."""
    clip = pymupdf.Rect(x0, y0, x1, y1) * POINTS & page.rect
    picture = page.get_pixmap(dpi=DPI, clip=clip, colorspace=pymupdf.csGRAY)
    canvas = pymupdf.open()
    sheet = canvas.new_page(width=picture.width, height=picture.height + extra)
    sheet.insert_image(pymupdf.Rect(0, 0, picture.width, picture.height), pixmap=picture)
    return canvas, sheet, clip.x0 / POINTS, clip.y0 / POINTS


def _png(canvas, scale: float = 1.0) -> bytes:
    with canvas:
        return canvas[0].get_pixmap(matrix=pymupdf.Matrix(scale, scale)).tobytes("png")


def _clean(value, limit: int = MAX_TEXT) -> str:
    return " ".join(_CONTROL.sub(" ", value).split())[:limit] if isinstance(value, str) else ""


def _items(answer: dict, key: str) -> list[dict]:
    value = answer.get(key)
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


# ── 머리글 ───────────────────────────────────────────────────────────────────
def header_image(page) -> bytes:
    """쪽의 윗부분과 맨 아랫부분을 이어 붙인다."""
    width, height = page.rect.width, page.rect.height
    top, bottom = height * HEADER_TOP, height * HEADER_BOTTOM
    canvas = pymupdf.open()
    sheet = canvas.new_page(width=width, height=top + bottom)
    for clip, y in ((pymupdf.Rect(0, 0, width, top), 0),
                    (pymupdf.Rect(0, height - bottom, width, height), top)):
        sheet.insert_image(pymupdf.Rect(0, y, width, y + clip.height), pixmap=page.get_pixmap(
            dpi=HEADER_DPI, clip=clip, colorspace=pymupdf.csGRAY))
    return _png(canvas, HEADER_DPI / 72)


def read_headers(ask, numbers: list[int], images: tuple[bytes, ...]) -> dict[int, dict]:
    """쪽 번호마다 머리글. 답이 없는 쪽은 결과에서도 빠진다."""
    answer = ask(HEADER_PROMPT, f"쪽 번호: {', '.join(map(str, numbers))}",
                 images)
    result = {}
    for item in _items(answer, "pages"):
        number, tempo = item.get("page"), item.get("tempo")
        if number in numbers and not isinstance(number, bool):
            result[number] = {
                "score": item.get("score") is not False,
                "tempo": tempo if type(tempo) is int and 20 <= tempo <= 300 else None,
                **{key: _clean(item.get(key)) for key in ("title", "artist", "words", "music")}}
    return result


# ── 한 단 ────────────────────────────────────────────────────────────────────
def staff_image(page, staff: ScanStaff, below: ScanStaff | None, events: list[dict],
                bars: list[tuple[int, float]]) -> bytes:
    sp = staff.spacing
    low = staff.bottom + BELOW * sp
    if below is not None:
        low = min(low, below.top - NEXT_STAFF_CLEARANCE * sp)
    canvas, sheet, left, top = _crop(
        page, staff.left - sp, staff.top - ABOVE * sp, staff.right + 1.5 * sp,
        max(low, staff.bottom + 2 * sp), NUMBER_BAND)
    height = sheet.rect.height
    for number, x in bars:
        sheet.insert_text((x - left + 3, staff.top - top - 3), f"M{number}", fontsize=15, color=RED)
    for number, beat in enumerate(events):
        x = beat["x"] - left + 0.6 * sp
        sheet.draw_line((x, staff.bottom - top + 0.4 * sp), (x, height - 38), color=BLUE,
                        width=2, stroke_opacity=0.35)
        # 촘촘한 음은 번호가 겹치지 않게 두 줄로 엇갈려 적는다
        sheet.insert_text((x - 8, height - (8 if number % 2 else 24)), str(number),
                          fontsize=17, color=BLUE)
    return _png(canvas)


def read_staff(ask, image: bytes, event_count: int, bars: list[int]) -> dict:
    """한 단의 코드·가사·기호. 형식이 어긋난 항목은 `dropped` 에 이유를 남기고 뺀다."""
    answer = ask(STAFF_PROMPT, f"음표 번호 0..{event_count - 1}, 마디 M{bars[0]}..M{bars[-1]}",
                 (image,))
    dropped: list[str] = []

    def position(item) -> int | None:
        at = item.get("at")
        return at if type(at) is int and 0 <= at < event_count else None

    named, signs = [], []
    for item in _items(answer, "chords"):
        name = _clean(item.get("name")).replace("♯", "#").replace("♭", "b").replace(" ", "")
        if position(item) is None or chords.parse(name) is None or not chords.name_fits(name):
            dropped.append(f"코드 {name or item!r}")
        else:
            named.append((position(item), name))
    for item in _items(answer, "signs"):
        kind = SIGNS.get(_clean(item.get("kind")).lower().replace(" ", ""))
        if kind is None or position(item) is None:
            dropped.append(f"기호 {_clean(item.get('kind'))!r}")
        else:
            signs.append((position(item), kind))
    sung = []
    for row in _items(answer, "verses"):
        verse = {}
        for key, value in row.items():
            text = _clean(value, MAX_SYLLABLE).replace(" ", "")
            if (str(key).isdecimal() and int(key) < event_count
                    and any(c.isalpha() for c in text) and text not in verses.HOLD_MARKS):
                verse[int(key)] = text
        if verse:
            sung.append(verse)
    strum = answer.get("strum")
    repeats = {(item.get("measure"), item.get("kind")) for item in _items(answer, "repeats")
               if type(item.get("measure")) is int and item["measure"] in bars
               and item.get("kind") in REPEATS}
    return {"chords": named, "signs": signs, "verses": sung, "dropped": dropped,
            "repeats": sorted(repeats),
            "strum": [n for n in strum if n in bars] if isinstance(strum, list) else []}


# ── 한 마디 ──────────────────────────────────────────────────────────────────
def measure_image(page, measure: ScanMeasure) -> bytes:
    staff = measure.staff
    canvas, sheet, left, _ = _crop(
        page, measure.x0 - MEASURE_MARGIN, staff.top - 5.5 * staff.spacing,
        measure.x1 + MEASURE_MARGIN, staff.bottom + 5.5 * staff.spacing)
    for x in (measure.x0, measure.x1):
        sheet.draw_line((x - left, 0), (x - left, 14), color=RED, width=4)
    return _png(canvas, 1.6)


def reread_measure(ask, image: bytes, measure: ScanMeasure, note: str = "") -> dict:
    """마디를 다시 읽는다. 박자 합을 못 맞춘 답은 ValueError 로 거절한다."""
    beats, unit = measure.time_sig
    answer = ask(MEASURE_PROMPT, "\n".join(filter(None, [
        f"조표 {measure.fifths:+d} (샾 +, 플랫 -). 지금까지의 박자표 {beats}/{unit}.",
        f"인식 결과: {musicxml.to_text(measure.voices) or '(없음)'}", note])), (image,))
    for verdict in ("empty", "merge_next"):
        if answer.get(verdict) is True:
            return {verdict: True}      # 함께 적어 보낸 음표는 검증하지 않은 값이다
    match = re.fullmatch(r"(\d{1,2})/(1|2|4|8|16)", str(answer.get("time")))
    if match is None or not 1 <= int(match.group(1)) <= 32:
        raise ValueError(f"박자표가 이상하다: {answer.get('time')!r}")
    voices = musicxml.from_text(str(answer.get("voices")))[:2]
    signature = int(match.group(1)), int(match.group(2))
    target = ScanMeasure(measure.staff, 0, 0, signature, 0).target
    lengths = [musicxml.voice_length(voice) for voice in voices]
    is_short = answer.get("pickup") is True and lengths[0] < target
    if not is_short and any(length != target for length in lengths):
        raise ValueError(f"음가 합 {json.dumps([float(n) for n in lengths])} 이 "
                         f"{signature[0]}/{signature[1]} 과 다르다")
    rests = answer.get("rest_measures")
    return {"voices": voices[:1] if is_short else voices, "time_sig": signature,
            "pickup": is_short,
            "rests": rests if type(rests) is int and 1 < rests <= 99 else 1}

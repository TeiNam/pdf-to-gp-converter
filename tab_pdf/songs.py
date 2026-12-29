"""PDF 하나에 든 곡들을 쪽 범위로 나눈다."""

import concurrent.futures
import re
import statistics
from dataclasses import dataclass, replace

from . import ai, legacy_fonts, scan_reader, smufl

HEADER_BATCH = 6
HEADER_WORKERS = 4
# 제목은 본문 글자보다 이만큼 크다
TITLE_RATIO = 1.6
MIN_TITLE_SIZE = 16.0
TITLE_AREA = 0.25                   # 제목이 있는 쪽 윗부분
_RANGE = re.compile(r"(\d+)(?:-(\d+))?")


@dataclass(frozen=True)
class Song:
    pages: tuple[int, ...]          # 0부터 세는 쪽 번호
    title: str = ""
    artist: str = ""
    words: str = ""
    music: str = ""
    tempo: int | None = None


def is_scanned(document) -> bool:
    """글자가 하나도 없고 그림이 있으면 스캔본이다."""
    return (not any(page.get_text().strip() for page in document)
            and any(page.get_images() for page in document))


def parse_ranges(text: str, page_count: int) -> list[Song]:
    """'3-4,5' → 곡마다 쪽 범위 하나. 쪽은 1부터 센다."""
    songs = []
    for part in text.split(","):
        match = _RANGE.fullmatch(part.strip())
        first = int(match.group(1)) if match else 0
        last = int(match.group(2) or first) if match else 0
        if not 1 <= first <= last <= page_count:
            raise ValueError(f"쪽 범위가 이상합니다 (1..{page_count}): {part.strip()!r}")
        songs.append(Song(tuple(range(first - 1, last))))
    return songs


def from_text(document) -> list[Song]:
    """글자가 있는 PDF — 쪽 위의 큰 제목에서 곡이 시작한다."""
    starts = {0: ""}
    for index, page in enumerate(document):
        title = _printed_title(page)
        if title:
            starts[index] = title
    return _between(starts, len(document))


def with_headers(document, songs: list[Song], ask) -> list[Song]:
    """쪽 범위를 직접 고른 스캔본 — 첫 쪽의 머리글로 제목과 크레디트를 채운다."""
    headers = _read_headers(document, [song.pages[0] for song in songs], ask)
    return [replace(song, **{key: headers[song.pages[0] + 1][key] for key in (
        "title", "artist", "words", "music", "tempo")})
            if song.pages[0] + 1 in headers else song for song in songs]


def _read_headers(document, indexes: list[int], ask) -> dict[int, dict]:
    """쪽 번호(1부터) → 머리글."""
    pages = [(index + 1, document[index]) for index in indexes]
    batches = [pages[i:i + HEADER_BATCH] for i in range(0, len(pages), HEADER_BATCH)]
    # 그림은 PyMuPDF 가 만들어 스레드에 안전하지 않다 — 여기서 만들고 전송만 겹친다
    calls = [([number for number, _ in batch],
              tuple(scan_reader.header_image(page) for _, page in batch)) for batch in batches]
    headers: dict[int, dict] = {}
    with concurrent.futures.ThreadPoolExecutor(HEADER_WORKERS) as pool:
        for found in pool.map(lambda call: scan_reader.read_headers(ask, *call), calls):
            headers.update(found)
    return headers


def from_images(document, ask) -> list[Song]:
    """스캔본 — 머리글 그림을 AI 가 읽는다."""
    headers = _read_headers(document, list(range(len(document))), ask)
    missing = [number for number in range(1, len(document) + 1) if number not in headers]
    if missing:
        raise ai.AiUnavailable(f"머리글을 읽지 못한 쪽이 있습니다: {missing}")
    songs, current = [], None
    for number in range(1, len(document) + 1):
        header = headers[number]
        if not header["score"]:
            current = None
        elif header["title"] or current is None:
            current = Song((number - 1,), **{key: header[key] for key in (
                "title", "artist", "words", "music", "tempo")})
            songs.append(current)
        else:
            current = songs[-1] = replace(current, pages=(*current.pages, number - 1),
                                          tempo=current.tempo or header["tempo"])
    return songs


def _between(starts: dict[int, str], page_count: int) -> list[Song]:
    order = sorted(starts)
    return [Song(tuple(range(first, last)), title=starts[first])
            for first, last in zip(order, [*order[1:], page_count])]


def _printed_title(page) -> str:
    spans = [span for block in page.get_text("dict")["blocks"] for line in block.get("lines", ())
             for span in line["spans"] if _is_words(span)]
    if not spans:
        return ""
    body = statistics.median(span["size"] for span in spans)
    largest = max(spans, key=lambda span: span["size"])
    size = largest["size"]
    if (size < max(MIN_TITLE_SIZE, TITLE_RATIO * body)
            or largest["bbox"][1] > page.rect.height * TITLE_AREA):
        return ""
    row = sorted((s for s in spans if s["size"] == size
                  and abs(s["bbox"][1] - largest["bbox"][1]) < size / 2),
                 key=lambda s: s["bbox"][0])
    return " ".join("".join(s["text"] for s in row).split())


def _is_words(span) -> bool:
    """음악 글꼴은 음표를 라틴 문자 자리에 담는다 — 낱말로 보지 않는다."""
    text = span["text"].strip()
    if legacy_fonts.is_music(span["font"]) or any(
            smufl.in_range(c, smufl.PRIVATE_USE) for c in text):
        return False
    return sum(c.isalpha() for c in text) >= 2 or any("가" <= c <= "힣" for c in text)

"""스캔 악보의 음표를 Audiveris 로 읽는다.

Audiveris(AGPL)는 따로 설치된 프로그램으로 실행하고 결과 파일만 읽는다. 글자(코드·가사·
제목)는 쓰지 않는다 — 한글과 ♯ 을 자주 틀려 AI 가 그림에서 읽는다 (scan_reader).
"""

import os
import pathlib
import re
import shutil
import subprocess
import xml.etree.ElementTree as ElementTree
import zipfile
from dataclasses import dataclass

# Audiveris 는 PDF 를 이 해상도로 읽는다. 좌표를 맞추려면 그림도 같아야 한다
DPI = 300
# 쪽마다 십여 초 걸린다. 긴 곡도 끝나게 넉넉히 준다
SECONDS_PER_PAGE = 300
_KNOWN_PATHS = (
    "/Applications/Audiveris.app/Contents/MacOS/Audiveris",
    r"C:\Program Files\Audiveris\Audiveris.exe",
    "/opt/audiveris/bin/Audiveris",
)
_SHEET = re.compile(r"sheet#(\d+)/sheet#\1\.xml")


class OmrUnavailable(RuntimeError):
    """Audiveris 가 없거나 악보를 읽지 못했다."""


@dataclass(frozen=True)
class ScanStaff:
    """오선 하나. 좌표는 DPI 해상도의 픽셀이다."""
    page: int
    left: float
    right: float
    top: float
    bottom: float

    @property
    def spacing(self) -> float:
        return (self.bottom - self.top) / 4


def find_audiveris() -> str:
    configured = os.environ.get("AUDIVERIS", "").strip()
    if configured:
        if not os.path.isfile(configured):
            raise OmrUnavailable(f"AUDIVERIS 경로에 파일이 없습니다: {configured}")
        return configured
    found = shutil.which("audiveris") or shutil.which("Audiveris") or next(
        (path for path in _KNOWN_PATHS if os.path.isfile(path)), None)
    if found is None:
        raise OmrUnavailable(
            "스캔 악보를 읽으려면 Audiveris 가 필요합니다. "
            "https://github.com/Audiveris/audiveris/releases 에서 설치하거나, "
            "설치한 실행 파일 경로를 AUDIVERIS 에 적으세요")
    return found


def recognize(pdf_path: str, workdir: str, page_count: int
              ) -> tuple[list[ScanStaff], list[ElementTree.Element]]:
    """악보를 읽어 (오선 목록, MusicXML 뿌리 목록)을 준다. 둘 다 위에서 아래 순서다."""
    command = [find_audiveris(), "-batch", "-transcribe", "-export",
               "-output", workdir, "--", os.path.abspath(pdf_path)]
    try:
        done = subprocess.run(command, capture_output=True, text=True, errors="replace",
                              timeout=SECONDS_PER_PAGE * page_count, check=False)
    except subprocess.TimeoutExpired as exc:
        raise OmrUnavailable(f"Audiveris 가 제시간에 끝나지 않았습니다: {pdf_path}") from exc
    except OSError as exc:
        raise OmrUnavailable(f"Audiveris 를 실행할 수 없습니다: {exc}") from exc
    folder = pathlib.Path(workdir)
    scores, books = sorted(folder.rglob("*.mxl")), sorted(folder.rglob("*.omr"))
    if not scores or not books:
        tail = " / ".join((done.stdout + done.stderr).strip().splitlines()[-3:])
        raise OmrUnavailable(f"Audiveris 가 음표를 찾지 못했습니다: {tail or '출력 없음'}")
    return _read_staves(books[0]), [_read_score(path) for path in scores]


def _read_score(path: pathlib.Path) -> ElementTree.Element:
    with zipfile.ZipFile(path) as archive:
        name = next(n for n in archive.namelist()
                    if n.endswith(".xml") and not n.startswith("META-INF"))
        return ElementTree.fromstring(archive.read(name))


def _read_staves(path: pathlib.Path) -> list[ScanStaff]:
    staves = []
    with zipfile.ZipFile(path) as archive:
        sheets = sorted((int(match.group(1)), name) for name in archive.namelist()
                        if (match := _SHEET.fullmatch(name)))
        for number, name in sheets:
            for staff in ElementTree.fromstring(archive.read(name)).iter("staff"):
                ys = [float(line.find("point").get("y")) for line in staff.findall("lines/line")
                      if line.find("point") is not None]
                if len(ys) == 5:
                    staves.append(ScanStaff(number - 1, float(staff.get("left")),
                                            float(staff.get("right")), min(ys), max(ys)))
    return staves

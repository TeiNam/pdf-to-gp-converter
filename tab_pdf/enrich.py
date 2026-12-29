"""악보에 없는 빠르기·가수·작사·작곡을 제목과 가수명으로 웹에서 찾는다."""

import math

from . import ai
from .scan_reader import _clean

MIN_BPM, MAX_BPM = 30, 300
MIN_SECONDS, MAX_SECONDS = 30, 1200
# 사이트는 같은 곡을 두 배나 절반으로도 적는다
MULTIPLES = (0.5, 1.0, 2.0)
# 악보를 음원보다 오래 연주하게 되는 빠르기는 틀렸다. 반올림만큼은 봐준다
MIN_PACE = 0.9
# 음원 길이를 모를 때 고를 가장 흔한 빠르기
USUAL_BPM = 85

PROMPT = """\
노래의 정보를 웹에서 찾는다. 찾은 것만 적고 짐작하지 않는다. JSON 객체만 답한다.
{"bpm":[숫자],"seconds":숫자 또는 null,"artist":"원곡 가수 또는 null","words":"작사 또는 null",\
"music":"작곡 또는 null","sources":["URL"]}
- bpm: 사이트마다 다르면 모두 적는다. 두 배나 절반으로 고치지 않는다.
- 가수가 주어지면 그 가수가 부른 것을 우선한다. seconds 는 그 음원의 길이(초)다.
- 같은 제목의 다른 노래와 섞지 않는다."""


def look_up(config, title: str, artist: str, file_name: str) -> dict:
    """찾은 값만 담은 dict. 못 찾으면 AiUnavailable 이거나 빈 목록이다."""
    answer = ai.ask_web_json(
        config, PROMPT,
        f"제목: {title}\n가수: {artist or '모름'}\n악보 파일 이름: {file_name or '모름'}",
        f"{f'{artist} {title}' if artist else file_name or title} BPM")
    bpm, seconds = answer.get("bpm"), answer.get("seconds")
    sources = answer.get("sources")
    return {
        "bpm": [float(v) for v in bpm if _between(v, MIN_BPM, MAX_BPM)]
        if isinstance(bpm, list) else [],
        "seconds": float(seconds) if _between(seconds, MIN_SECONDS, MAX_SECONDS) else None,
        "sources": [_clean(s, 200) for s in sources if isinstance(s, str)]
        if isinstance(sources, list) else [],
        **{key: _clean(answer.get(key)) for key in ("artist", "words", "music")}}


def _between(value, low: float, high: float) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and low <= value <= high)


def choose_tempo(candidates: list[float], beats: float, seconds: float | None) -> int | None:
    """배속을 가려 악보에 맞는 4분음표 빠르기를 고른다."""
    options = [bpm * multiple for bpm in candidates for multiple in MULTIPLES
               if MIN_BPM <= bpm * multiple <= MAX_BPM]
    if not options:
        return None
    if not seconds:
        return round(min(options, key=lambda v: abs(math.log2(v / USUAL_BPM))))
    pace = beats * 60 / seconds
    return round(min((v for v in options if v >= pace * MIN_PACE),
                     default=max(options)))


def played_beats(measures: list[dict]) -> float:
    """반복·회차 괄호·D.S. 를 펼친 연주 길이(4분음표 수)."""
    segno = _find(measures, "Segno") or 0
    coda = _find(measures, "Coda")
    total, index, start, turn = 0.0, 0, 0, 1
    jumped, closed = False, set()
    while index < len(measures):
        measure = measures[index]
        if measure.get("repeat_open") and index != start:
            start, turn = index, 1
        volta = measure.get("volta")
        if volta and volta != (2 if jumped else turn):
            index += 1
            continue
        total += 4 * measure["time_sig"][0] / measure["time_sig"][1]
        leaving = measure.get("from_direction") or ""
        if jumped and leaving == "Da Coda" and coda is not None and coda > index:
            index = start = coda
            continue
        if jumped and measure.get("direction") == "Fine":
            break
        if not jumped and leaving.startswith(("Da Segno", "Da Capo")):
            jumped = True
            index = start = segno if "Segno" in leaving else 0
            continue
        if measure.get("repeat_close") and index not in closed and not jumped:
            closed.add(index)
            index, turn = start, 2
            continue
        index += 1
    return total


def _find(measures, direction: str) -> int | None:
    return next((i for i, m in enumerate(measures) if m.get("direction") == direction), None)

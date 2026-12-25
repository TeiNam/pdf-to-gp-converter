"""선율과 가사를 마디에 얹는다. 타브 악보와 오선 악보가 함께 쓴다."""

from dataclasses import dataclass

from . import durations, melody, verses
from .vocal_track import takes_syllable
from .staves import Staff


@dataclass
class _Line:
    first: int                          # 이 단의 첫 마디 번호
    staff: Staff
    raws: list[melody.RawMeasure]
    rows: list[verses.Row]


class Collector:
    """단마다 `add` 로 모으고, 박자표가 확정된 뒤 `finish` 로 마디에 붙인다."""

    def __init__(self) -> None:
        self._state = melody.ReaderState()
        self._lines: list[_Line] = []

    def add(self, geo, staff: Staff, bounds, first: int, *,
            limit: float | None = None, ignore=frozenset()) -> list[melody.RawMeasure]:
        raws = melody.read_staff(geo, staff, bounds, self._state,
                                 limit=limit, ignore=ignore)
        self._lines.append(_Line(first, staff, raws,
                                 verses.read_rows(geo, staff, limit)))
        return raws

    @property
    def has_notes(self) -> bool:
        return any(e.heads for line in self._lines for raw in line.raws for e in raw.events)

    def finish(self, measures: list[dict], warn) -> list[dict]:
        """마디에 `melody` 를 채우고 2절 이하 가사 줄을 돌려준다."""
        every_row = [row for line in self._lines for row in line.rows]
        for line in self._lines:
            line.rows = [row for row in line.rows if verses.is_lyric(row, every_row)]
            for offset, raw in enumerate(line.raws):
                measure = measures[line.first + offset]
                beats, problem = melody.fit_measure(
                    raw, durations.target_quarters(*measure["time_sig"]))
                measure["melody"] = beats
                if problem:
                    warn.add(measure["index"], "melody_mismatch", f"선율: {problem}")
                if raw.graces:
                    warn.add(measure["index"], "melody_grace_dropped",
                             f"선율의 꾸밈음 {raw.graces}개를 옮기지 못했다")
        _drop_broken_ties(measures, warn)
        for line in self._lines:
            self._sing(line, measures, warn)
        return _extra_rows(measures)

    @staticmethod
    def _sing(line: _Line, measures, warn) -> None:
        beats = [(measure["index"], beat)
                 for measure in measures[line.first:line.first + len(line.raws)]
                 for beat in measure["melody"] if _sung(beat)]
        half_head = 0.65 * line.staff.spacing
        notes = [beat["x"] + half_head for _, beat in beats]
        for verse, row in enumerate(row.syllables for row in line.rows):
            if not notes:
                warn.add(line.first, "lyric_lost",
                         f"음이 없는 단의 가사 {len(row)}음절을 버렸다")
                continue
            crowded: dict[int, int] = {}
            for syllable, target in zip(row, verses.assign(row, notes, line.staff.spacing)):
                index, beat = beats[target]
                sung = beat.setdefault("verses", {})
                if verse in sung:
                    crowded[index] = crowded.get(index, 0) + 1
                sung[verse] = sung.get(verse, "") + syllable.text
            for index, count in crowded.items():
                warn.add(index, "lyric_crowding",
                         f"{verse + 1}절 음절 {count}개가 앞 음절과 같은 음에 묶였다")
        for _, beat in beats:
            beat["lyric"] = beat.get("verses", {}).get(0)


def take_over_lyrics(measures: list[dict], warn) -> None:
    """선율이 있으면 가사는 선율에 붙는다 — 기타 beat 에 나눠 담은 것과 그 경고를 걷는다."""
    for measure in measures:
        for beat in measure["beats"]:
            beat["lyric"] = None
    warn.items[:] = [w for w in warn.items if not w["kind"].startswith("lyric_")]


def _sung(beat: dict) -> bool:
    """가사가 붙는 beat — GP8 은 첫 성부에서 쉼표와 붙임줄로 이어진 음을 건너뛴다."""
    return beat["voice"] == 0 and takes_syllable(beat)


def _drop_broken_ties(measures, warn) -> None:
    """같은 성부 바로 앞 beat 에 그 음이 없으면 붙임줄을 떼고 다시 친다.

    GP5 는 같은 성부의 앞 음만 잇는다. 마디마다 음이 많은 쪽을 첫 성부로 두므로 두
    성부 마디의 경계에서 어긋날 수 있다.
    """
    previous: dict[int, set[int]] = {}
    for measure in measures:
        current: dict[int, set[int]] = {}
        for beat in measure["melody"]:
            voice = beat["voice"]
            before = current.get(voice, previous.get(voice, set()))
            for note in beat["notes"]:
                if note["tie"] and note["pitch"] not in before:
                    note["tie"] = False
                    warn.add(measure["index"], "tie_across_voices",
                             "선율의 붙임줄이 다른 성부의 음을 잇는다 — 다시 친다")
            current[voice] = {note["pitch"] for note in beat["notes"]}
        previous = current


def _extra_rows(measures: list[dict]) -> list[dict]:
    """2절 이하를 GP5 가사 줄 형식으로. 음마다 한 토막, 가사 없는 음은 빈 토막이다."""
    sung = [(measure["index"], beat.pop("verses", {})) for measure in measures
            for beat in measure.get("melody", ()) if _sung(beat)]
    rows = []
    for verse in range(1, max((v for _, s in sung for v in s), default=0) + 1):
        start = next((index for index, s in sung if verse in s), None)
        if start is not None:
            rows.append({"start": start, "text": " ".join(
                s.get(verse, "") for index, s in sung if index >= start)})
    return rows

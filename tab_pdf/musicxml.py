"""Audiveris 의 MusicXML 을 마디 목록으로 읽는다. 가로 위치는 그림의 픽셀로 바꾼다."""

import dataclasses
import re
from dataclasses import dataclass
from fractions import Fraction

from . import durations
from .omr import ScanStaff

_TYPES = {"whole": 1, "half": 2, "quarter": 4, "eighth": 8, "16th": 16, "32nd": 32, "64th": 64}
_SEMITONES = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
_TOKEN = re.compile(r"(r|[A-G]#?\d~?(?:\+[A-G]#?\d~?)*):(1|2|4|8|16|32)(\.?)(t?)")
_PITCH = re.compile(r"([A-G])(#?)(\d)(~?)")
TICK = Fraction(1, 192)
# 이보다 짧은 어긋남은 반올림 오차다
TOLERANCE = Fraction(1, 32)
TRIPLET = [3, 2]
# 큰 음표의 음자리표·조표가 차지하는 폭 (줄 간격 배수)
_OPENING = 2.0


@dataclass(frozen=True)
class ScanMeasure:
    staff: ScanStaff
    x0: float
    x1: float
    time_sig: tuple[int, int]
    fifths: int
    voices: tuple[tuple[dict, ...], ...] = ()       # beat 마다 시작 시각 onset 이 있다
    repeat_open: bool = False
    repeat_close: bool = False
    double_end: bool = False
    volta_start: bool = False
    volta_stop: bool = False
    volta: int | None = None
    graces: int = 0
    rests: int = 1                                  # 여러 마디 쉼표의 마디 수
    chords: tuple[tuple[float, str], ...] = ()
    fixed: bool = False

    @property
    def target(self) -> Fraction:
        return Fraction(4 * self.time_sig[0], self.time_sig[1])


def length_of(beat: dict) -> Fraction:
    return Fraction(durations.quarters_of(beat)).limit_denominator(TICK.denominator)


def read_measures(scores, staves: list[ScanStaff]) -> list[ScanMeasure]:
    """단이 바뀔 때마다 다음 오선을 짝지어 마디 목록을 만든다."""
    left, measures = list(staves), []
    signature, fifths = (4, 4), 0
    for score in scores:
        part = max(score.findall("part"), key=lambda p: len(p.findall("measure/note")),
                   default=None)
        if part is None:
            continue
        divisions = 1
        for line in _lines(part):
            if not left:
                return measures
            staff = left.pop(0)
            widths = [float(m.get("width") or 100) for m in line]
            scale, x = (staff.right - staff.left) / sum(widths), staff.left
            for element, width in zip(line, widths):
                reader = _MeasureReader(x, scale, divisions, signature, fifths)
                reader.read(element)
                divisions, signature, fifths = reader.divisions, reader.signature, reader.fifths
                measures.append(ScanMeasure(
                    staff=staff, x0=x, x1=x + width * scale, time_sig=signature,
                    fifths=fifths, voices=tuple(tuple(v) for v in reader.voices.values()),
                    chords=tuple(reader.chords), graces=reader.graces, rests=reader.rests,
                    **reader.marks))
                x += width * scale
    return measures


def _lines(part) -> list[list]:
    lines: list[list] = []
    for measure in part.findall("measure"):
        layout = measure.find("print")
        breaks = layout is not None and "yes" in (layout.get("new-system"),
                                                  layout.get("new-page"))
        if breaks or not lines:
            lines.append([])
        lines[-1].append(measure)
    return lines


class _MeasureReader:
    def __init__(self, x: float, scale: float, divisions: int, signature, fifths: int) -> None:
        self.x, self.scale, self.divisions = x, scale, divisions
        self.signature, self.fifths = signature, fifths
        self.voices: dict[str, list[dict]] = {}
        self.marks: dict[str, bool] = {}
        self.chords: list[tuple[float, str]] = []
        self.graces, self.rests = 0, 1
        self._time, self._last = Fraction(0), None

    def read(self, measure) -> None:
        handlers = {"attributes": self._attributes, "barline": self._barline,
                    "note": self._note, "harmony": self._harmony}
        for element in measure:
            if element.tag in ("backup", "forward"):
                step = Fraction(int(element.findtext("duration")), self.divisions)
                self._time += step if element.tag == "forward" else -step
            elif element.tag in handlers:
                handlers[element.tag](element)

    def _attributes(self, element) -> None:
        self.divisions = int(element.findtext("divisions") or self.divisions)
        if element.findtext("time/beats"):
            self.signature = (int(element.findtext("time/beats")),
                              int(element.findtext("time/beat-type")))
        if element.findtext("key/fifths"):
            self.fifths = int(element.findtext("key/fifths"))
        self.rests = int(element.findtext("measure-style/multiple-rest") or self.rests)

    def _barline(self, element) -> None:
        repeat, ending = element.find("repeat"), element.find("ending")
        if repeat is not None:
            forward = repeat.get("direction") == "forward"
            self.marks["repeat_open" if forward else "repeat_close"] = True
        if element.findtext("bar-style") in ("light-light", "light-heavy"):
            self.marks["double_end"] = True
        if ending is not None:
            start = ending.get("type") == "start"
            self.marks["volta_start" if start else "volta_stop"] = True

    def _harmony(self, element) -> None:
        def note(path: str) -> str:
            alter = {"1": "#", "-1": "b"}.get(element.findtext(f"{path}-alter") or "", "")
            return (element.findtext(f"{path}-step") or "") + alter

        kind = element.find("kind")
        bass = note("bass/bass")
        name = note("root/root") + (kind.get("text") or "" if kind is not None else "")
        self.chords.append((self.x + float(element.get("default-x") or 0) * self.scale,
                            name + (f"/{bass}" if bass else "")))

    def _note(self, element) -> None:
        if element.find("grace") is not None:
            self.graces += 1
            return
        length = Fraction(int(element.findtext("duration") or 0), self.divisions)
        note = _pitch_of(element)
        if element.find("chord") is not None:
            if self._last and note and note["pitch"] not in {
                    n["pitch"] for n in self._last["notes"]}:
                self._last["notes"].append(note)
            return
        change = element.find("time-modification")
        rest = element.find("rest")
        beat = {
            "x": self.x + float(element.get("default-x") or 0) * self.scale,
            "duration": _TYPES.get(element.findtext("type") or "", 4),
            "dotted": element.find("dot") is not None,
            "tuplet": None if change is None else [int(change.findtext("actual-notes")),
                                                   int(change.findtext("normal-notes"))],
            "rest": note is None, "lyric": None, "notes": [note] if note else [],
            "onset": self._time,
            "whole": rest is not None and (rest.get("measure") == "yes"
                                           or element.findtext("type") is None),
        }
        voice = self.voices.setdefault(element.findtext("voice") or "1", [])
        voice.append(beat)
        self._last = beat
        if len(element.findall("dot")) > 1:         # 겹점은 붙임줄로 잇는다
            voice.append({**beat, "duration": beat["duration"] * 4, "dotted": False,
                          "onset": self._time + length_of(beat),
                          "notes": [{**n, "tie": True} for n in beat["notes"]]})
        self._time += length


def _pitch_of(element) -> dict | None:
    head = element.findtext("notehead")
    pitch = element.find("pitch")
    if pitch is None:
        return ({"pitch": 71, "tie": False, "dead": True}
                if element.find("unpitched") is not None else None)
    return {"pitch": 12 * (int(pitch.findtext("octave")) + 1)
            + _SEMITONES[pitch.findtext("step")] + int(float(pitch.findtext("alter") or 0)),
            "tie": any(t.get("type") == "stop" for t in element.findall("tie")),
            "dead": head in ("x", "slash")}


# ── 글로 적은 마디 ───────────────────────────────────────────────────────────
def to_text(voices) -> str:
    """성부를 'C5:4 r:8 D5+F5:8t | …' 로 적는다. AI 와 주고받는 표기다."""
    return " | ".join(" ".join(_beat_text(b) for b in voice) for voice in voices)


def _beat_text(beat: dict) -> str:
    notes = "+".join(_NAMES[n["pitch"] % 12] + str(n["pitch"] // 12 - 1)
                     + ("~" if n["tie"] else "") for n in beat["notes"])
    return (f"{notes or 'r'}:{beat['duration']}" + ("." if beat["dotted"] else "")
            + ("t" if beat["tuplet"] else ""))


def from_text(text: str) -> tuple[tuple[dict, ...], ...]:
    """to_text 의 역. 형식이 틀리면 ValueError. x 는 아직 없다."""
    voices = []
    for part in text.split("|"):
        time, beats = Fraction(0), []
        for token in part.split():
            match = _TOKEN.fullmatch(token)
            if match is None:
                raise ValueError(f"음표 표기를 읽을 수 없다: {token!r}")
            names, value, dot, triplet = match.groups()
            notes = [] if names == "r" else [
                {"pitch": 12 * (int(octave) + 1) + _SEMITONES[step] + bool(sharp),
                 "tie": bool(tie), "dead": False}
                for step, sharp, octave, tie in _PITCH.findall(names)]
            beat = {"x": 0.0, "duration": int(value), "dotted": bool(dot),
                    "tuplet": list(TRIPLET) if triplet else None, "rest": not notes,
                    "lyric": None, "notes": notes, "onset": time, "whole": False}
            beats.append(beat)
            time += length_of(beat)
        if not beats:
            raise ValueError(f"빈 성부다: {text!r}")
        voices.append(tuple(beats))
    return tuple(voices)


def voice_length(voice) -> Fraction:
    return sum((length_of(beat) for beat in voice), Fraction(0))


def replace_voices(measure: ScanMeasure, voices) -> ScanMeasure:
    """새 성부로 바꾼다. 같은 음은 인식된 자리를 물려받고 나머지는 시각으로 어림한다."""
    known = sorted((b for voice in measure.voices for b in voice if b["notes"]),
                   key=lambda b: b["x"])
    opening = measure.x0 + _OPENING * measure.staff.spacing
    return dataclasses.replace(measure, fixed=True, voices=tuple(
        _with_positions(voice, known, opening, measure.x1, measure.target)
        for voice in voices))


def _with_positions(voice, known, x0: float, x1: float, target: Fraction):
    anchors, start = {Fraction(0): x0, target: x1}, 0
    for beat in voice:
        pitches = {n["pitch"] for n in beat["notes"]}
        found = next((i for i in range(start, len(known)) if pitches
                      and pitches & {n["pitch"] for n in known[i]["notes"]}), None)
        # 멀리 건너뛰어 맞추면 뒤의 음이 모두 밀린다
        if found is not None and found - start <= 2:
            anchors[beat["onset"]] = known[found]["x"]
            start = found + 1
    times = sorted(anchors)

    def position(onset: Fraction) -> float:
        before = max(t for t in times if t <= onset)
        after = min((t for t in times if t >= onset), default=before)
        if after == before:
            return anchors[before]
        return anchors[before] + (anchors[after] - anchors[before]) * float(
            (onset - before) / (after - before))

    return tuple({**beat, "x": position(min(beat["onset"], target))} for beat in voice)

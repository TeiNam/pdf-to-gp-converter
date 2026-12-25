"""IR 의 선율을 GP5 Vocal 트랙으로 만든다."""

from guitarpro.models import (
    Beat, BeatStatus, Duration, GuitarString, LyricLine, Lyrics, Measure, Note,
    NoteType, Track, TrackSettings, Voice,
)

TRACK_NUMBER = 2
NAME = "Vocal"
# Choir Aahs. 기타 음색과 달리 GP8 이 옥타브를 옮기지 않아 오선 자리가 원본과 같다
# (GP8 화면으로 확인했다)
MIDI_PROGRAM = 52
CHANNEL, EFFECT_CHANNEL = 2, 3  # 기타 트랙(0·1) 다음 채널
VOICE_SLOTS = 2
VELOCITY = 95
LYRIC_LINES = Lyrics.maxLineCount
# 음높이를 줄·프렛으로만 담는 포맷이라 가상의 줄이 필요하다 (타브는 숨긴다)
STRINGS = (64, 59, 55, 50, 45, 40)
MAX_FRET = 24


def has_melody(ir: dict) -> bool:
    return any(beat["notes"] for measure in ir["measures"]
               for beat in measure.get("melody", ()))


def build(song, ir: dict, as_text: bool) -> Track:
    """선율 트랙. `as_text` 면 가사를 beat 텍스트로 박는다."""
    track = Track(song, number=TRACK_NUMBER, name=NAME)
    track.channel.instrument = MIDI_PROGRAM
    track.channel.channel, track.channel.effectChannel = CHANNEL, EFFECT_CHANNEL
    track.strings = [GuitarString(i + 1, value) for i, value in enumerate(STRINGS)]
    track.settings = TrackSettings(tablature=False, notation=True)
    track.measures.clear()
    for header, measure_ir in zip(song.measureHeaders, ir["measures"]):
        measure = Measure(track, header)
        measure.voices.clear()
        voices = [Voice(measure) for _ in range(VOICE_SLOTS)]
        for beat_ir in measure_ir.get("melody", ()):
            voice = voices[beat_ir["voice"]]
            voice.beats.append(_beat(voice, beat_ir, as_text))
        if not voices[0].beats:
            voices[0].beats.append(
                Beat(voices[0], duration=Duration(value=1), status=BeatStatus.rest))
        measure.voices.extend(voices)
        track.measures.append(measure)
    return track


def _beat(voice, beat_ir: dict, as_text: bool) -> Beat:
    duration = Duration(value=beat_ir["duration"], isDotted=beat_ir["dotted"])
    if beat_ir["tuplet"]:
        duration.tuplet.enters, duration.tuplet.times = beat_ir["tuplet"]
    beat = Beat(voice, duration=duration,
                status=BeatStatus.rest if beat_ir["rest"] else BeatStatus.normal)
    for note, (string, fret) in zip(
            sorted(beat_ir["notes"], key=lambda n: -n["pitch"]),
            fingering([n["pitch"] for n in beat_ir["notes"]])):
        kind = (NoteType.dead if note["dead"]
                else NoteType.tie if note["tie"] else NoteType.normal)
        beat.notes.append(Note(beat, value=fret, string=string, velocity=VELOCITY, type=kind))
    if as_text:
        beat.text = beat_ir["lyric"] or None
    return beat


def fingering(pitches: list[int]) -> list[tuple[int, int]]:
    """높은 음부터 (줄, 프렛). 한 줄에는 한 음만 놓을 수 있다."""
    result, used = [], set()
    for pitch in sorted(pitches, reverse=True):
        while pitch < STRINGS[-1]:
            pitch += 12         # 가장 낮은 줄보다 낮은 음은 옥타브를 올려 음이름을 지킨다
        while pitch > STRINGS[0] + MAX_FRET:
            pitch -= 12
        string = next((i for i, base in enumerate(STRINGS)
                       if i not in used and 0 <= pitch - base <= MAX_FRET), None)
        if string is None:
            continue
        used.add(string)
        result.append((string + 1, pitch - STRINGS[string]))
    return result


def takes_syllable(beat: dict) -> bool:
    """GP8 이 가사 토막을 나눠 주는 beat 인가.

    GP8 화면으로 확인한 규칙이다 — 쉼표와, 모든 음이 붙임줄로 이어진 beat 은 건너뛴다.
    거기에 빈 토막을 두면 그 뒤의 가사가 한 음씩 밀린다.
    """
    return bool(beat["notes"]) and not beat.get("rest") and not all(
        note.get("tie") for note in beat["notes"])


def lyric_text(beats) -> str:
    """beat 목록의 가사를 GP5 가사 줄 문자열로. 가사 없는 음은 빈 토막이 자리를 지킨다."""
    tokens: list[str] = []
    for beat in beats:
        lyric = beat.get("lyric") or ""
        if takes_syllable(beat):
            tokens.append(lyric)
        elif lyric and tokens:
            tokens[-1] += lyric         # 건너뛰는 자리의 가사는 앞 음이 품는다
        elif lyric:
            tokens.append(lyric)
    return " ".join(tokens)


def lyrics_for(ir: dict) -> Lyrics | None:
    """1절은 음마다 한 토막씩, 2절 이하는 추출기가 만든 줄 그대로 담는다."""
    measures = [(m["index"], [b for b in m.get("melody", ()) if b["voice"] == 0])
                for m in ir["measures"]]
    start = next((i for i, beats in measures if any(b["lyric"] for b in beats)), None)
    extra = ir.get("extra_lyric_rows", ())
    if start is None and not extra:
        return None
    lines = [LyricLine(startingMeasure=(start or 0) + 1, lyrics=lyric_text(
        b for i, beats in measures if start is not None and i >= start for b in beats))]
    lines += [LyricLine(startingMeasure=row["start"] + 1, lyrics=row["text"]) for row in extra]
    lines = lines[:LYRIC_LINES]
    lines += [LyricLine() for _ in range(LYRIC_LINES - len(lines))]
    return Lyrics(trackChoice=TRACK_NUMBER, lines=lines)

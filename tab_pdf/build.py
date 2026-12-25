"""IR → pyguitarpro Song. PDF 를 전혀 모른다."""

import contextlib
import os
import tempfile

import guitarpro as gp
from guitarpro.models import (
    Beat, BeatStatus, BeatStrokeDirection, BendEffect, BendPoint, BendType,
    Chord, DirectionSign, Duration, GraceEffect, GraceEffectTransition,
    GuitarString, KeySignature,
    LyricLine, Lyrics, Marker, Measure, MeasureHeader, NaturalHarmonic, Note,
    NoteType, SlideType, Song, TimeSignature, Track, Voice,
)

from . import accompaniment, chords, header, vocal_track

# GP5 는 8비트 charset — 한글 보존에 필요
GP5_ENCODING = "cp949"
GP5_VERSION = (5, 1, 0)
# GP5 는 마디당 voice 슬롯 2개를 기대한다
GP5_VOICE_SLOTS = 2
DEFAULT_VELOCITY = 95
NYLON_GUITAR_MIDI_PROGRAM = 24
# 스트로크 속도. 0 은 "스트로크 없음" 이라 1 이상을 준다
STROKE_VALUE = 1
GUITAR_STRINGS = 6
# GP5 는 가사 줄 5개를 갖는다. 우리는 첫 줄만 쓴다 (곡 전체가 한 줄에 들어간다)
LYRIC_LINE_COUNT = 5
# 가사를 붙일 트랙 번호 (선율 트랙이 있으면 그 트랙이다). GP5 의 trackChoice 는 "가사를 묶을 트랙을 가리키는 int"
# 이고 트랙은 1부터 센다. 0 을 넣으면 어느 트랙에도 묶이지 않아 GP 가 가사를
# 아예 그리지 않는다 — 실측으로 확인한 버그다.
LYRICS_TRACK = 1
# 가사를 어디에 담을지. 둘의 차이는 "누가 음절을 beat 에 배정하는가" 다.
#   row  : GP5 가사 줄. 텍스트 덩어리를 넘기면 **GP 가 알아서 음표에 분배한다**
#          (GP7 파일에도 `<Lyrics dispatched="true">` 로 남아 있다). 가사 전용
#          자리라 Lyrics 창에서 편집되지만, 분배 규칙이 문서화돼 있지 않다.
#   beat : beat 별 텍스트. PDF x 좌표로 계산한 배정을 **그대로 박아 넣는다**.
#          분배 규칙에 기대지 않으므로 어긋날 수 없다.
LYRIC_MODES = ("row", "beat")
DEFAULT_LYRIC_MODE = "row"
# Chord.strings 에서 안 쓰는 줄을 나타내는 값
UNUSED_STRING = -1
# GP5 박자표가 담는 빔 묶음 칸 수
BEAM_SLOTS = 4

_STROKE_DIRECTIONS = {
    "down": BeatStrokeDirection.down,
    "up": BeatStrokeDirection.up,
}


def _apply_stroke(beat: Beat, stroke: str | None) -> None:
    direction = _STROKE_DIRECTIONS.get(stroke or "")
    if direction is None:
        return
    beat.effect.stroke.direction = direction
    beat.effect.stroke.value = STROKE_VALUE


def _key_signature(name: str) -> KeySignature | None:
    """'C'·'Am'·'F# minor' 같은 조성을 조표와 장·단조 모드까지 보존한다."""
    parsed = header.parse_key(name)
    return None if parsed is None else KeySignature(parsed)


def _first_lyric_measure(ir: dict) -> int | None:
    return next((measure["index"] for measure in ir["measures"]
                 if any(beat.get("lyric") for beat in measure["beats"])), None)


def _lyrics_for(ir: dict) -> Lyrics | None:
    """beat 에 배정된 음절을 GP5 가사 줄로 조립한다.

    음절이 없는 beat 는 빈 토큰으로 자리를 지킨다. GP8 이 건너뛰는 자리는
    `vocal_track.takes_syllable` 이 정한다.
    """
    start = _first_lyric_measure(ir)
    if start is None:
        return None
    text = vocal_track.lyric_text(
        beat for measure in ir["measures"] if measure["index"] >= start
        for beat in measure["beats"] if beat.get("voice", 0) == 0)
    lines = [LyricLine(startingMeasure=start + 1, lyrics=text)]
    # 2절 이하는 beat 배정 없이 통째로 넘긴다 — GP 가 같은 선율에 분배한다.
    # 시작 마디는 그 절이 처음 나타난 시스템의 첫 마디다 (1절 시작으로
    # 뭉뚱그리면 뒤에서 시작하는 절이 앞당겨진다)
    lines += [LyricLine(startingMeasure=row["start"] + 1, lyrics=row["text"])
              for row in ir.get("extra_lyric_rows", ())[:LYRIC_LINE_COUNT - 1]]
    lines = lines[:LYRIC_LINE_COUNT]
    lines += [LyricLine() for _ in range(LYRIC_LINE_COUNT - len(lines))]
    return Lyrics(trackChoice=LYRICS_TRACK, lines=lines)


# NoteEffect 의 boolean 플래그로 그대로 떨어지는 연주법.
# GP 는 해머온과 풀오프를 구분하지 않고 한 플래그로 다룬다.
_NOTE_FLAGS = {
    "hammer": "hammer",
    "vibrato": "vibrato",
    "palm_mute": "palmMute",
    "let_ring": "letRing",
    "staccato": "staccato",
    "accent": "accentuatedNote",
    "heavy_accent": "heavyAccentuatedNote",
    "ghost": "ghostNote",
}
_SLIDES = {
    "slide": SlideType.shiftSlideTo,
    "slide_out_down": SlideType.outDownwards,
    "slide_out_up": SlideType.outUpwards,
    "slide_in_below": SlideType.intoFromBelow,
    "slide_in_above": SlideType.intoFromAbove,
}
# pyguitarpro 모델 단위에서 value 1 = 반음이다 (writer 가 파일 스케일로 곱한다).
# 벤드 폭은 악보에 안 적혀 있는 경우가 많아 반음을 기본으로 둔다.
BEND_HALF_STEP = BendEffect.semitoneLength
_BEND_MID = BendEffect.maxPosition // 2

# corrections 가 통과시키는 연주법은 전부 여기서 GP5 로 떨어져야 한다.
# 두 집합이 어긋나면 조용히 무시되므로 테스트로 묶어 둔다.
SUPPORTED_TECHNIQUES = frozenset(_NOTE_FLAGS) | frozenset(_SLIDES) | {
    "bend", "harmonic", "dead"}


def _half_step_bend() -> BendEffect:
    """올렸다가 유지하는 반음 벤드. position 은 0..maxPosition 의 상대 시간이다."""
    return BendEffect(
        type=BendType.bend, value=BEND_HALF_STEP,
        points=[BendPoint(position=0, value=0),
                BendPoint(position=_BEND_MID, value=BEND_HALF_STEP),
                BendPoint(position=BendEffect.maxPosition, value=BEND_HALF_STEP)],
    )


def _apply_technique(note: Note, kind: str) -> bool:
    """연주법 하나를 노트에 붙인다. GP5 로 옮길 수 없으면 False."""
    flag = _NOTE_FLAGS.get(kind)
    if flag is not None:
        setattr(note.effect, flag, True)
        return True
    slide = _SLIDES.get(kind)
    if slide is not None:
        if slide not in note.effect.slides:
            note.effect.slides.append(slide)
        return True
    if kind == "bend":
        note.effect.bend = _half_step_bend()
        return True
    if kind == "harmonic":
        note.effect.harmonic = NaturalHarmonic()
        return True
    if kind == "dead":
        note.type = NoteType.dead
        return True
    return False


def _apply_techniques(beat: Beat, techniques: list[dict]) -> None:
    """연주법을 노트에 붙인다. `string` 이 None 이면 그 beat 의 모든 음에 붙인다.

    악센트처럼 악보 위·아래에 그려지는 표기는 한 줄이 아니라 그 박 전체에 걸린다.
    """
    for technique in techniques:
        string = technique.get("string")
        for note in beat.notes:
            if string is None or note.string == string:
                _apply_technique(note, technique["kind"])


def _make_chord_diagram(name: str,
                        voicing: tuple[tuple[int, int], ...] | None) -> Chord | None:
    """코드명에 다이어그램을 만든다. 보이싱을 모르면 None.

    GP5 는 다이어그램을 beat 에 붙인다. 트랙 단위 코드 목록(첫 페이지 상단에 모아
    보여주는 것)은 GP7/8 의 DiagramCollection 기능이라 GP5 포맷에는 자리가 없다.

    `Chord.strings` 는 인덱스 0 = 1번줄(고음 E) … 5 = 6번줄이고 미사용은 -1 이다.
    """
    if not voicing:
        return None
    by_string = dict(voicing)
    strings = [by_string.get(i + 1, UNUSED_STRING) for i in range(GUITAR_STRINGS)]
    fretted = [fret for fret in strings if fret > 0]
    return Chord(
        length=GUITAR_STRINGS, name=name, firstFret=min(fretted, default=1),
        strings=strings, show=True, newFormat=True,
    )


def _make_header(measure_ir: dict, key: KeySignature | None) -> MeasureHeader:
    header = MeasureHeader(number=measure_ir["index"] + 1)
    fifths = measure_ir.get("key_fifths")
    if fifths is not None and (key is None or key.value[0] != fifths):
        key = KeySignature((fifths, 0))         # 곡 중간의 전조
    numerator, denominator = measure_ir["time_sig"]
    signature = TimeSignature()
    signature.numerator = numerator
    signature.denominator.value = denominator
    if denominator == 8 and numerator % 3 == 0:
        # 점음표 박자의 8분음표는 셋씩 묶는다 — 기본값(둘씩)이면 12/8 이 4/4 처럼 보인다
        groups = numerator // 3
        signature.beams = [3] * min(groups, BEAM_SLOTS) + [0] * (BEAM_SLOTS - groups)
    header.timeSignature = signature
    if key is not None:
        header.keySignature = key
    # 곡 진행 기호 — 세뇨·코다는 도착점(direction), D.S./To Coda 는 도약점
    if measure_ir.get("direction"):
        header.direction = DirectionSign(measure_ir["direction"])
    if measure_ir.get("from_direction"):
        header.fromDirection = DirectionSign(measure_ir["from_direction"])
    if measure_ir.get("repeat_open"):
        header.isRepeatOpen = True
    if measure_ir.get("repeat_close"):
        header.repeatClose = 1          # 반복 횟수 표기가 없으면 한 번 되풀이
    if measure_ir.get("volta"):
        header.repeatAlternative = 1 << (measure_ir["volta"] - 1)     # 회차별 비트
    return header


def build_song(ir: dict, *, lyric_mode: str = DEFAULT_LYRIC_MODE) -> Song:
    """IR 을 pyguitarpro Song 으로 만든다.

    `lyric_mode` 는 가사를 어디에 담을지 고른다 — LYRIC_MODES 주석 참고.
    """
    if lyric_mode not in LYRIC_MODES:
        raise ValueError(f"lyric_mode 는 {' | '.join(LYRIC_MODES)} 중 하나여야 합니다: "
                         f"{lyric_mode!r}")
    credits = ir.get("credits", {})
    song = Song(title=ir.get("title", ""), artist=ir.get("artist", ""),
                tempo=ir.get("tempo", 80),
                # 악보 머리글에서 읽은 것 — 버리면 크레디트가 사라진다
                subtitle=ir.get("rhythm", ""),
                words=credits.get("words", ""),
                music=credits.get("music", ""),
                tab=credits.get("arranger", ""))
    key = _key_signature(ir.get("key", ""))
    if key is not None:
        song.key = key
    song.tracks.clear()
    song.measureHeaders.clear()

    track = Track(song, name="Guitar")
    track.channel.instrument = NYLON_GUITAR_MIDI_PROGRAM
    track.offset = ir.get("capo", 0)        # GP5 의 카포 필드
    track.strings = [GuitarString(i + 1, value)
                     for i, value in enumerate(ir["tuning"])]
    track.measures.clear()

    previous_chord, previous_style = None, None
    for measure_ir in ir["measures"]:
        header = _make_header(measure_ir, key)
        style = measure_ir.get("style")
        if style is not None and style != previous_style:
            header.marker = Marker(accompaniment.STYLE_NAMES[style])
        previous_style = style
        song.measureHeaders.append(header)

        measure = Measure(track, header)
        measure.voices.clear()
        voices = [Voice(measure) for _ in range(GP5_VOICE_SLOTS)]
        for beat_ir in measure_ir["beats"]:
            voice = voices[beat_ir.get("voice", 0)]
            # 음이 없는 beat(명시적 쉼표, 보이싱 모르는 슬래시)은 GP 표준대로
            # rest 로 쓴다 — normal/0노트는 GP 가 그리지 못하는 비정상 인코딩이다
            is_silent = beat_ir.get("rest") or not beat_ir["notes"]
            duration = Duration(value=beat_ir["duration"],
                                isDotted=beat_ir["dotted"])
            if beat_ir.get("tuplet"):
                duration.tuplet.enters, duration.tuplet.times = beat_ir["tuplet"]
            beat = Beat(
                voice,
                duration=duration,
                status=BeatStatus.rest if is_silent else BeatStatus.normal,
            )
            for note_ir in beat_ir["notes"]:
                if note_ir.get("dead"):
                    note_type = NoteType.dead
                elif note_ir.get("tie"):
                    note_type = NoteType.tie
                else:
                    note_type = NoteType.normal
                note = Note(
                    beat, value=note_ir["fret"], string=note_ir["string"],
                    velocity=DEFAULT_VELOCITY, type=note_type,
                )
                if note_ir.get("grace_fret") is not None:
                    note.effect.grace = GraceEffect(
                        fret=note_ir["grace_fret"],
                        transition=getattr(
                            GraceEffectTransition,
                            note_ir.get("grace_transition", "none"),
                            GraceEffectTransition.none))
                beat.notes.append(note)
            _apply_stroke(beat, beat_ir.get("stroke"))
            _apply_techniques(beat, beat_ir.get("techniques", ()))
            if lyric_mode == "beat":
                # x 좌표로 계산한 배정을 그대로 박는다 — GP 의 분배 규칙을 안 탄다
                beat.text = beat_ir.get("lyric") or None
            chord_name = beat_ir.get("chord")
            if chord_name and chord_name != previous_chord:
                diagram = _make_chord_diagram(
                    chord_name, chords.voicing_in(ir, chord_name))
                if diagram is not None:
                    beat.effect.chord = diagram
                previous_chord = chord_name
            voice.beats.append(beat)
        if not any(voice.beats for voice in voices):
            # 빈 마디를 beat 0개로 쓰면 GP 가 그리지 못한다 — 온쉼표 하나로 채운다
            voices[0].beats.append(Beat(voices[0], duration=Duration(value=1),
                                       status=BeatStatus.rest))
        measure.voices.extend(voices)
        track.measures.append(measure)

    song.tracks.append(track)
    if vocal_track.has_melody(ir):
        song.tracks.append(vocal_track.build(song, ir, lyric_mode == "beat"))
    if lyric_mode == "row":
        lyrics = (vocal_track.lyrics_for(ir) if vocal_track.has_melody(ir)
                  else _lyrics_for(ir))
        if lyrics is not None:
            song.lyrics = lyrics
    return song


def write_gp5(song: Song, file_path: str) -> None:
    """.gp5 로 쓴다. 인코딩은 고정 — 한글 제목이 깨지면 안 된다.

    임시 파일에 다 쓴 뒤 바꿔치기한다 — 직렬화가 도중에 실패해도 같은
    경로의 기존 파일이 잘리지 않는다. 임시 이름은 mkstemp 로 만든다 —
    예측 가능한 `<이름>.tmp` 는 심볼릭 링크를 심어 임의 파일을 덮어쓰게
    할 수 있고, 같은 출력을 향한 동시 변환끼리도 충돌한다.
    """
    directory = os.path.dirname(os.path.abspath(file_path))
    handle, tmp_path = tempfile.mkstemp(
        prefix=os.path.basename(file_path) + ".", dir=directory)
    os.close(handle)
    try:
        gp.write(song, tmp_path, version=GP5_VERSION, encoding=GP5_ENCODING)
        # mkstemp 는 0600 으로 만든다 — 그대로 두면 산출물이 사용자 전용이
        # 된다. 덮어쓰기면 기존 파일의 권한을, 새 파일이면 관례(644)를 쓴다.
        # umask 를 읽으려 os.umask 를 만지면 프로세스 전역 상태라 위험하다.
        try:
            mode = os.stat(file_path).st_mode & 0o777
        except FileNotFoundError:
            mode = 0o644
        os.chmod(tmp_path, mode)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(tmp_path)
        raise
    os.replace(tmp_path, file_path)

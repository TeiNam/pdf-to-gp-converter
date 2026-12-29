"""스캔본 — Audiveris 와 AI 를 대신하는 값으로 읽기부터 .gp5 까지 확인한다."""

import re
import xml.etree.ElementTree as ElementTree

import guitarpro as gp
import pymupdf
import pytest

import convert
from tab_pdf import ai, build, musicxml, omr, scan_reader, scanned, songs

STAVES = [omr.ScanStaff(0, 200, 1000, 400, 480), omr.ScanStaff(0, 200, 1000, 800, 880)]
DIVISIONS = 4


def _note(step, length, kind, *, octave=5, x=20, extra=""):
    head = f"<pitch><step>{step}</step><octave>{octave}</octave></pitch>" if step else "<rest/>"
    return (f'<note default-x="{x}">{head}<duration>{length}</duration><voice>1</voice>'
            f"<type>{kind}</type>{extra}</note>")


def _score(*measures, breaks=()):
    """마디 XML 들로 악보를 만든다. `breaks` 의 마디에서 단이 바뀐다."""
    body = "".join(
        f'<measure number="{i}" width="100">'
        + ('<print new-system="yes"/>' if i in breaks else "")
        + (f"<attributes><divisions>{DIVISIONS}</divisions><key><fifths>0</fifths></key>"
           "<time><beats>4</beats><beat-type>4</beat-type></time></attributes>" if not i else "")
        + m + "</measure>" for i, m in enumerate(measures))
    return ElementTree.fromstring(f"<score-partwise><part id='P1'>{body}</part></score-partwise>")


WHOLE = _note("C", 16, "whole")
FOUR = "".join(_note(s, 4, "quarter", x=10 + 22 * i) for i, s in enumerate("CDEF"))
SHORT = _note("C", 4, "quarter") + _note("D", 4, "quarter", x=40)


def _scan_pdf(path, pages=1):
    """글자 없이 그림만 있는 PDF."""
    with pymupdf.open() as document:
        for _ in range(pages):
            page = document.new_page()
            page.insert_image(page.rect, pixmap=pymupdf.Pixmap(
                pymupdf.csGRAY, pymupdf.IRect(0, 0, 60, 80), False))
        document.save(path)
    return path


def _ask(staff=None, measure=None, header=None):
    """프롬프트 종류에 따라 답하는 가짜 AI."""
    def ask(system, user, images=()):
        assert images and all(image.startswith(b"\x89PNG") for image in images)
        answer = {scan_reader.STAFF_PROMPT: staff, scan_reader.MEASURE_PROMPT: measure,
                  scan_reader.HEADER_PROMPT: header}[system]
        return answer(user) if callable(answer) else answer or {}
    return ask


def _read(tmp_path, monkeypatch, score, ask, staves=STAVES):
    monkeypatch.setattr(omr, "recognize", lambda *_: (staves, [score]))
    with pymupdf.open(_scan_pdf(tmp_path / "scan.pdf")) as document:
        return scanned.read(document, (0,), ask)


def _ir(score):
    from tab_pdf import extract
    return scanned.to_ir(score, extract._Warnings(), title="t", artist="a", credits={},
                         tuning=extract.STANDARD_TUNING, tempo=80, tempo_source="지정")


# ── 표기 ─────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("text", [
    "C5:4 r:8 D#5+F5:8. E5~:16 | A3:1", "C5:8t D5:8t E5:8t r:2."])
def test_measure_text_round_trips(text):
    assert musicxml.to_text(musicxml.from_text(text)) == text


@pytest.mark.parametrize("text", ["", "H5:4", "C5:3", "C5:4 |", "Bb4:4"])
def test_unreadable_measure_text_is_refused(text):
    with pytest.raises(ValueError):
        musicxml.from_text(text)


def test_measures_get_picture_coordinates():
    measures = musicxml.read_measures([_score(WHOLE, FOUR, WHOLE, breaks=(2,))], STAVES)
    assert [(m.staff.top, m.x0, m.x1) for m in measures] == [
        (400, 200, 600), (400, 600, 1000), (800, 200, 1000)]
    assert [round(b["x"]) for b in measures[1].voices[0]] == [640, 728, 816, 904]


# ── AI 답의 검증 ─────────────────────────────────────────────────────────────
def test_staff_reading_drops_what_it_cannot_use():
    answer = {"chords": [{"at": 0, "name": "B♭m7"}, {"at": 9, "name": "C"}, {"at": 1, "name": "Intro"}],
              "verses": [{"0": "가", "1": "-", "7": "밖", "x": "나"}, "문자열"],
              "signs": [{"at": 1, "kind": "D.S. al Coda"}, {"at": 0, "kind": "rm -rf"}],
              "strum": [1, 99],
              "repeats": [{"measure": 2, "kind": "close"}, {"measure": 9, "kind": "open"},
                          {"measure": 1, "kind": "maybe"}]}
    result = scan_reader.read_staff(lambda *_: answer, b"", 2, [1, 2])
    assert result["chords"] == [(0, "Bbm7")]
    assert result["verses"] == [{0: "가"}]
    assert result["signs"] == [(1, "D.S.alCoda")]
    assert result["strum"] == [1]
    assert result["repeats"] == [(2, "close")]
    assert len(result["dropped"]) == 3


@pytest.mark.parametrize("answer", [
    {"time": "4/4", "voices": "C5:4"}, {"time": "4/0", "voices": "C5:1"},
    {"time": "4/4", "voices": "C5:1 | D5:2"}, {"voices": "C5:1"}, {}])
def test_measures_that_do_not_add_up_are_refused(answer):
    measure = musicxml.read_measures([_score(SHORT)], STAVES)[0]
    with pytest.raises(ValueError):
        scan_reader.reread_measure(lambda *_: answer, b"", measure)


# ── 의심스러운 마디 ──────────────────────────────────────────────────────────
def test_only_doubtful_measures_are_read_again(tmp_path, monkeypatch):
    asked = []

    def measure(user):
        asked.append(user)
        return {"time": "4/4", "voices": "C5:2 D5:2"}
    score = _read(tmp_path, monkeypatch, _score(WHOLE, SHORT, FOUR), _ask(measure=measure))
    assert len(asked) == 1
    assert [musicxml.to_text(m.voices) for m in score.measures] == [
        "C5:1", "C5:2 D5:2", "C5:4 D5:4 E5:4 F5:4"]
    assert [(n, kind) for n, kind, _ in score.notes] == [(1, "scan_reread")]


def test_measure_the_ai_cannot_fix_is_padded_and_warned(tmp_path, monkeypatch):
    score = _read(tmp_path, monkeypatch, _score(WHOLE, SHORT, WHOLE),
                  _ask(measure={"time": "4/4", "voices": "C5:4"}))
    assert [(n, kind) for n, kind, _ in score.notes] == [(1, "melody_mismatch")]
    beats = _ir(score)["measures"][1]["melody"]
    assert sum(4 / b["duration"] for b in beats) == 4


def test_note_stem_taken_for_a_barline_is_merged(tmp_path, monkeypatch):
    def measure(user):
        if "C5:4 D5:4 | C5:4 D5:4" in user:
            return {"time": "4/4", "voices": "C5:4 D5:4 C5:4 D5:4"}
        return {"merge_next": True, "time": "4/4", "voices": "C5:4 D5:4"}
    score = _read(tmp_path, monkeypatch, _score(WHOLE, SHORT, SHORT, FOUR), _ask(measure=measure))
    assert [musicxml.to_text(m.voices) for m in score.measures] == [
        "C5:1", "C5:4 D5:4 C5:4 D5:4", "C5:4 D5:4 E5:4 F5:4"]


def test_long_rest_pickup_and_empty_heads(tmp_path, monkeypatch):
    def measure(user):
        if "E5:4" in user:
            return {"time": "4/4", "voices": "r:2. E5:4", "rest_measures": 4}
        if "(없음)" in user:
            return {"empty": True}
        return {"time": "4/4", "voices": "G4:4", "pickup": True}
    score = _read(tmp_path, monkeypatch, _score(
        _note("G", 4, "quarter", octave=4), _note("E", 4, "quarter"), "", WHOLE),
        _ask(measure=measure))
    assert [m.time_sig for m in score.measures] == [(1, 4)] + [(4, 4)] * 5
    assert [musicxml.to_text(m.voices) for m in score.measures] == [
        "G4:4", "", "", "", "r:2. E5:4", "C5:1"]


def test_second_ending_follows_the_first(tmp_path, monkeypatch):
    start = '<barline><ending number="3" type="start"/></barline>'
    close = '<barline location="right"><repeat direction="backward"/></barline>'
    score = _read(tmp_path, monkeypatch, _score(
        WHOLE, start + WHOLE, WHOLE + close, WHOLE, WHOLE), None)
    assert [m.volta for m in score.measures] == [None, 1, 1, 2, None]


def test_first_ending_survives_a_missed_repeat_sign(tmp_path, monkeypatch):
    start = '<barline><ending number="1" type="start"/></barline>'
    score = _read(tmp_path, monkeypatch, _score(
        WHOLE, start + WHOLE, WHOLE, start + WHOLE, WHOLE), None)
    assert [m.volta for m in score.measures] == [None, 1, 1, 2, None]
    assert [m.repeat_close for m in score.measures] == [False, False, True, False, False]


def test_moving_voice_is_the_melody_when_the_bass_is_as_long(tmp_path, monkeypatch):
    bass = _note("C", 16, "whole", octave=3).replace("<voice>1<", "<voice>2<")
    score = _read(tmp_path, monkeypatch, _score(
        bass + "<backup><duration>16</duration></backup>" + FOUR), None)
    melody = _ir(score)["measures"][0]["melody"]
    assert [len([b for b in melody if b["voice"] == v]) for v in (0, 1)] == [4, 1]


# ── 글자 ─────────────────────────────────────────────────────────────────────
def test_chords_lyrics_and_signs_reach_the_guitar_pro_file(tmp_path, monkeypatch):
    staff = {"chords": [{"at": 0, "name": "C"}, {"at": 3, "name": "G7"}],
             "verses": [{"0": "가", "1": "나"}, {"0": "다"}],
             "signs": [{"at": 1, "kind": "segno"}], "strum": []}
    ir = _ir(_read(tmp_path, monkeypatch, _score(WHOLE, FOUR), _ask(staff=staff)))
    assert [t["name"] for m in ir["measures"] for t in m["chord_row"]] == ["C", "G7"]
    assert ir["measures"][1]["direction"] == "Segno"
    out = tmp_path / "o.gp5"
    build.write_gp5(build.build_song(ir), str(out))
    song = gp.parse(str(out), encoding=build.GP5_ENCODING)
    assert [line.lyrics.split() for line in song.lyrics.lines[:2]] == [["가", "나"], ["다"]]
    assert [n.realValue for b in song.tracks[1].measures[1].voices[0].beats for n in b.notes] == [
        72, 74, 76, 77]


def test_strum_only_measures_are_silent_in_the_melody(tmp_path, monkeypatch):
    ir = _ir(_read(tmp_path, monkeypatch, _score(FOUR, WHOLE), _ask(staff={"strum": [1]})))
    assert all(b["rest"] for b in ir["measures"][0]["melody"])
    assert not ir["measures"][1]["melody"][0]["rest"]


def test_repeats_come_from_the_picture(tmp_path, monkeypatch):
    staff = {"repeats": [{"measure": 1, "kind": "open"}, {"measure": 2, "kind": "ending"},
                         {"measure": 2, "kind": "close"}, {"measure": 3, "kind": "ending"}]}
    ir = _ir(_read(tmp_path, monkeypatch, _score(WHOLE, WHOLE, WHOLE), _ask(staff=staff)))
    assert [(m.get("repeat_open"), m.get("repeat_close"), m.get("volta"))
            for m in ir["measures"]] == [(True, None, None), (None, True, 1), (None, None, 2)]


def test_failed_staff_reading_is_a_defect_not_a_crash(tmp_path, monkeypatch):
    def broken(_):
        raise ai.AiUnavailable("한도 초과")
    ir = _ir(_read(tmp_path, monkeypatch, _score(WHOLE), _ask(staff=broken)))
    assert [w["kind"] for w in ir["warnings"]] == ["ai_batch_failed"]


# ── 곡 나누기와 CLI ──────────────────────────────────────────────────────────
def _header(user):
    titles = {2: "첫 곡", 4: "둘째/곡"}
    return {"pages": [{"page": n, "score": n > 1, "title": titles.get(n), "artist": "가수"}
                      for n in map(int, re.findall(r"\d+", user))]}


def test_scanned_book_is_split_by_titles(tmp_path):
    with pymupdf.open(_scan_pdf(tmp_path / "book.pdf", pages=5)) as document:
        assert songs.is_scanned(document)
        found = songs.from_images(document, _ask(header=_header))
    assert [(s.title, s.pages) for s in found] == [("첫 곡", (1, 2)), ("둘째/곡", (3, 4))]


@pytest.mark.parametrize("text", ["0-1", "3-2", "9", "a", ""])
def test_bad_page_ranges_are_refused(text):
    with pytest.raises(ValueError):
        songs.parse_ranges(text, 5)


def test_cli_converts_a_scanned_book(tmp_path, monkeypatch):
    """곡마다 .gp5 와 나눈 PDF 를 만들고, 한 곡이 실패해도 나머지는 남긴다."""
    class Inline:                       # 자식 프로세스에는 가짜 함수가 전해지지 않는다
        def __init__(self, *_):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def submit(self, function, *args):
            import concurrent.futures
            future = concurrent.futures.Future()
            future.set_result(function(*args))
            return future

    calls = []

    def recognize(*_):
        calls.append(1)
        if len(calls) > 1:
            raise omr.OmrUnavailable("음표 없음")
        return STAVES, [_score(WHOLE)]
    fake = _ask(header=_header, staff={"chords": [{"at": 0, "name": "C"}]})
    monkeypatch.setattr(convert.concurrent.futures, "ProcessPoolExecutor", Inline)
    monkeypatch.setattr(ai, "load_config", lambda: ai.Config("openai", "stub"))
    monkeypatch.setattr(ai, "ask_json", lambda _config, *args: fake(*args))
    monkeypatch.setattr(omr, "recognize", recognize)
    book = _scan_pdf(tmp_path / "book.pdf", pages=5)
    assert convert.main([str(book), "--no-web"]) == 1
    assert sorted(p.name for p in (tmp_path / "gp" / "book").iterdir()) == [
        "01 첫 곡.gp5", convert.NOTES_FILE]
    assert sorted(p.name for p in (tmp_path / "book").iterdir()) == ["01 첫 곡.pdf", "02 둘째 곡.pdf"]
    assert "음표 없음" in (tmp_path / "gp" / "book" / convert.NOTES_FILE).read_text(encoding="utf-8")


def test_scan_without_audiveris_says_how_to_get_it(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("AUDIVERIS", "/없는/경로")
    assert convert.main([str(_scan_pdf(tmp_path / "s.pdf"))]) == 2
    err = capsys.readouterr().err
    assert "AUDIVERIS" in err and "쓰지 않고 변환합니다" in err


def test_audiveris_path_in_dotenv_works_without_ai(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(ai, "load_dotenv",
                        lambda: monkeypatch.setenv("AUDIVERIS", "/env/에/적은/경로"))
    assert convert.main([str(_scan_pdf(tmp_path / "s.pdf")), "--no-ai"]) == 2
    assert "/env/에/적은/경로" in capsys.readouterr().err

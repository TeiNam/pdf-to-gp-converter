"""오선 선율·가사와, 타브 없는 멜로디 악보. 좌표는 직접 만든 기하로 PDF 없이 돈다."""

import subprocess
import unicodedata
from pathlib import Path

import guitarpro as gp
import pymupdf
import pytest

from tab_pdf import (
    build, durations, extract, geometry, leadsheet, legacy_fonts, melody, smufl, staves,
    verses, vocal_track,
)

PDF_DIR = Path(__file__).resolve().parents[1] / "pdf"
YS = (100., 105., 110., 115., 120.)
STAFF = staves.Staff(YS, 40., 400.)
CODES = {name: chr(code) for code, name in smufl.NAMES.items()}
E4 = 120.                       # 높은음자리표 맨 아랫줄. 한 음 올라갈 때마다 2.5pt 위


def glyph(x, y, char, size=20., width=6.):
    return geometry.Glyph(x, y, x + width, CODES.get(char, char), "test", size)


class Sheet:
    """오선 하나짜리 악보를 조립한다."""

    def __init__(self, bars=(200., 400.)):
        self.geo = geometry.PageGeometry(
            hlines=[geometry.HLine(y, 40., 400.) for y in YS],
            vlines=[geometry.VLine(x, YS[0], YS[-1]) for x in bars],
            glyphs=[glyph(42, 115, "gClef")])

    def note(self, x, step=0, value=4, *, dot=False, up=True, size=20.):
        """step 은 E4 에서 몇 음 위인가."""
        y = E4 - 2.5 * step
        head = {1: "noteheadWhole", 2: "noteheadHalf"}.get(value, "noteheadBlack")
        self.geo.glyphs.append(glyph(x, y, head, size))
        if value > 1:
            stem = (geometry.VLine(x + 6, y - 17, y) if up else geometry.VLine(x, y, y + 17))
            self.geo.vlines.append(stem)
            if value > 4:
                flag = {8: "flag8th", 16: "flag16th"}[value] + ("Up" if up else "Down")
                self.geo.glyphs.append(glyph(stem.x, y - 10 if up else y + 10, flag))
        if dot:
            self.geo.glyphs.append(glyph(x + 8, y - 1, "augmentationDot", width=2))
        return self

    def add(self, x, y, char, **kwargs):
        self.geo.glyphs.append(glyph(x, y, char, **kwargs))
        return self

    def text(self, x, y, word, size=9.):
        for i, char in enumerate(word):
            self.geo.glyphs.append(glyph(x + 5 * i, y, char, size, width=5))
        return self

    def tie(self, x0, x1, step):
        y = E4 - 2.5 * step + 4
        self.geo.curves.append(geometry.Curve(x0 + 5, y, x1 + 1, y, False))
        return self

    def read(self, style="hold"):
        warn = extract._Warnings()
        result = leadsheet.extract_measures(
            [self.geo], warn, (4, 4), (64, 59, 55, 50, 45, 40), style=style)
        return result, warn


def pitches(measure):
    return [[n["pitch"] for n in b["notes"]] for b in measure["melody"]]


def lengths(measure):
    return [durations.quarters_of(b) for b in measure["melody"]]


def filled(sheet, start=220., step=0):
    """둘째 마디를 온음표로 채운다."""
    return sheet.note(start, step, 1)


# ── 옛 폰트 ──────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("font, char, expected", [
    ("ABCDEF+Maestro", "œ", "noteheadBlack"), ("INPILL+Opus", "Ï", "noteheadBlack"),
    ("X+Maestro", "\uf0cf", "noteheadBlack"), ("X+Maestro", "Œ", "restQuarter"),
    ("X+Opus", "Î", "restQuarter"), ("X+OpusSpecial", "ª", "augmentationDot"),
])
def test_legacy_symbols_become_smufl(font, char, expected):
    assert smufl.name(legacy_fonts.translate(font, char)) == expected


@pytest.mark.parametrize("font", ["TimesNewRomanPSMT", "X+EngraverTextT", "X+OpusText"])
def test_text_fonts_are_left_alone(font):
    assert legacy_fonts.translate(font, "b") == "b"


# ── 음높이·음가 ──────────────────────────────────────────────────────────────
def test_values_and_pitches_come_from_the_notation():
    sheet = Sheet().note(70, 0, 4, dot=True).note(110, 1, 8).note(130, 2, 2)
    result, warn = filled(sheet).read()
    first = result["measures"][0]
    assert lengths(first) == [1.5, 0.5, 2.0]
    assert pitches(first) == [[64], [65], [67]]
    assert not warn.items


def test_key_signature_and_accidentals():
    """조표는 줄 전체에, 임시표는 그 마디에만 걸린다."""
    sheet = Sheet()
    sheet.add(56, 100, "accidentalSharp", width=4)              # F#
    sheet.note(80, 1).add(103, 117.5, "accidentalNatural", width=4).note(108, 1)
    sheet.note(136, 1).note(164, 0)
    result, _ = sheet.note(220, 1, 1).read()
    assert pitches(result["measures"][0]) == [[66], [65], [65], [64]]
    assert pitches(result["measures"][1]) == [[66]]
    assert result["measures"][0]["key_fifths"] == 1


def test_tie_joins_same_pitch_only_and_crosses_the_barline():
    sheet = Sheet().note(70, 0, 2).note(130, 3, 2).tie(70, 130, 0).tie(130, 220, 3)
    result, _ = sheet.note(220, 3, 1).read()
    ties = [[n["tie"] for b in m["melody"] for n in b["notes"]] for m in result["measures"]]
    assert ties == [[False, False], [True]]


def test_triplet_mark_is_used_only_when_the_measure_needs_it():
    sheet = Sheet().note(70, 0, 2).note(110, 0).note(135, 0).note(160, 0)
    sheet.add(136, 90, "3", size=8., width=4)
    result, warn = filled(sheet).read()
    assert lengths(result["measures"][0]) == pytest.approx([2, 2 / 3, 2 / 3, 2 / 3])
    plain = Sheet().note(70).note(95).note(120).note(150).add(96, 90, "3", size=8., width=4)
    assert lengths(filled(plain).read()[0]["measures"][0]) == [1.0] * 4
    assert not warn.items


def test_two_overlapping_voices_are_both_kept():
    sheet = Sheet().note(70, 5, 2, up=True).note(130, 5, 2, up=True)
    for x in (70, 100, 130, 160):
        sheet.note(x, 0, 4, up=False)
    result, warn = filled(sheet).read()
    voices = [b["voice"] for b in result["measures"][0]["melody"]]
    assert voices == [0] * 4 + [1] * 2 and not warn.items


def test_unreadable_total_is_reported_and_still_fills_the_measure():
    sheet = Sheet().note(70, 0, 2).note(110, 0, 2).note(150, 0, 2)
    result, warn = filled(sheet).read()
    assert sum(lengths(result["measures"][0])) == 4.0
    assert [w["kind"] for w in warn.items] == ["melody_mismatch"]


def test_short_first_measure_is_a_pickup():
    result, _ = filled(Sheet().note(120).note(160)).read()
    assert result["measures"][0]["time_sig"] == [2, 4]


def test_neighbouring_stem_and_barline_are_not_borrowed():
    """바짝 붙은 두 음과 마디선 곁의 음 — 실측 m52·m53 에서 두 음이 한 화음이 됐다."""
    sheet = Sheet().note(70, 0, 2).note(130, 1, 4).note(136.5, 0, 4)
    result, _ = filled(sheet).read()
    assert pitches(result["measures"][0]) == [[64], [65], [64]]


# ── 가사 ─────────────────────────────────────────────────────────────────────
def test_syllables_keep_order_and_do_not_pile_up():
    row = [verses.Syllable(x, x + 9, c) for x, c in ((58, "가"), (66, "나"), (100, "다"))]
    assert verses.assign(row, [60., 80., 105.], 5.) == [0, 1, 2]


def test_lyrics_skip_rests_and_tied_notes_as_guitar_pro_does(tmp_path):
    """GP8 화면으로 확인한 규칙. 붙임줄 음에 빈 토막을 두면 뒤 가사가 밀린다."""
    sheet = Sheet().note(70, 0).note(100, 0).tie(70, 100, 0)
    sheet.add(130, 110, "restQuarter").note(160, 1)
    sheet.text(68, 140, "가").text(158, 140, "나").text(218, 140, "다")
    sheet.text(98, 140, "-").text(68, 150, "라")
    result, _ = filled(sheet).read()
    ir = {"tuning": [64, 59, 55, 50, 45, 40], "title": "t", **result, "tempo": 80}
    out = tmp_path / "lyric.gp5"
    build.write_gp5(build.build_song(ir), str(out))
    song = gp.parse(str(out), encoding="cp949")
    assert song.lyrics.trackChoice == vocal_track.TRACK_NUMBER
    assert [line.lyrics for line in song.lyrics.lines[:2]] == ["가 나 다", "라  "]


def test_latin_rows_need_a_hangul_row_at_the_same_height():
    lyric = verses.Row(4.0, True, [verses.Syllable(0, 1, "가")])
    la = verses.Row(4.2, False, [verses.Syllable(0, 1, "la")])
    assert verses.is_lyric(la, [lyric])
    assert not verses.is_lyric(la, [])
    assert not verses.is_lyric(
        verses.Row(4.2, False, [verses.Syllable(0, 1, "Gsus")]), [lyric])


# ── 멜로디 악보 전체 ─────────────────────────────────────────────────────────
def test_chords_ring_until_the_next_one():
    sheet = Sheet().note(70).note(100).note(130).note(160)
    sheet.text(68, 90, "C").text(128, 90, "Am").text(218, 90, "G")
    result, warn = filled(sheet).read()
    beats = [[(b["chord"], durations.quarters_of(b)) for b in m["beats"]]
             for m in result["measures"]]
    assert beats == [[("C", 2.0), ("Am", 2.0)], [("G", 4.0)]]
    assert all(b["notes"] for m in result["measures"] for b in m["beats"])
    assert not warn.items


def test_words_that_only_look_like_chords_are_ignored():
    result, _ = filled(Sheet().note(70, 0, 1).text(68, 90, "Flute")).read()
    assert result["measures"][0]["chord_row"] == []


def test_first_ending_reaches_the_repeat_sign():
    measures = [{"volta": 1}, {}, {"repeat_close": True}, {"volta": 2}]
    leadsheet._extend_voltas(measures)
    assert [m.get("volta") for m in measures] == [1, 1, 1, 2]
    alone = [{"volta": 1}, {}, {"repeat_close": True}, {}]
    leadsheet._extend_voltas(alone)
    assert [m.get("volta") for m in alone] == [1, None, None, None]


@pytest.mark.parametrize("text, expected", [("q=92", 92), ("q.=80", 120), ("Key=C", None)])
def test_tempo_is_read_in_quarter_notes(text, expected):
    sheet = Sheet().text(60, 60, text)
    assert leadsheet.read_tempo(sheet.geo, STAFF) == expected


def test_a_staff_with_one_extra_line_is_not_a_tab():
    """오선에 빔·괄호 선이 하나 붙어 여섯 줄이 되면 타브로 오인했다."""
    lower = [150., 155., 160., 165., 170.]
    geo = geometry.PageGeometry(
        hlines=[geometry.HLine(y, 40., 400.) for y in [*YS, *lower]]
        + [geometry.HLine(175.2, 60., 130.)])
    assert geometry.find_systems(geo) == []
    assert len(staves.find_staves(geo)) == 2


def test_three_sided_beam_polygon_is_read():
    p = pymupdf.Point
    drawing = {"fill": (0., 0., 0.), "items": [
        ("l", p(10, 20), p(30, 18)), ("l", p(30, 18), p(30, 20.4)),
        ("l", p(30, 20.4), p(10, 22.4))]}
    assert len(list(geometry._drawing_beams(drawing))) == 1


def test_guitar_pro_is_opened_without_the_terminal_locale(monkeypatch):
    """LANG=…UTF-8 을 물려받은 GP8 은 GP5 의 한글을 깨뜨린다."""
    import convert

    seen = {}
    monkeypatch.setenv("LANG", "en_US.UTF-8")
    monkeypatch.setenv("LC_ALL", "ko_KR.UTF-8")
    monkeypatch.setattr(convert.shutil, "which", lambda _: "/usr/bin/open")
    monkeypatch.setattr(subprocess, "run", lambda *_, **kw: seen.update(kw))
    convert.open_in_guitar_pro("x.gp5")
    assert not {"LANG", "LC_ALL"} & set(seen["env"]) and "PATH" in seen["env"]


# ── 실제 악보 ────────────────────────────────────────────────────────────────
def _real(name):
    return next((p for p in PDF_DIR.glob("*.pdf")
                 if unicodedata.normalize("NFC", p.stem) == name), None)


@pytest.mark.parametrize("name, measures, tempo, key, mismatched", [
    ("나는반딧불", 58, 80, "C", 0), ("넬-기억을걷는시간", 85, 92, "Bb", 1),
    ("더넛츠-사랑의바보", 76, 80, "C", 0), ("로이킴-봄봄봄", 78, 94, "E", 0),
    ("박효신-미워하자", 75, 92, "G", 0), ("버스커버스커-벚꽃엔딩", 90, 80, "A", 2),
    ("버스커버스커-여수밤바다", 59, 120, "E", 0), ("버즈-나에게로떠나는여행", 30, 80, "Bb", 0),
])
def test_real_scores_keep_every_melody_note(name, measures, tempo, key, mismatched, tmp_path):
    source = _real(name)
    if source is None:
        pytest.skip(f"입력 PDF 없음: {name}")
    ir = extract.extract_ir(str(source))
    assert (len(ir["measures"]), ir["tempo"], ir["key"]) == (measures, tempo, key)
    assert sum(w["kind"] == "melody_mismatch" for w in ir["warnings"]) == mismatched

    out = tmp_path / "song.gp5"
    build.write_gp5(build.build_song(ir), str(out))
    vocal = gp.parse(str(out), encoding="cp949").tracks[1]
    beats = [b for m in vocal.measures for v in m.voices for b in v.beats]
    # 추출기와 독립된 기준 — PDF 의 음표 머리를 직접 센다
    heads = {CODES[n] for n in ("noteheadWhole", "noteheadHalf", "noteheadBlack")}
    drawn = sum(g.char in heads for page in pymupdf.open(source)
                for g in geometry.load_page_geometry(page).glyphs)
    kept = sum(n.type != gp.models.NoteType.dead for b in beats for n in b.notes)
    dropped = {"나는반딧불": 2, "버스커버스커-벚꽃엔딩": 4}.get(name, 0)     # 꾸밈음·겹친 작은 음표
    assert kept == drawn - dropped
    for measure in vocal.measures:
        signature = measure.header.timeSignature
        for voice in filter(lambda v: v.beats, measure.voices):
            total = sum(b.duration.time for b in voice.beats) / gp.models.Duration.quarterTime
            assert total == pytest.approx(
                4 * signature.numerator / signature.denominator.value, abs=0.01)

"""코드 전환 시점과 슬라이드 표기 — 경고 없이 원본과 다르게 나가던 사례."""

from pathlib import Path

import pytest

from tab_pdf import extract, geometry

PDF = Path(__file__).resolve().parents[1] / "pdf" / "나는반딧불.pdf"
SYSTEM = geometry.System(
    (100., 105., 110., 115., 120.),
    (160., 168., 176., 184., 192., 200.),
)
needs_pdf = pytest.mark.skipif(not PDF.exists(), reason="실제 입력 PDF 없음")
SLASH = chr(0xE101)


def glyph(x, y, char, size=9.3, width=5.0):
    return geometry.Glyph(x, y, x + width, char, "test", size)


def measure(geo, tokens=(), bounds=(40., 200.), pending=None):
    warn = extract._Warnings()
    return extract._build_measure(
        geo, SYSTEM, bounds, 0, list(tokens), warn, (4, 4),
        extract.build_letter_index(geo), [], pending_row_chord=pending)


def techniques(result):
    return [[(t["string"], t["kind"]) for t in b["techniques"]] for b in result["beats"]]


# ── 코드 전환 ────────────────────────────────────────────────────────────────
def test_chord_closer_to_the_next_beat_does_not_sound_early():
    geo = geometry.PageGeometry(glyphs=[glyph(x, 180, SLASH) for x in (50, 100, 108, 150)])
    result = measure(geo, [(45., "G"), (104.6, "Am")])
    assert [b["chord"] for b in result["beats"]] == ["G", "G", "Am", "Am"]


def test_chord_just_right_of_its_beat_still_belongs_to_it():
    geo = geometry.PageGeometry(glyphs=[glyph(x, 180, SLASH) for x in (50, 100, 150)])
    result = measure(geo, [(45., "G"), (103., "Am")])
    assert [b["chord"] for b in result["beats"]] == ["G", "Am", "Am"]


@pytest.mark.parametrize("char", [SLASH, "3"])
def test_chord_next_to_the_barline_belongs_to_the_next_measure(char):
    geo = geometry.PageGeometry(glyphs=[glyph(x, 179.3, char) for x in (50, 100, 192.5)])
    result = measure(geo, [(45., "G"), (197.2, "Am")])
    assert "Am" not in [b["chord"] for b in result["beats"]]
    assert result["pending_row_chord"] == "Am"


@needs_pdf
def test_real_chords_change_on_the_beat():
    ir = extract.extract_ir(str(PDF))
    chords = {n: [b["chord"] for b in ir["measures"][n - 1]["beats"]] for n in (25, 27, 28, 29)}
    assert chords[25] == ["Cadd9"] * 3 + ["E7"] * 6
    assert chords[27] == ["F"] * 3 + ["G"] * 6
    assert set(chords[28]) == {"Cadd9"}
    assert chords[29] == ["Cadd9"] * 3 + ["E7"] * 6


# ── 슬라이드 사선 ────────────────────────────────────────────────────────────
def _pair(first, second, line, *, vlines=()):
    """4번줄(y 184)의 두 음 사이에 사선 하나. 음은 (줄, 프렛) 이다."""
    glyphs = [glyph(x, SYSTEM.tab_ys[string - 1] + 3.3, str(fret))
              for x, (string, fret) in ((60, first), (100, second))]
    return geometry.PageGeometry(glyphs=glyphs, slants=[geometry.Slant(*line)],
                                 vlines=list(vlines))


@pytest.mark.parametrize("first, second, line, expected", [
    ((3, 2), (4, 5), (90, 191, 99, 184), [[], [(4, "slide_in_below")]]),
    ((3, 2), (4, 5), (90, 177, 99, 184), [[], [(4, "slide_in_above")]]),
    ((4, 3), (4, 5), (67, 187, 99, 181), [[(4, "slide")], []]),
    ((4, 5), (4, 3), (67, 181, 99, 187), [[(4, "slide")], []]),
    # 개방현은 짚은 손가락이 없어 밀 수 없다 — 다음 음으로 들어가는 슬라이드다
    ((4, 0), (4, 3), (67, 191, 99, 184), [[], [(4, "slide_in_below")]]),
    ((4, 5), (3, 2), (67, 184, 77, 192), [[(4, "slide_out_down")], []]),
    ((4, 5), (3, 2), (67, 184, 77, 176), [[(4, "slide_out_up")], []]),
    # 음에 닿지 않는 사선은 삽화다
    ((4, 5), (4, 3), (75, 187, 88, 181), [[], []]),
])
def test_slide_line_direction_and_target(first, second, line, expected):
    assert techniques(measure(_pair(first, second, line))) == expected


@pytest.mark.parametrize("grace, expected", [
    (True, []), (False, [(4, "slide_in_below")])])
def test_only_a_grace_stem_turns_the_line_into_a_grace_slash(grace, expected):
    """보통 음의 기둥은 슬라이드 사선과 스칠 수 있다 (실측 m53)."""
    geo = _pair((3, 2), (4, 5), (90, 191, 99, 184), vlines=[geometry.VLine(95, 170, 195)])
    if grace:
        geo.glyphs.append(glyph(92, 179.3, "3", size=7, width=4))
    assert techniques(measure(geo))[-1] == expected


def test_s_letter_and_line_mark_one_slide():
    geo = _pair((4, 0), (4, 3), (67, 191, 99, 184))
    geo.glyphs.append(glyph(80, 180, "S", width=6))
    assert techniques(measure(geo)) == [[(4, "slide")], []]


@needs_pdf
def test_real_slide_lines_are_not_lost():
    ir = extract.extract_ir(str(PDF))
    found = [m["index"] + 1 for m in ir["measures"] for b in m["beats"]
             for t in b["techniques"] if t["kind"] == "slide_in_below"]
    assert found == [3, 5, 11, 15, 19, 23, 53, 57]


# ── S.D ──────────────────────────────────────────────────────────────────────
def _double_stop_slide(curves):
    glyphs = [glyph(x, SYSTEM.tab_ys[string - 1] + 3.3, fret)
              for x, fret in ((60, "3"), (70, "5"), (80, "3")) for string in (1, 2)]
    y = SYSTEM.tab_ys[0] - 11.2
    glyphs += [glyph(64.5, y, "S", width=5.7), glyph(70.3, y, ".", width=2.6),
               glyph(72.8, y, "D", width=7)]
    return geometry.PageGeometry(glyphs=glyphs, curves=curves)


def test_slide_mark_above_the_staff_moves_the_whole_double_stop():
    geo = _double_stop_slide([geometry.Curve(62.5, 154, 83, 154, True)])
    both = [(1, "slide"), (2, "slide")]
    assert [sorted(t) for t in techniques(measure(geo))] == [both, both, []]


def test_mark_above_the_staff_needs_a_slur():
    """멀리 뜬 글자는 'D.S.' 같은 문구일 수 있다 — 슬러가 없으면 받지 않는다."""
    assert techniques(measure(_double_stop_slide([]))) == [[], [], []]


@needs_pdf
def test_real_measure_8_keeps_its_slide():
    ir = extract.extract_ir(str(PDF))
    beats = ir["measures"][7]["beats"]
    kinds = [sorted((t["string"], t["kind"]) for t in b["techniques"]) for b in beats[2:5]]
    assert kinds == [[(1, "slide"), (2, "slide")]] * 2 + [[]]

"""표준 코드폼 — 표에 없던 코드가 무음이 되던 문제."""

import pytest

from tab_pdf import chords, extract, geometry, refine

TUNING = chords.STANDARD_TUNING
ROOTS = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")
SYSTEM = geometry.System((100., 105., 110., 115., 120.),
                         (160., 168., 176., 184., 192., 200.))


def frets(name, tuning=TUNING):
    """6번줄부터 적은 폼 문자열. 'x32010' 꼴."""
    by_string = dict(chords.voicing_for(name, tuning))
    return " ".join(str(by_string.get(string, "x")) for string in range(6, 0, -1))


@pytest.mark.parametrize("quality", sorted(chords._QUALITIES) + sorted(chords._QUALITY_ALIASES))
@pytest.mark.parametrize("root", ROOTS)
def test_every_known_quality_has_a_playable_true_voicing(root, quality):
    name = root + quality
    voicing = chords.voicing_for(name, TUNING)
    assert voicing is not None, f"{name} 폼이 없다"
    assert chords.voicing_matches(name, voicing, TUNING)
    assert len({string for string, _ in voicing}) == len(voicing)
    fretted = [fret for _, fret in voicing if fret]
    assert min(fretted, default=0) >= 0 and max(fretted, default=0) <= 15
    assert not fretted or max(fretted) - min(fretted) <= 4, f"{name} {voicing}"


@pytest.mark.parametrize("name, expected", [
    ("C", "x 3 2 0 1 0"), ("D", "x x 0 2 3 2"), ("Em", "0 2 2 0 0 0"),
    ("A7", "x 0 2 0 2 0"), ("Bm", "x 2 4 4 3 2"), ("F#m7", "2 4 2 2 2 2"),
    ("G/B", "x 2 0 0 0 3"), ("D/F#", "2 x 0 2 3 2"), ("C/E", "0 3 2 0 1 0"),
    ("DM7", "x x 0 2 2 2"), ("Bm7(b5)", "x 2 3 2 3 x"), ("C♯m7", "x 4 6 4 5 4"),
    # 손으로 검증한 표가 표준 폼보다 먼저다
    ("F", "x x 3 2 1 1"),
])
def test_common_chords_use_the_usual_shape(name, expected):
    assert frets(name) == expected


@pytest.mark.parametrize("name", [
    "B/D#", "G7/F", "DM7/E", "DM7/B", "Cm/Eb", "F/A", "D/E", "G/F#", "E/G#", "G/D"])
def test_slash_chords_put_the_named_bass_lowest(name):
    voicing = chords.voicing_for(name, TUNING)
    assert voicing and chords.voicing_matches(name, voicing, TUNING)


def test_shapes_that_would_sound_wrong_in_another_tuning_are_refused():
    drop_d = (64, 59, 55, 50, 45, 38)
    assert chords.voicing_for("G#", drop_d) != chords.voicing_for("G#", TUNING)
    assert frets("D", drop_d) == "x x 0 2 3 2"
    assert chords.voicing_for("Cfoo", TUNING) is None


def test_slash_beats_of_a_common_chord_are_not_silent():
    geo = geometry.PageGeometry(glyphs=[
        geometry.Glyph(x, 180, x + 5, chr(0xE101), "t", 9.3) for x in (50, 90, 130, 170)])
    warn = extract._Warnings()
    result = extract._build_measure(
        geo, SYSTEM, (40., 210.), 0, [(48., "Em7")], warn, (4, 4),
        extract.build_letter_index(geo), [])
    assert all(len(b["notes"]) == 6 for b in result["beats"])
    assert not warn.items


def test_ai_is_told_which_chords_of_this_score_already_have_a_shape():
    ir = {"tuning": list(TUNING), "measures": [
        {"chord_row": [{"x": 0., "name": "Em7"}, {"x": 9., "name": "Cfoo"}],
         "chord_in_effect": None}]}
    known = refine._known_voicing_names(ir)
    assert "Em7" in known and "Cfoo" not in known

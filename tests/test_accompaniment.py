"""멜로디 악보의 기타 반주 — 핑거스타일과 스트로크의 구분."""

import guitarpro as gp
import pytest

from tab_pdf import accompaniment as acc
from tab_pdf import build, chords, durations

TUNING = chords.STANDARD_TUNING


def segment(start, stop, name="Am"):
    voicing = chords.voicing_for(name, TUNING) if name else ()
    return acc.Segment(start, stop, name, voicing)


def shape(beats):
    return [(durations.quarters_of(b), sorted(n["string"] for n in b["notes"])) for b in beats]


def melody(*pitches):
    """마디마다 온음표 하나."""
    return [{"melody": [{"notes": [{"pitch": p}] if p else [], "voice": 0, "duration": 1,
                         "dotted": False, "tuplet": None}]} for p in pitches]


# ── 주법 ─────────────────────────────────────────────────────────────────────
def test_fingerstyle_matches_the_arrangers_own_arpeggio():
    """나는반딧불 2마디(Am)의 줄 순서 5-3-2-3-1-3-2-3."""
    beats = acc.play([segment(0, 4)], acc.FINGER, (4, 4), 80)
    assert shape(beats) == [(0.5, [s]) for s in (5, 3, 2, 3, 1, 3, 2, 3)]
    assert all(t["kind"] == "let_ring" for b in beats for t in b["techniques"])


def test_two_beat_chords_each_start_on_their_bass():
    """나는반딧불 1마디 — 두 박짜리 코드는 베이스-3-(1+2)-3."""
    beats = acc.play([segment(0, 2, "Cadd9"), segment(2, 4, "E7")], acc.FINGER, (4, 4), 80)
    assert [s for _, s in shape(beats)] == [[5], [3], [1, 2], [3], [6], [3], [1, 2], [3]]


def test_strum_matches_the_written_sixteen_beat_pattern():
    """나는반딧불 25마디 — 음가·방향·악센트."""
    beats = acc.play([segment(0, 4)], acc.STRUM, (4, 4), 80)
    assert [q for q, _ in shape(beats)] == [1, .75, .25, .25, .25, .5, .5, .25, .25]
    assert "".join(b["stroke"][0] for b in beats) == "ddududddu"
    assert [i for i, b in enumerate(beats) if b["techniques"]] == [1, 6]


def test_compound_meter_moves_in_dotted_beats():
    finger = acc.play([segment(0, 6)], acc.FINGER, (12, 8), 120)
    assert len(finger) == 12 and [s for _, s in shape(finger)][:6] == [[5], [3], [2], [1], [2], [3]]
    strum = acc.play([segment(0, 6)], acc.STRUM, (12, 8), 120)
    assert [q for q, _ in shape(strum)] == [1, .5] * 4
    assert "".join(b["stroke"][0] for b in strum) == "du" * 4


@pytest.mark.parametrize("style", [acc.FINGER, acc.STRUM, acc.HOLD])
@pytest.mark.parametrize("signature, cuts", [
    ((4, 4), (0, 4)), ((4, 4), (0, 1.75, 3.25, 4)), ((3, 4), (0, 3)), ((2, 4), (0, 2)),
    ((6, 8), (0, 3)), ((12, 8), (0, 2.5, 6)), ((7, 8), (0, 3.5)), ((5, 4), (0, 5)),
])
def test_every_style_fills_the_measure_exactly(style, signature, cuts):
    segments = [segment(a, b) for a, b in zip(cuts, cuts[1:])]
    beats = acc.play(segments, style, signature, 80)
    assert sum(q for q, _ in shape(beats)) == pytest.approx(cuts[-1])
    assert all(b["notes"] for b in beats)


@pytest.mark.parametrize("style", [acc.FINGER, acc.STRUM])
def test_no_chord_is_a_rest(style):
    beats = acc.play([segment(0, 4, None)], style, (4, 4), 80)
    assert all(b["rest"] and not b["notes"] for b in beats)


@pytest.mark.parametrize("signature, beams", [
    ([12, 8], [3, 3, 3, 3]), ([6, 8], [3, 3, 0, 0]), ([4, 4], [2, 2, 2, 2])])
def test_compound_meter_beams_in_threes(signature, beams, tmp_path):
    ir = {"tuning": list(TUNING), "measures": [
        {"index": 0, "time_sig": signature, "beats": []}]}
    out = tmp_path / "beams.gp5"
    build.write_gp5(build.build_song(ir), str(out))
    parsed = gp.parse(str(out), encoding="cp949").measureHeaders[0].timeSignature
    assert list(parsed.beams) == beams


# ── 구간 ─────────────────────────────────────────────────────────────────────
def test_the_higher_section_is_strummed():
    measures = melody(*[64] * 8, *[74] * 8, *[64] * 8)
    assert acc.choose_styles(measures, set(), 80) == (
        [acc.FINGER] * 8 + [acc.STRUM] * 8 + [acc.FINGER] * 8)


def test_one_high_note_does_not_flip_the_style():
    measures = melody(*[64] * 5, 76, *[64] * 6, *[74] * 8)
    assert acc.choose_styles(measures, set(), 80)[:12] == [acc.FINGER] * 12


def test_section_break_wins_over_a_nearby_measure():
    measures = melody(*[64] * 7, 69, 69, *[74] * 7)
    assert acc.choose_styles(measures, {8}, 80).index(acc.STRUM) == 8


@pytest.mark.parametrize("tempo, style", [(80, acc.FINGER), (130, acc.STRUM)])
def test_flat_melody_falls_back_to_tempo(tempo, style):
    assert set(acc.choose_styles(melody(*[70, 71] * 8), set(), tempo)) == {style}
    assert set(acc.choose_styles(melody(0, 0, 0), set(), tempo)) == {style}


# ── 타브 악보의 생략된 방향 ──────────────────────────────────────────────────
def _slashes(strokes):
    return {"index": 0, "beats": [
        {"from_chord": True, "notes": [{}], "stroke": s, "duration": 16, "dotted": False}
        for s in strokes]}


def test_omitted_strokes_follow_the_written_ones():
    measures = [_slashes(["down", "up", "down", None]), {**_slashes([None] * 4), "index": 1}]
    assert acc.continue_strokes(measures) == 5
    assert [b["stroke"] for b in measures[1]["beats"]] == ["down", "up", "down", "up"]


def test_an_unusual_written_stroke_stops_the_guess():
    measures = [_slashes(["down", "down", None, None])]
    assert acc.continue_strokes(measures) == 0


# ── GP5 ──────────────────────────────────────────────────────────────────────
def test_styles_survive_as_section_markers(tmp_path):
    def measure(index, style):
        beats = acc.play([segment(0, 4)], style, (4, 4), 80)
        return {"index": index, "time_sig": [4, 4], "style": style, "beats": beats}

    ir = {"tuning": list(TUNING), "measures": [
        measure(0, acc.FINGER), measure(1, acc.FINGER), measure(2, acc.STRUM)]}
    out = tmp_path / "style.gp5"
    build.write_gp5(build.build_song(ir), str(out))
    song = gp.parse(str(out), encoding="cp949")
    assert [h.marker and h.marker.title for h in song.measureHeaders] == [
        "Fingerstyle", None, "Stroke"]
    first = song.tracks[0].measures[0].voices[0].beats[0].notes[0]
    assert first.effect.letRing

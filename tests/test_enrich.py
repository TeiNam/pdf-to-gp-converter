"""웹에서 찾은 빠르기의 배속을 악보와 음원 길이로 가린다."""

import pytest

from tab_pdf import ai, enrich, pipeline


@pytest.mark.parametrize("found, beats, seconds, expected", [
    ([148], 260, 214, 74),          # 나는 반딧불 — 사이트는 두 배로 적었다
    ([133, 89], 236, 206, 66),      # 먼지가 되어 — 음원마다 다르다
    ([95], 212, 196, 95),           # 절반(48)이면 음원보다 오래 걸린다
    ([88], 612, 238, 176),          # 악보가 두 배로 잘게 적혔다
    ([106], 304, 176, 106),
    ([148], 260, None, 74),         # 길이를 모르면 흔한 빠르기에 가까운 쪽
    ([], 260, 214, None),
])
def test_tempo_multiple_fits_the_recording(found, beats, seconds, expected):
    assert enrich.choose_tempo(found, beats, seconds) == expected


def _measures(*marks):
    return [{"time_sig": [4, 4], **mark} for mark in marks]


def test_played_length_unfolds_repeats_and_jumps():
    repeat = _measures({"repeat_open": True}, {"volta": 1, "repeat_close": True}, {"volta": 2})
    assert enrich.played_beats(repeat) == 4 * 4             # 1 2 1 3
    jump = _measures({}, {"direction": "Segno"}, {"from_direction": "Da Coda"},
                     {"from_direction": "Da Segno al Coda"}, {"direction": "Coda"})
    assert enrich.played_beats(jump) == 4 * 7               # 1 2 3 4 2 3 5
    fine = _measures({}, {"direction": "Fine"}, {"from_direction": "Da Capo al Fine"})
    assert enrich.played_beats(fine) == 4 * 5               # 1 2 3 1 2


def _enrich(monkeypatch, answer, *, artist="", guessed=True, credits=None):
    def make(tempo):
        return {"title": "t", "artist": artist, "credits": dict(credits or {}), "tempo": tempo or 80,
                "measures": _measures(*[{}] * 65),
                "warnings": [] if tempo or not guessed else [
                    {"measure": 0, "kind": "tempo_guessed", "detail": ""}]}
    calls = []

    def ask(*args):
        calls.append(args)
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(ai, "ask_web_json", ask)
    ir = pipeline._enriched(make(None), make, "파일", None, lambda _: None)
    return ir, calls


def test_only_missing_facts_are_filled(monkeypatch):
    ir, _ = _enrich(monkeypatch, {
        "bpm": [148, "빠름", 9999], "seconds": 214, "artist": "다른 가수", "words": "정중식",
        "music": None, "sources": ["https://a"]}, artist="중식이", credits={"music": "악보의 작곡가"})
    assert (ir["tempo"], ir["artist"]) == (74, "중식이")
    assert ir["credits"] == {"music": "악보의 작곡가", "words": "정중식"}
    assert [w["kind"] for w in ir["warnings"]] == ["web_filled"]
    assert "https://a" in ir["warnings"][0]["detail"]


def test_complete_scores_are_never_searched(monkeypatch):
    _, calls = _enrich(monkeypatch, {}, artist="a", guessed=False,
                       credits={"words": "w", "music": "m"})
    assert not calls


@pytest.mark.parametrize("answer", [ai.AiUnavailable("막힘"), {"bpm": None}])
def test_failed_search_keeps_the_guess_and_says_so(answer, monkeypatch):
    ir, _ = _enrich(monkeypatch, answer)
    assert ir["tempo"] == 80
    assert {"tempo_guessed"} < {w["kind"] for w in ir["warnings"]}

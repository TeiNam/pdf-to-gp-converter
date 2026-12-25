"""실제 PDF(`pdf/나는반딧불.pdf`) 기반 테스트.

`pdf/` 는 gitignore 되므로 입력이 없는 clone 에서는 skip 된다.
입력 없이도 도는 테스트는 `test_synthetic.py` 에 있다.
"""

import pathlib
import guitarpro as gp
import pytest


STANDARD_TUNING = [64, 59, 55, 50, 45, 40]


# ── 실제 PDF 기반 ────────────────────────────────────────────────────────────
import pymupdf

PDF = pathlib.Path(__file__).resolve().parents[1] / "pdf" / "나는반딧불.pdf"
needs_pdf = pytest.mark.skipif(not PDF.exists(), reason=f"입력 PDF 없음: {PDF}")


@needs_pdf
def test_real_pdf_system_and_measure_counts():
    from tab_pdf import geometry

    doc = pymupdf.open(PDF)
    per_page, measures = [], 0
    for page in doc:
        geo = geometry.load_page_geometry(page)
        systems = geometry.find_systems(geo)
        per_page.append(len(systems))
        for system in systems:
            measures += len(geometry.measure_bounds(geo, system))
    assert per_page == [4, 5, 5]
    assert measures == 58


@needs_pdf
def test_real_pdf_system1_coordinates():
    from tab_pdf import geometry

    doc = pymupdf.open(PDF)
    geo = geometry.load_page_geometry(doc[0])
    system = geometry.find_systems(geo)[0]
    assert [round(y, 1) for y in system.melody_ys] == [145.4, 150.5, 155.6, 160.8, 165.8]
    assert [round(y, 1) for y in system.tab_ys] == [206.9, 214.6, 222.2, 229.9, 237.6, 245.3]
    assert [round(x) for x in geometry.find_barlines(geo, system)] == [198, 324, 450, 576]


def _count_stroke_glyphs() -> int:
    """PDF 원본에서 스트로크 기호 글리프를 직접 센다 — 추출기와 독립된 기준값."""
    from tab_pdf import extract, geometry

    total = 0
    doc = pymupdf.open(PDF)
    for page in doc:
        geo = geometry.load_page_geometry(page)
        total += sum(1 for g in geo.glyphs
                     if g.char in (extract.SMUFL_STROKE_DOWN, extract.SMUFL_STROKE_UP))
    return total


EXPECTED_MEASURE1 = [
    [(5, 3)], [(3, 0)], [(1, 0), (2, 3)], [(3, 0)],
    [(6, 0)], [(3, 1)], [(1, 0), (2, 3)], [(3, 1)],
]


@needs_pdf
def test_ir_measure1_exact_beats_and_durations():
    """마디1 = 8 beat / 10 노트, 전부 8분음표. beat 3·7 은 2음 화음."""
    from tab_pdf import extract

    ir = extract.extract_ir(str(PDF), tempo=80)
    beats = ir["measures"][0]["beats"]
    got = [sorted((n["string"], n["fret"]) for n in b["notes"]) for b in beats]
    assert got == [sorted(group) for group in EXPECTED_MEASURE1]
    assert [b["duration"] for b in beats] == [8] * 8
    assert not any(b["dotted"] for b in beats)


@needs_pdf
def test_ir_totals_match_measured_values():
    from tab_pdf import extract

    ir = extract.extract_ir(str(PDF), tempo=80)
    assert len(ir["measures"]) == 58
    assert ir["tuning"] == STANDARD_TUNING
    kinds = {}
    for measure in ir["measures"]:
        kinds[measure["kind"]] = kinds.get(measure["kind"], 0) + 1
    # 실측값. 프렛 마디 32 + 슬래시 마디 25 + mixed 1 (m48: 슬래시 코드와
    # X 뮤트 노트헤드가 섞여 있다). 한때 mixed 로 보였던 m32 는 "with 16beat
    # arp play" 주석의 '1','6' 이 프렛으로 오인된 것이었고 순수 슬래시 마디다.
    assert kinds == {"fret": 32, "slash": 25, "mixed": 1}
    # 497 + X 뮤트 beat 8개 (m23 2개, m48 6개) − 꾸밈음 4개 (m5·m6 의 8pt
    # 소형 숫자 — 정식 beat 이 아니라 다음 음의 grace 로 붙는다)
    assert sum(len(m["beats"]) for m in ir["measures"]) == 501
    notes = sum(len(b["notes"]) for m in ir["measures"] for b in m["beats"])
    # 코드 보이싱에서 만들어진 음이 아닌, 프렛 숫자·X 헤드에서 직접 읽은 음.
    # (beat 에 코드명이 붙어도 from_chord 가 아니면 음은 글리프에서 왔다)
    fret_notes = sum(len(b["notes"]) for m in ir["measures"]
                     for b in m["beats"] if not b.get("from_chord"))
    assert (notes, fret_notes) == (1563, 298)


@needs_pdf
def test_ir_every_measure_sums_to_its_time_signature():
    """58마디 전부 합제약 스냅 성공. 결함성 경고가 하나도 없어야 한다.

    `unsupported_glyph` 는 정보성이다 — 음정·리듬은 정확히 옮겼지만 아티큘레이션이나
    해머온 같은 표기를 반영하지 못했다는 뜻이고, 조용히 버리지 않았다는 증거다.
    """
    from tab_pdf import extract

    ir = extract.extract_ir(str(PDF), tempo=80)
    DEFECTS = {"duration_mismatch", "empty_measure", "empty_beat",
               "unknown_chord", "unsnapped_digit", "time_signature"}
    defects = [w for w in ir["warnings"] if w["kind"] in DEFECTS]
    assert defects == [], f"결함성 경고가 남았다: {defects[:5]}"
    # 한때 아티큘레이션 44개가 미반영 경고로 남았지만 지금은 결정론적으로
    # 매핑된다 — 매핑된 종류가 미반영으로 되돌아오면 표류다
    assert not [w for w in ir["warnings"] if w["kind"] == "unsupported_glyph"
                and "아티큘레이션" in w["detail"]]


@needs_pdf
def test_ir_chord_names_are_exactly_the_five():
    from tab_pdf import extract

    ir = extract.extract_ir(str(PDF), tempo=80)
    seen = set()
    for measure in ir["measures"]:
        for beat in measure["beats"]:
            if beat["chord"]:
                seen.add(beat["chord"])
    assert seen == {"Cadd9", "E7", "Am", "F", "G"}
    assert [w for w in ir["warnings"] if w["kind"] == "unknown_chord"] == []


@needs_pdf
def test_ir_title_is_not_pdf_metadata_mojibake():
    """PDF 메타 제목은 mojibake 된 .musx 파일명이다. 파일명 stem 을 써야 한다."""
    from tab_pdf import extract

    ir = extract.extract_ir(str(PDF))
    assert ir["title"] == "나는반딧불"
    assert ".musx" not in ir["title"]
    override = extract.extract_ir(str(PDF), title="반딧불", artist="황가람")
    assert override["title"] == "반딧불"
    assert override["artist"] == "황가람"


@needs_pdf
def test_gp5_roundtrip_preserves_everything(tmp_path):
    from tab_pdf import build, extract

    ir = extract.extract_ir(str(PDF), tempo=80, artist="황가람")
    out = tmp_path / "나는반딧불.gp5"
    build.write_gp5(build.build_song(ir), str(out))

    reparsed = gp.parse(str(out), encoding="cp949")
    track = reparsed.tracks[0]
    assert reparsed.title == "나는반딧불"
    assert reparsed.artist == "황가람"
    assert reparsed.tempo == 80
    assert [s.value for s in track.strings] == STANDARD_TUNING
    assert len(track.measures) == 58

    ir_notes = sum(len(b["notes"]) for m in ir["measures"] for b in m["beats"])
    gp_notes = sum(len(b.notes)
                   for m in track.measures for v in m.voices for b in v.beats)
    assert gp_notes == ir_notes == 1563    # 1560 + X 뮤트 8 − 꾸밈음화 4 − 코드 전환 시점 1

    first = [b for v in track.measures[0].voices for b in v.beats]
    assert [b.duration.value for b in first] == [8] * 8
    assert [sorted((n.string, n.value) for n in b.notes) for b in first] == \
           [sorted(group) for group in EXPECTED_MEASURE1]


@needs_pdf
def test_gp5_records_strum_direction(tmp_path):
    """추출한 다운/업 스트로크가 .gp5 에 남아야 한다."""
    from tab_pdf import build, extract

    ir = extract.extract_ir(str(PDF))
    ir_strokes = [b for m in ir["measures"] for b in m["beats"] if b["stroke"]]
    # PDF 안의 실제 스트로크 글리프 수와 같아야 한다 (독립 oracle).
    # 시스템 범위를 제한하지 않았을 때는 다른 시스템 기호까지 집어 27개로 부풀었다.
    # 방향은 25마디에만 적혀 있고, 뒤의 슬래시 마디는 같은 오르내림을 이어 간다
    written = [b for b in ir["measures"][24]["beats"] if b["stroke"]]
    assert len(written) == _count_stroke_glyphs(), f"적힌 스트로크 {len(written)}개"
    slashes = [b for m in ir["measures"] for b in m["beats"] if b["from_chord"]]
    assert len(ir_strokes) == len(slashes) == 241

    out = tmp_path / "stroke.gp5"
    build.write_gp5(build.build_song(ir), str(out))
    reparsed = gp.parse(str(out), encoding="cp949")
    recorded = [b for m in reparsed.tracks[0].measures for v in m.voices
                for b in v.beats if b.effect.stroke.value]
    assert len(recorded) == len(ir_strokes), ".gp5 에 스트로크가 보존되지 않았다"


@needs_pdf
def test_cli_end_to_end(tmp_path):
    """실제 악보를 CLI 로 변환해 .gp5 가 나오고 결함성 경고가 없어야 한다."""
    import convert

    out = tmp_path / "out.gp5"
    code = convert.main([str(PDF), "-o", str(out), "--tempo", "80",
                         "--artist", "황가람", "--ir", str(tmp_path / "ir.json")])
    assert code == 0, "결함성 경고가 있다"
    song = gp.parse(str(out), encoding="cp949")
    assert song.title == "나는반딧불"
    assert song.artist == "황가람"
    assert len(song.tracks[0].measures) == 58


@needs_pdf
def test_gp5_has_chord_diagrams_at_chord_changes(tmp_path):
    """코드가 바뀌는 지점마다 다이어그램이 붙어야 한다.

    첫 페이지 상단 코드 목록은 GP7/8 의 DiagramCollection 기능이라 .gp5 로는
    표현할 수 없다. GP5 는 beat 에 붙이는 방식만 있다.
    """
    from tab_pdf import build, chords, extract

    ir = extract.extract_ir(str(PDF))
    out = tmp_path / "chords.gp5"
    build.write_gp5(build.build_song(ir), str(out))

    song = gp.parse(str(out), encoding="cp949")
    diagrams = [b.effect.chord
                for m in song.tracks[0].measures for v in m.voices
                for b in v.beats if b.effect.chord]
    assert diagrams, ".gp5 에 코드 다이어그램이 없다"
    assert {d.name for d in diagrams} == set(chords.VOICINGS)

    # 매 beat 가 아니라 변화 지점에만 — 코드 붙은 beat 수보다 훨씬 적어야 한다
    chord_beats = sum(1 for m in ir["measures"] for b in m["beats"] if b["chord"])
    assert len(diagrams) < chord_beats / 2, \
        f"다이어그램 {len(diagrams)}개 / 코드 beat {chord_beats}개 — 너무 많다"

    # 보이싱이 정확히 옮겨졌는지 (0=1번줄 … 5=6번줄, 미사용 -1)
    sample = next(d for d in diagrams if d.name == "Cadd9")
    expected = dict(chords.VOICINGS["Cadd9"])
    assert list(sample.strings) == [expected.get(i + 1, -1) for i in range(6)]


@needs_pdf
def test_techniques_land_on_the_right_string(tmp_path):
    """H/P/S 표기가 직전 노트의 줄에 붙어야 한다.

    표기 자체의 y 는 대상 줄과 무관하다 — 실측에서 표기 y 는 5·3·4·1번줄로
    흩어지는데 대상은 전부 2번줄이었다. 직전 프렛 노트의 줄을 써야 한다.
    """
    from tab_pdf import build, extract

    ir = extract.extract_ir(str(PDF))
    # 박 전체 아티큘레이션(string None)은 별개 경로다 — H/P/S 만 본다
    techniques = [(m["index"], t)
                  for m in ir["measures"] for b in m["beats"]
                  for t in b.get("techniques", ())
                  # 사선(slide_in_*)은 글자 표기가 아니다 — 따로 검증한다
                  if t["string"] is not None and not t["kind"].startswith("slide_in")]
    techniques += [(m["index"], {"string": n["string"], "kind": n["grace_transition"]})
                   for m in ir["measures"] for b in m["beats"] for n in b["notes"]
                   if n.get("grace_transition")]
    assert len(techniques) == 10, f"연주법 {len(techniques)}개"
    # m8 의 S.D 는 1·2번줄 화음 전체가 두 번(3→5→3) 미끄러진다
    assert [m for m, t in techniques if t["string"] != 2] == [7, 7]
    kinds = sorted(t["kind"] for _, t in techniques)
    assert kinds == ["hammer"] * 4 + ["slide"] * 6

    out = tmp_path / "tech.gp5"
    build.write_gp5(build.build_song(ir), str(out))
    song = gp.parse(str(out), encoding="cp949")
    notes = [n for m in song.tracks[0].measures for v in m.voices
             for b in v.beats for n in b.notes]
    assert sum(1 for n in notes if n.effect.hammer) == 3
    assert sum(1 for n in notes if n.effect.slides) == 13    # 글자 5 + 사선 8
    transitions = [n for n in notes if n.effect.grace and n.effect.grace.transition
                   != gp.models.GraceEffectTransition.none]
    assert len(transitions) == 2
    assert all(n.string == 2 for n in notes if n.effect.hammer or n in transitions)


@needs_pdf
def test_lyrics_are_extracted_and_complete(tmp_path):
    """가사가 한 글자도 유실되지 않고 선율의 음에 하나씩 붙어야 한다."""
    from tab_pdf import build, extract

    ir = extract.extract_ir(str(PDF))
    assigned = [b["lyric"] for m in ir["measures"] for b in m["melody"] if b["lyric"]]
    # 317자 중 8자는 앞 음절을 끄는 'ㅡ' 다 — 붙임줄이 대신한다
    assert sum(len(text) for text in assigned) == 309
    assert all(len(text) == 1 for text in assigned), "선율의 음마다 한 음절이어야 한다"
    assert not any(b["lyric"] for m in ir["measures"] for b in m["beats"])

    first_line = "".join(
        b["lyric"] or "" for m in ir["measures"] if 8 <= m["index"] < 12
        for b in m["melody"])
    assert first_line == "나는내가빛나는별인줄알았어요한번도의심한적없었죠"

    out = tmp_path / "lyrics.gp5"
    build.write_gp5(build.build_song(ir, lyric_mode="row"), str(out))
    song = gp.parse(str(out), encoding="cp949")
    line = song.lyrics.lines[0]
    assert line.startingMeasure == 9
    tokens = line.lyrics.split(" ")
    assert sum(len(t) for t in tokens) == 309, "왕복에서 가사가 유실됐다"


@needs_pdf
def test_lyrics_are_bound_to_a_real_track(tmp_path):
    """trackChoice 는 가사를 묶을 트랙을 가리키는 int 이고 트랙은 1부터 센다.

    0 을 넣으면 어느 트랙에도 묶이지 않아 GP 가 가사를 아예 그리지 않는다 —
    실제로 그렇게 나갔고, 악보에 가사가 안 붙는다는 보고로 드러났다.
    """
    from tab_pdf import build, extract

    ir = extract.extract_ir(str(PDF))
    out = tmp_path / "bound.gp5"
    build.write_gp5(build.build_song(ir, lyric_mode="row"), str(out))

    song = gp.parse(str(out), encoding="cp949")
    assert song.lyrics.trackChoice >= 1, "가사가 어느 트랙에도 묶이지 않았다"
    assert song.lyrics.trackChoice <= len(song.tracks)


@needs_pdf
def test_beat_mode_places_every_syllable_on_its_own_beat(tmp_path):
    """`beat` 모드는 x 좌표 배정을 그대로 박는다 — GP 의 분배 규칙을 안 탄다.

    `row` 모드는 텍스트 덩어리를 넘기고 GP 가 음표에 분배하는데, 그 규칙이
    문서화돼 있지 않아 음절이 밀릴 수 있다. 이 모드는 그 불확실성이 없다.
    """
    from tab_pdf import build, extract

    ir = extract.extract_ir(str(PDF))
    out = tmp_path / "beat.gp5"
    build.write_gp5(build.build_song(ir, lyric_mode="beat"), str(out))

    song = gp.parse(str(out), encoding="cp949")
    beats = [b for m in song.tracks[1].measures for v in m.voices for b in v.beats]
    texts = [b.text for b in beats if b.text]
    assert sum(len(t) for t in texts) == 309, "왕복에서 가사가 유실됐다"
    # 배정된 beat 수와 텍스트 수가 같아야 한다 — 하나라도 뭉치면 위치가 틀어진다
    assigned = [b for m in ir["measures"] for b in m["melody"] if b["lyric"]]
    assert len(texts) == len(assigned)
    # 두 모드가 섞이면 GP 가 가사를 두 번 그린다
    assert not any(line.lyrics for line in song.lyrics.lines)


def test_lyric_extraction_excludes_music_glyphs():
    """SMuFL 음악 기호는 유니코드 사설 영역이라 한글 하한을 그냥 넘는다.

    제외하지 않으면 가사 317자가 436자로 부풀었다.
    """
    from tab_pdf import extract

    assert extract._in_range("", extract.PRIVATE_USE_RANGE)   # noteheadBlack
    assert not extract._in_range("나", extract.PRIVATE_USE_RANGE)
    assert ord("") >= extract.LYRIC_MIN_CODEPOINT, "하한만으로는 못 걸러낸다"


@needs_pdf
def test_extractor_never_leaves_a_technique_without_a_note_to_hold_it():
    """줄이 지정된 연주법은 그 beat 에 그 줄의 음이 있어야 한다.

    이 불변식이 깨지면 build 가 연주법을 조용히 버린다. AI 보정 쪽에는
    `corrections` 가 같은 검사를 하지만 1차 추출에는 관문이 없으므로,
    코드가 아니라 테스트로 못박아 둔다.
    """
    from tab_pdf import extract

    ir = extract.extract_ir(str(PDF))
    orphans = [
        (measure["index"], position, technique)
        for measure in ir["measures"]
        for position, beat in enumerate(measure["beats"])
        for technique in beat["techniques"]
        if technique["string"] is not None
        and technique["string"] not in {n["string"] for n in beat["notes"]}
    ]
    assert not orphans, f"붙을 음이 없는 연주법 {len(orphans)}개: {orphans[:3]}"


@needs_pdf
def test_chord_derived_beats_carry_no_extractor_techniques():
    """`from_chord` beat 에 연주법이 붙으면 코드명 보정이 그것을 고아로 만들 수 있다.

    추출기 구조상 연주법은 프렛 글리프 x 에 걸리고 `from_chord` beat 은 슬래시
    글리프에서 오므로 겹치지 않는다. 이 추론이 계속 참인지 실제 악보로 확인한다.
    """
    from tab_pdf import extract

    ir = extract.extract_ir(str(PDF))
    # 박 전체 표기(string None)는 음이 바뀌어도 고아가 되지 않는다 —
    # 줄을 특정한 연주법만 위험하다
    offenders = [(m["index"], i) for m in ir["measures"]
                 for i, b in enumerate(m["beats"])
                 if b["from_chord"]
                 and any(t["string"] is not None for t in b["techniques"])]
    assert not offenders, f"from_chord beat 에 줄 연주법이 있다: {offenders[:5]}"


@needs_pdf
def test_chord_row_carries_assembled_names_not_loose_letters():
    """AI 가 코드 대역 낱글자를 다시 조립하면 'Cadd9' 를 'C' 로 끊는 오독이 났다.

    추출기가 읽은 이름을 IR 에 실어 넘겨서 그 오류 부류를 없앤다.
    """
    from tab_pdf import chords, extract

    ir = extract.extract_ir(str(PDF))
    names = {token["name"] for m in ir["measures"] for token in m["chord_row"]}
    assert names == set(chords.VOICINGS), f"코드 행에서 읽은 이름: {sorted(names)}"
    assert "C" not in names, "'Cadd9' 가 'C' 로 끊겼다"

    # 코드 표기가 없는 마디에도 앞에서 이어지는 코드가 있어야 한다
    covered = sum(1 for m in ir["measures"] if m["chord_in_effect"])
    assert covered > len(ir["measures"]) // 2, f"{covered}/{len(ir['measures'])} 마디만 커버"


@needs_pdf
def test_header_credits_key_and_rhythm_are_read():
    """머리글은 버리면 그대로 사라진다 — 조판이 라벨과 값을 붙여 쓴다.

    실측: '작사정중식'·'노래중식이'·'Key:C'·'Slow16Beat' 처럼 공백이 없다.
    """
    from tab_pdf import extract

    ir = extract.extract_ir(str(PDF))
    assert ir["artist"] == "중식이", "노래 항목에서 가수를 못 읽었다"
    assert ir["key"] == "C"
    assert "16" in ir["rhythm"] and "low" in ir["rhythm"]
    assert ir["credits"] == {"words": "정중식", "music": "정중식",
                            "arranger": "이재범"}


@needs_pdf
def test_explicit_artist_wins_over_the_header():
    """커버 가수를 넣고 싶을 때 머리글이 덮어쓰면 안 된다."""
    from tab_pdf import extract

    ir = extract.extract_ir(str(PDF), artist="황가람")
    assert ir["artist"] == "황가람"


@needs_pdf
def test_guessed_tempo_is_flagged_but_a_given_one_is_not():
    """이 악보에는 BPM 표기가 없다 (♩=N·메트로놈 글리프 0개).

    추측한 값을 조용히 내보내면 사용자가 악보에서 읽은 값이라고 믿는다.
    """
    from tab_pdf import extract

    guessed = extract.extract_ir(str(PDF))
    kinds = [w["kind"] for w in guessed["warnings"]]
    assert "tempo_guessed" in kinds
    assert guessed["tempo"] == extract.DEFAULT_TEMPO

    given = extract.extract_ir(str(PDF), tempo=74)
    assert "tempo_guessed" not in [w["kind"] for w in given["warnings"]]
    assert given["tempo"] == 74


@needs_pdf
def test_header_fields_reach_the_gp5():
    from tab_pdf import build, extract
    import guitarpro

    ir = extract.extract_ir(str(PDF), tempo=74)
    song = build.build_song(ir)
    assert (song.artist, song.words, song.music, song.tab) == (
        "중식이", "정중식", "정중식", "이재범")
    assert song.key is guitarpro.KeySignature.CMajor
    assert song.measureHeaders[0].keySignature is guitarpro.KeySignature.CMajor
    assert song.tempo == 74

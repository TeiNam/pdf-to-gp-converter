"""곡 하나를 PDF 에서 IR 까지 만든다. 글자가 있는 악보와 스캔본이 여기서 갈린다."""

import functools
import os
import tempfile
import unicodedata
from dataclasses import dataclass

import pymupdf

from . import accompaniment, ai, charset, enrich, extract, refine, scanned
from .songs import Song

CREDITS = ("words", "music")


@dataclass(frozen=True)
class Options:
    tempo: int | None = None
    title: str | None = None
    artist: str | None = None
    tuning: tuple[int, ...] | None = None
    capo: int | None = None
    style: str = accompaniment.AUTO
    web: bool = True
    ai_limit: int | None = None


def stem_of(pdf_path: str) -> str:
    # macOS 는 한글 파일명을 자모로 풀어 준다
    return unicodedata.normalize("NFC", os.path.splitext(os.path.basename(pdf_path))[0])


def convert_song(pdf_path: str, song: Song, options: Options, *, is_scan: bool,
                 is_whole: bool, config: ai.Config | None, on_step=lambda _: None,
                 on_batch=None) -> dict:
    """`is_whole` 이면 파일 전체가 한 곡이다. `config` 가 None 이면 AI 를 쓰지 않는다."""
    make = (_scan_maker if is_scan else _text_maker)(
        pdf_path, song, options, is_whole, config, on_step)
    ir = make(options.tempo)
    if config is not None and options.web:
        # 노래집의 파일 이름은 곡과 상관없다
        ir = _enriched(ir, make, stem_of(pdf_path) if is_whole else "", config, on_step)
    ir = charset.fit(ir)
    if config is None or is_scan or all(m["kind"] == "chord" for m in ir["measures"]):
        return ir                       # 타브가 없으면 보정할 기타 표기도 없다
    on_step("타브 표기 보정")
    return refine.refine_ir(ir, config=config, limit=options.ai_limit, on_batch=on_batch)[0]


def _text_maker(pdf_path, song, options, is_whole, _config, _on_step):
    def make(tempo: int | None) -> dict:
        common = {"tempo": tempo, "artist": options.artist, "capo": options.capo,
                  "tuning": list(options.tuning) if options.tuning else None,
                  "style": options.style}
        if is_whole:
            return extract.extract_ir(pdf_path, title=options.title, **common)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "song.pdf")
            save_pages(pdf_path, song.pages, path)
            return extract.extract_ir(
                path, title=options.title or song.title or stem_of(pdf_path), **common)
    return make


def _scan_maker(pdf_path, song, options, _is_whole, config, on_step):
    ask = None if config is None else functools.partial(ai.ask_json, config)
    with pymupdf.open(pdf_path) as document:
        score = scanned.read(document, song.pages, ask, on_step)
    printed = song.tempo

    def make(tempo: int | None) -> dict:
        warn = extract._Warnings()
        known = tempo or printed
        if known is None:
            warn.add(0, "tempo_guessed", f"악보에 빠르기 표기가 없어 {extract.DEFAULT_TEMPO} "
                                         "을 넣었다 — --tempo 로 지정할 것")
        return scanned.to_ir(
            score, warn, title=options.title or song.title or stem_of(pdf_path),
            artist=options.artist if options.artist is not None else song.artist,
            credits={key: getattr(song, key) for key in CREDITS if getattr(song, key)},
            tuning=tuple(options.tuning or extract.STANDARD_TUNING), capo=options.capo or 0,
            style=options.style, tempo=known or extract.DEFAULT_TEMPO,
            tempo_source="지정" if tempo else "악보" if printed else "기본값(악보에 표기 없음)")
    return make


def save_pages(pdf_path: str, pages: tuple[int, ...], target: str) -> None:
    with pymupdf.open(pdf_path) as document, pymupdf.open() as excerpt:
        for page in pages:
            excerpt.insert_pdf(document, from_page=page, to_page=page)
        excerpt.save(target)


def _enriched(ir: dict, make, stem: str, config, on_step) -> dict:
    """악보에 없는 빠르기·가수·작사·작곡만 웹에서 채운다. 적혀 있는 값은 건드리지 않는다."""
    is_guessed = any(w["kind"] == "tempo_guessed" for w in ir["warnings"])
    missing = [key for key in CREDITS if not ir["credits"].get(key)]
    if not is_guessed and ir["artist"] and not missing:
        return ir
    title = ir["title"]
    on_step(f"웹에서 곡 정보 찾기 ({title})")
    try:
        found = enrich.look_up(config, title, ir["artist"], stem)
    except ai.AiUnavailable as exc:
        return {**ir, "warnings": [*ir["warnings"], {
            "measure": 0, "kind": "web_unavailable", "detail": f"곡 정보를 찾지 못했다: {exc}"}]}
    tempo = enrich.choose_tempo(
        found["bpm"], enrich.played_beats(ir["measures"]), found["seconds"]) if is_guessed else None
    if tempo is not None:
        # 빠르기에 따라 반주 주법이 달라지므로 처음부터 다시 만든다
        ir = {**make(tempo), "tempo_source": "웹 검색"}
    credits = {**ir["credits"], **{key: found[key] for key in missing if found[key]}}
    added = [*([f"빠르기 {tempo}"] if tempo is not None else []),
             *([f"가수 {found['artist']}"] if not ir["artist"] and found["artist"] else []),
             *(f"{'작사' if key == 'words' else '작곡'} {found[key]}" for key in missing
               if found[key])]
    if is_guessed and tempo is None:
        added.append("빠르기는 찾지 못했다")
    if not added:
        return ir
    return {**ir, "artist": ir["artist"] or found["artist"], "credits": credits,
            "warnings": [*ir["warnings"], {
                "measure": 0, "kind": "web_filled",
                "detail": ", ".join(added) + " — " + (" ".join(found["sources"]) or "출처 없음")}]}

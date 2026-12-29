#!/usr/bin/env python3
"""악보 PDF → Guitar Pro `.gp5` 변환 CLI. 스캔본과 여러 곡이 든 PDF 도 받는다.

    uv run convert.py pdf/나는반딧불.pdf
    uv run convert.py pdf/노래집.pdf            # 곡마다 gp/노래집/01 제목.gp5
    uv run convert.py pdf/x.pdf -o gp/y.gp5 --tempo 90 --ir gp/x.ir.json --open

Guitar Pro 8 은 스크립팅 API 가 없다 (AppleScript·sdef·플러그인 SDK 모두 없음).
`--open` 은 파일을 앱에 넘겨 열기만 요청한다 — 이미 열려 있는 문서를 갱신하지는
못하므로, 재변환했으면 GP8 에서 파일을 닫고 다시 열어야 한다.
"""

import argparse
import collections
import concurrent.futures
import functools
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata

import pymupdf

from tab_pdf import accompaniment, ai, build, charset, extract, omr, pipeline, songs

GUITAR_PRO_APP = "Guitar Pro 8"
# 산출물 기본 폴더 — 입력 pdf/ 와 대칭
DEFAULT_OUTPUT_DIR = "gp"
# IR 디버그 파일 확장자 — 입력을 덮어쓰지 못하게 강제한다
IR_SUFFIX = ".json"
# 결함성 경고 — 하나라도 있으면 변환 결과를 믿을 수 없다
DEFECT_KINDS = frozenset({
    "duration_mismatch", "empty_measure", "empty_beat",
    "unknown_chord", "unsnapped_digit", "time_signature",
    "lyric_lost", "ai_batch_failed", "system_skipped", "melody_mismatch",
})
# 여러 곡을 겹쳐 변환할 수. Audiveris 한 개가 메모리 1~2GB 를 쓴다
SONG_WORKERS = 3
NOTES_FILE = "확인할 점.txt"
MAX_NAME_LENGTH = 80
_UNSAFE_NAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def default_output_path(pdf_path: str) -> str:
    """산출 경로를 정하고 폴더를 만든다.

    `<root>/pdf/x.pdf` → `<root>/gp/x.gp5`. 그 외에는 PDF 옆에 `gp/` 를 만든다
    — 입력 폴더 밖으로 나가지 않는다.
    """
    source_dir = os.path.dirname(os.path.abspath(pdf_path))
    base = (os.path.dirname(source_dir)
            if os.path.basename(source_dir) == "pdf" else source_dir)
    out_dir = os.path.join(base, DEFAULT_OUTPUT_DIR)
    os.makedirs(out_dir, exist_ok=True)
    stem = os.path.splitext(os.path.basename(pdf_path))[0]
    return os.path.join(out_dir, f"{stem}.gp5")


def open_in_guitar_pro(file_path: str) -> None:
    """저장된 파일을 Guitar Pro 8 로 열도록 요청한다."""
    if shutil.which("open") is None:
        raise RuntimeError("macOS 의 open 명령을 찾을 수 없습니다")
    # 터미널의 LANG=…UTF-8 을 물려받으면 GP8 이 GP5 의 한글을 잘못 읽는다 (화면으로 확인)
    env = {name: value for name, value in os.environ.items()
           if name != "LANG" and not name.startswith("LC_")}
    subprocess.run(["open", "-a", GUITAR_PRO_APP, file_path], check=True, env=env)


def _same_path(a: str, b: str) -> bool:
    """두 경로가 같은 파일을 가리키는가.

    문자열 비교만으로는 부족하다 — macOS 파일시스템은 한글 파일명의 NFC/NFD
    표기를 같은 파일로 연다. 둘 다 있으면 실제 파일 동일성으로 본다.
    """
    if os.path.exists(a) and os.path.exists(b):
        return os.path.samefile(a, b)
    def key(path: str) -> str:
        return unicodedata.normalize(
            "NFC", os.path.normcase(os.path.abspath(path)))
    return key(a) == key(b)


def _validate(args) -> str | None:
    """사용자 입력을 검증한다. 문제가 있으면 메시지를 돌려준다."""
    if not os.path.isfile(args.pdf):
        return f"PDF 파일이 없습니다: {args.pdf}"
    if args.output is not None:
        if _same_path(args.output, args.pdf):
            # 산출물이 입력 PDF 를 덮어쓰면 원본이 사라진다
            return f"-o 가 입력 PDF 와 같습니다: {args.output}"
        if args.ir is not None and _same_path(args.output, args.ir):
            return f"-o 와 --ir 가 같은 파일입니다: {args.output}"
    if args.ir is None:
        return None
    if not args.ir.lower().endswith(IR_SUFFIX):
        return f"--ir 는 {IR_SUFFIX} 여야 합니다: {args.ir}"
    if _same_path(args.ir, args.pdf):
        # 원본 PDF 를 JSON 으로 덮어쓰면 복구할 수 없다
        return f"--ir 가 입력 PDF 와 같습니다: {args.ir}"
    return None


def _show_batch_progress(number: int, total: int, first: int, last: int) -> None:
    """AI 배치 진행 상황. 임시 출력이라 stderr 로 보낸다."""
    print(f"  AI 보정 {number}/{total}  마디 {first + 1}..{last + 1}",
          file=sys.stderr)


def _report_refinement(ir: dict) -> None:
    """AI 보정 내역을 출력한다. 폐기된 제안까지 드러낸다."""
    refinement = ir.get("refinement")
    if refinement is None:
        return
    # 폐기 목록의 op 는 모델이 준 값 그대로라 리스트·dict 일 수 있다.
    # Counter 에 그대로 넣으면 unhashable 로 보고 자체가 죽는다.
    applied = collections.Counter(str(c.get("op", "?")) for c in refinement["applied"])
    print(f"AI     : {refinement['backend']}  "
          f"배치 {refinement['batches']}개, 제안 {refinement['proposed']}건")
    print(f"  반영 : {sum(applied.values())}건 {dict(applied)}")
    if refinement.get("realized_beats"):
        print(f"  실현 : 새 보이싱으로 음을 채운 beat "
              f"{refinement['realized_beats']}개 (그전엔 무음이었다)")
    if refinement["rejected"]:
        reasons = collections.Counter(
            str(entry["correction"].get("op", "?"))
            for entry in refinement["rejected"])
        print(f"  폐기 : {len(refinement['rejected'])}건 {dict(reasons)}"
              " — 검증을 통과하지 못한 제안 (--ir 에 이유가 남는다)")
    if refinement["model_notes"]:
        print(f"  메모 : {len(refinement['model_notes'])}개 (--ir 에 남는다)")


def _report(ir: dict, output: str, mode: str) -> int:
    """변환 요약을 출력하고 결함성 경고 개수를 돌려준다."""
    beats = sum(len(m["beats"]) for m in ir["measures"])
    notes = sum(len(b["notes"]) for m in ir["measures"] for b in m["beats"])
    kinds = collections.Counter(m["kind"] for m in ir["measures"])
    print(f"제목   : {ir['title']}"
          + (f" / {ir['artist']}" if ir["artist"] else ""))
    print(f"마디   : {len(ir['measures'])}  (표기법 {dict(kinds)})")
    print(f"beat   : {beats}   노트: {notes}")
    print(f"저장   : {output}")
    melody = [b for m in ir["measures"] for b in m.get("melody", ())]
    if melody:
        print(f"선율   : 노트 {sum(len(b['notes']) for b in melody)}개 (Vocal 트랙)")
    styles = [(name, [m["index"] + 1 for m in group]) for name, group in itertools.groupby(
        ir["measures"], key=lambda m: m.get("style")) if name]
    if styles:
        print("반주   : " + ", ".join(
            f"{accompaniment.STYLE_NAMES[name]} {span[0]}-{span[-1]}" for name, span in styles)
            + "  (만든 편곡이다 — --style 로 바꾼다)")
    lyrics = sum(1 for m in ir["measures"] for b in [*m["beats"], *m.get("melody", ())]
                 if b.get("lyric"))
    if lyrics:
        print(f"가사   : {lyrics}개 beat 에 배정  (--lyrics {mode})")
    _report_refinement(ir)

    defects = [w for w in ir["warnings"] if w["kind"] in DEFECT_KINDS]
    substituted = collections.Counter(
        w["detail"] for w in ir["warnings"] if w["kind"] == charset.SUBSTITUTED)
    for warning in ir["warnings"]:
        if warning["kind"] in ("web_filled", "web_unavailable"):
            print(f"웹     : {warning['detail']}")
    if substituted:
        print("글자   : " + ", ".join(
            f"{detail} {count}곳" for detail, count in substituted.items())
            + "  (GP5 에 없는 글자라 바꿨다)")
    informational = [w for w in ir["warnings"]
                     if w["kind"] not in DEFECT_KINDS | {
                         charset.SUBSTITUTED, "web_filled", "web_unavailable"}]
    if informational:
        summary = collections.Counter(w["kind"] for w in informational)
        # 무엇이 반영됐는지 문장으로 박아두면 기능이 늘 때마다 거짓말이 된다.
        # 종류별 개수만 보여주고 해석은 --ir 에 맡긴다.
        print(f"미반영 : {sum(summary.values())}건 {dict(summary)}"
              " — 1차 추출에서 옮기지 못한 표기다 (--ir 에 마디별 이유가 있다)")
    if defects:
        print(f"\n결함성 경고 {len(defects)}건 — 결과를 그대로 믿지 말 것:",
              file=sys.stderr)
        for warning in defects:
            print(f"  m{warning['measure'] + 1} [{warning['kind']}] {warning['detail']}",
                  file=sys.stderr)
    return len(defects)


def _save(ir: dict, args, output: str) -> None:
    """IR(--ir)과 .gp5 를 저장한다."""
    if args.ir:
        # 먼저 쓴다 — .gp5 저장이 실패해도 AI 보정 결과가 남는다
        os.makedirs(os.path.dirname(os.path.abspath(args.ir)), exist_ok=True)
        with open(args.ir, "w", encoding="utf-8") as handle:
            json.dump(ir, handle, ensure_ascii=False, indent=2)
    os.makedirs(os.path.dirname(os.path.abspath(output)), exist_ok=True)
    build.write_gp5(build.build_song(ir, lyric_mode=args.lyrics), output)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="악보 PDF 를 Guitar Pro .gp5 로 변환한다. 스캔본은 Audiveris 가 필요하다.",
        epilog="GP8 에서 열어 원본 PDF 와 대조한 뒤 .gp 로 저장하면 된다.",
    )
    parser.add_argument("pdf", help="입력 PDF 경로")
    parser.add_argument("-o", "--output",
                        help="산출 .gp5 경로 (기본: 입력과 대칭인 gp/<이름>.gp5). "
                             "곡이 여럿이면 폴더")
    parser.add_argument("--pages", metavar="RANGES",
                        help="변환할 쪽. 쉼표로 나눈 범위마다 한 곡이다 (예: 3-4,5-6)")
    parser.add_argument("--ir", help="중간표현을 JSON 으로 저장할 경로 (디버그용)")
    parser.add_argument("--tempo", type=int, help="곡 템포 (기본 80)")
    parser.add_argument("--title", help="곡 제목 (기본: PDF 파일명)")
    parser.add_argument("--artist", help="아티스트")
    parser.add_argument("--tuning", metavar="NOTES",
                        help="대체 튜닝, 저음→고음 (예: DADGBE, 'Eb Ab Db Gb Bb Eb')")
    parser.add_argument("--capo", type=int,
                        help="카포 프렛 (기본: 머리글의 Capo 표기, 없으면 0)")
    parser.add_argument("--style", choices=accompaniment.STYLES,
                        default=accompaniment.AUTO,
                        help="타브 없는 악보의 기타 반주: auto=선율이 낮은 절은 핑거, "
                             "높은 후렴은 스트로크, finger, strum, hold=코드를 길게 울림. "
                             f"기본 {accompaniment.AUTO}")
    parser.add_argument("--open", action="store_true",
                        dest="open_app", help=f"저장 후 {GUITAR_PRO_APP} 로 열기")
    parser.add_argument("--lyrics", choices=build.LYRIC_MODES,
                        default=build.DEFAULT_LYRIC_MODE,
                        help="가사를 담을 곳: row=GP5 가사 줄(GP 가 음표에 분배), "
                             "beat=beat 별 텍스트(x 좌표 배정을 그대로 박는다). "
                             f"기본 {build.DEFAULT_LYRIC_MODE}")
    parser.add_argument("--ai", action=argparse.BooleanOptionalAction, default=True,
                        help="AI 로 스캔본을 읽고 타브를 보정한다 (.env 설정 필요)")
    parser.add_argument("--web", action=argparse.BooleanOptionalAction, default=True,
                        help="악보에 없는 빠르기·가수·작사·작곡을 웹에서 찾는다 (AI 필요)")
    parser.add_argument("--ai-limit", type=int, metavar="N",
                        help="AI 배치를 앞 N개만 보낸다 (비용 확인용)")
    return parser


def _find_songs(args, config) -> tuple[list[songs.Song], bool]:
    """(곡 목록, 스캔본인가). 읽을 수 없는 PDF 는 NotATabPdf."""
    try:
        document = pymupdf.open(args.pdf)
    except pymupdf.FileDataError as exc:
        raise extract.NotATabPdf(f"{args.pdf}: PDF 로 열 수 없다 ({exc})") from exc
    with document:
        is_scan = songs.is_scanned(document)
        if args.pages:
            chosen = songs.parse_ranges(args.pages, len(document))
            if is_scan and config is not None:
                chosen = songs.with_headers(
                    document, chosen, functools.partial(ai.ask_json, config))
            return chosen, is_scan
        if not is_scan:
            return songs.from_text(document), False
        if config is None:
            return [songs.Song(tuple(range(len(document))))], True
        _show_step("", f"곡 나누기 ({len(document)}쪽)")
        found = songs.from_images(document, functools.partial(ai.ask_json, config))
        if not found:
            raise extract.NotATabPdf(f"{args.pdf}: 오선 악보가 있는 쪽을 찾지 못했다")
        return found, True


def _show_step(title: str, step: str) -> None:
    print(f"  {f'[{title}] ' if title else ''}{step}", file=sys.stderr, flush=True)


def _convert_one(pdf_path: str, song: songs.Song, options, is_scan: bool, config,
                 lyrics: str, output: str) -> tuple[dict | None, str]:
    """여러 곡 중 하나를 변환해 저장한다. 실패해도 나머지 곡은 계속한다."""
    try:
        ir = pipeline.convert_song(
            pdf_path, song, options, is_scan=is_scan, is_whole=False, config=config,
            on_step=functools.partial(_show_step, song.title))
        build.write_gp5(build.build_song(ir, lyric_mode=lyrics), output)
        return ir, ""
    except (extract.NotATabPdf, charset.UnsupportedText, omr.OmrUnavailable,
            ai.AiUnavailable, OSError) as exc:
        return None, str(exc)


def _file_name(number: int, song: songs.Song) -> str:
    title = _UNSAFE_NAME.sub(" ", song.title).strip(" .")[:MAX_NAME_LENGTH]
    return f"{number:02} {title or f'{song.pages[0] + 1}쪽'}"


def _convert_book(args, found: list[songs.Song], is_scan: bool, options, config) -> int:
    """곡마다 .gp5 와 나눈 PDF 를 저장하고 확인할 점을 한 파일에 모은다."""
    stem = pipeline.stem_of(args.pdf)
    folder = args.output or os.path.splitext(default_output_path(args.pdf))[0]
    pages_folder = os.path.join(os.path.dirname(os.path.abspath(args.pdf)), stem)
    names = [_file_name(number, song) for number, song in enumerate(found, start=1)]
    os.makedirs(folder, exist_ok=True)
    os.makedirs(pages_folder, exist_ok=True)
    for name, song in zip(names, found):
        pipeline.save_pages(args.pdf, song.pages, os.path.join(pages_folder, f"{name}.pdf"))
    print(f"곡     : {len(found)}개 → {folder}")
    lines, failed, doubtful = [], 0, 0
    with concurrent.futures.ProcessPoolExecutor(SONG_WORKERS) as pool:
        jobs = [pool.submit(_convert_one, args.pdf, song, options, is_scan, config, args.lyrics,
                            os.path.join(folder, f"{name}.gp5"))
                for name, song in zip(names, found)]
        for name, job in zip(names, jobs):
            ir, problem = job.result()
            notes = _notes_of(ir) if ir else [f"변환하지 못했다: {problem}"]
            failed += ir is None
            doubtful += ir is not None and any(
                w["kind"] in DEFECT_KINDS for w in ir["warnings"])
            print(f"  {name}: " + (f"{len(ir['measures'])}마디, ♩={ir['tempo']}"
                                   f" ({ir['tempo_source']})" if ir else notes[0]))
            lines += [name + (f"  ♩={ir['tempo']} ({ir['tempo_source']})" if ir else ""),
                      *(f"   {note}" for note in notes)]
    notes_path = os.path.join(folder, NOTES_FILE)
    with open(notes_path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    print(f"확인   : {notes_path}  (실패 {failed}곡, 결함성 경고가 있는 곡 {doubtful}개)")
    return 1 if failed or doubtful else 0


def _notes_of(ir: dict) -> list[str]:
    """원본과 대조할 것만 고른다. 종류가 같은 마디는 한 줄로 모은다."""
    grouped: dict[str, list[int]] = {}
    for warning in ir["warnings"]:
        if warning["kind"] in DEFECT_KINDS or warning["kind"] in (
                "scan_reread", "scan_unread", "web_filled", "web_unavailable", "tempo_guessed"):
            grouped.setdefault(warning["detail"], []).append(warning["measure"] + 1)
    return [f"m{','.join(map(str, sorted(set(numbers))))}: {detail}"
            for detail, numbers in grouped.items()]


def _load_ai(args) -> ai.Config | None:
    """AI 는 기본으로 쓴다. 설정이 없으면 알리고 없이 간다."""
    ai.load_dotenv()                    # AUDIVERIS 는 AI 를 꺼도 여기서 읽는다
    if not args.ai:
        return None
    try:
        return ai.load_config()
    except ai.AiUnavailable as exc:
        print(f"AI     : 쓰지 않고 변환합니다 — {exc}", file=sys.stderr)
        return None


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.ai_limit is not None and not args.ai:
        parser.error("--ai-limit 은 --no-ai 와 함께 쓸 수 없습니다")
    if args.ai_limit is not None and args.ai_limit < 1:
        parser.error("--ai-limit 은 1 이상이어야 합니다")

    if args.capo is not None and not 0 <= args.capo <= 12:
        parser.error("--capo 는 0..12 여야 합니다")
    tuning = None
    if args.tuning:
        try:
            tuning = tuple(extract.parse_tuning(args.tuning))
        except ValueError as exc:
            print(f"오류: {exc}", file=sys.stderr)
            return 2

    problem = _validate(args)
    if problem:
        print(f"오류: {problem}", file=sys.stderr)
        return 2

    config = _load_ai(args)
    options = pipeline.Options(
        tempo=args.tempo, title=args.title, artist=args.artist, tuning=tuning, capo=args.capo,
        style=args.style, web=args.web, ai_limit=args.ai_limit)
    try:
        found, is_scan = _find_songs(args, config)
        if len(found) > 1:
            if args.ir or args.title or args.open_app or (
                    args.output or "").lower().endswith(".gp5"):
                print(f"오류: 곡이 {len(found)}개라 --ir·--title·--open 과 .gp5 로 끝나는 -o 를 "
                      "쓸 수 없습니다. -o 에는 폴더를 적거나 --pages 로 한 곡만 고르세요",
                      file=sys.stderr)
                return 2
            return _convert_book(args, found, is_scan, options, config)
        ir = pipeline.convert_song(
            args.pdf, found[0], options, is_scan=is_scan,
            is_whole=not args.pages, config=config,
            on_step=functools.partial(_show_step, ""), on_batch=_show_batch_progress)
        output = args.output or default_output_path(args.pdf)
        _save(ir, args, output)
    except (extract.NotATabPdf, charset.UnsupportedText, omr.OmrUnavailable,
            ai.AiUnavailable, ValueError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"오류: 저장하지 못했습니다 — {exc}", file=sys.stderr)
        return 2

    defects = _report(ir, output, args.lyrics)
    if args.open_app:
        try:
            open_in_guitar_pro(output)
        except (RuntimeError, OSError, subprocess.CalledProcessError) as exc:
            print(f"저장은 끝났지만 {GUITAR_PRO_APP} 로 열지 못했습니다 — {exc}",
                  file=sys.stderr)
            return 1
    return 1 if defects else 0


if __name__ == "__main__":
    sys.exit(main())

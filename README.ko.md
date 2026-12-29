<div align="center">

# pdf-to-gp-converter

**PDF 기타 타브, 멜로디 악보, 스캔한 노래집을 편집할 수 있는 Guitar Pro 파일로**

[![License](https://img.shields.io/badge/License-MIT-green)](LICENSE)

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)

[![Buy Me A Coffee](https://img.shields.io/badge/Buy%20Me%20A%20Coffee-FFDD00?style=for-the-badge&logo=buy-me-a-coffee&logoColor=black)](https://buymeacoffee.com/teinam)

[지원하는 PDF](#지원하는-pdf) · [Quick Start](#quick-start) · [AI](#ai-설정) · [Audiveris](#audiveris-설치) · [한계](#한계) · [상세 안내](docs/guide.md)

[English](README.md) · **한국어** · [日本語](README.ja.md)

<img src="docs/assets/demo.gif" alt="Morning Arpeggio 라는 기타 타브 PDF 를 명령 하나로 변환하고, 만들어진 .gp5 파일을 Guitar Pro 에서 열어 같은 음과 코드, 제목이 나오는 과정" width="800">

</div>

pdf-to-gp-converter 는 조판된 악보 PDF 에서 음·리듬·코드·한글 가사를 읽어 Guitar Pro `.gp5` 파일로 저장하는
명령줄 도구다. 악보가 PDF 로만 있을 때 모든 마디를 손으로 옮기는 대신, 변환된 파일을 확인하고 고치면 된다.

## 무엇이 좋은가

- **프렛 숫자만 옮기지 않는다.** 리듬, 코드 다이어그램, 스트로크, 해머온, 슬라이드, 타이, 도돌이표, 카포까지 옮긴다.
- **노래 선율이 별도 트랙으로 나온다.** 선율을 Vocal 트랙에 담고 한글 가사를 음에 붙인다.
- **멜로디 악보에도 기타 반주가 생긴다.** 타브가 없으면 코드명으로 핑거스타일과 스트로크 반주를 만든다.
- **확인할 마디를 알려 준다.** 의심스러운 마디 번호를 보여 주고 종료 코드 1 로 끝난다.
- **노래집을 한 번에 변환한다.** 스캔한 노래집을 곡마다 나눠 각각 `.gp5` 로 만든다.
- **무엇을 밖으로 보낼지 직접 정한다.** AI 를 설정하기 전에는 아무것도 보내지 않고, 설정한 뒤에도 `--no-ai` 와 `--no-web` 으로 끌 수 있다.

## 지원하는 PDF

악보 프로그램에서 내보낸 PDF(텍스트를 선택할 수 있고 선이 벡터인 것)가 가장 정확하다. Finale 악보를 기준으로
만들었다.

| PDF | 결과 |
|---|---|
| 기타 타브: 멜로디 오선과 6줄 타브가 짝을 이룬 악보 | 변환한다. 주된 대상이다 |
| 멜로디 악보: 한 단에 오선 하나와 코드명, 타브 없음 | 변환한다. 기타 파트는 채보가 아니라 만들어 낸 편곡이다 |
| SMuFL 폰트나 옛 Finale·Sibelius 폰트(Maestro, Opus, Petrucci, Sonata)를 쓴 악보 | 음악 기호를 알아본다 |
| 멜로디 오선 없이 타브만 있는 악보 | 거부한다 |
| 스캔한 멜로디 악보(텍스트 레이어 없음) | [Audiveris](https://github.com/Audiveris/audiveris/releases)와 AI 로 변환한다. 원본과 대조해야 한다 |
| 스캔한 기타 타브 | 지원하지 않는다 |
| 여러 곡이 든 PDF | 제목을 기준으로 나눈다. 잘못 나누면 `--pages 3-4,5-6` 으로 지정한다 |
| 베이스·7현 타브, 피아노·밴드 악보 | 지원하지 않는다 |

MuseScore, Dorico 등 다른 악보 프로그램의 PDF 는 시험하지 않았다.

## Quick Start

| 필요한 것 | 언제 |
|---|---|
| Git, [uv](https://docs.astral.sh/uv/) | 항상 |
| [Audiveris](https://github.com/Audiveris/audiveris/releases) (5.11.0 으로 확인했다) | **스캔 악보에만.** 음표를 읽는 프로그램이고 `uv sync` 로는 설치되지 않는다 |
| `.env` 의 AI 프로바이더 ([AI 설정](#ai-설정)) | 스캔 악보의 제목·코드·가사를 읽을 때 필요하다. 그 밖의 PDF 에서는 선택이다 |

의존성 하나에 Python 3.15 용 빌드가 없어 아직 3.15 에서는 설치되지 않는다. 그래서 3.14 를 지정한다.

```bash
git clone https://github.com/TeiNam/pdf-to-gp-converter.git
cd pdf-to-gp-converter
uv sync --python 3.14
uv run convert.py path/to/score.pdf --tempo 90
```

결과는 PDF 옆 `gp` 폴더에 `score.gp5` 로 저장된다. PDF 가 `pdf` 폴더 안에 있으면 그 폴더와 나란히 `gp` 폴더를
만든다. 다음은 두 마디짜리 시험 악보를 변환한 출력이다.

```text
제목   : score
마디   : 2  (표기법 {'fret': 2})
beat   : 8   노트: 8
저장   : /path/to/gp/score.gp5
```

Guitar Pro 에서 열어 원본 PDF 와 비교한 뒤 쓴다.

## 사용 예

```bash
uv run convert.py score.pdf --title "My Song" --artist "Me"  # 제목과 아티스트 지정
uv run convert.py score.pdf --tuning DADGBE --capo 2         # 대체 튜닝과 카포
uv run convert.py lead-sheet.pdf --style finger              # 반주 주법 지정
uv run convert.py songbook.pdf                               # 곡마다 gp/songbook/ 에 .gp5 저장
uv run convert.py songbook.pdf --pages 5-6                   # 5~6쪽의 곡만
uv run convert.py score.pdf -o out/song.gp5 --open           # 저장 위치를 정하고 Guitar Pro 8 로 열기 (macOS)
```

악보에 빠르기 표기가 없으면 제목과 가수 이름으로 웹에서 찾는다. 찾지 못하거나 AI 를 끄면 80 BPM 을 넣고 알려
준다. 실제 빠르기는 `--tempo` 로 지정한다.
반주 주법, 가사 배치, 종료 코드는 [상세 안내](docs/guide.md)에 있다.

## AI 설정

`.env` 를 채우면 AI 를 기본으로 쓴다. 비워 두면 AI 없이 변환한다고 알리고, 악보 프로그램에서 내보낸 PDF 는 그대로
변환한다.

```bash
cp .env.example .env
# 프로바이더 하나를 채운 뒤 평소처럼 변환한다
```

| 프로바이더 | 필요한 것 | 웹 검색 |
|---|---|---|
| Claude API | `ANTHROPIC_API_KEY` | 모델에 내장 |
| OpenAI | `OPENAI_API_KEY` | 모델에 내장 |
| Amazon Bedrock | `AWS_BEARER_TOKEN_BEDROCK` 또는 `BEDROCK_PROFILES` 에 적은 AWS 프로파일 | `BRAVE_API_KEY` 권장 |
| Ollama 같은 OpenAI 호환 서버 | `OPENAI_BASE_URL` | `BRAVE_API_KEY` 권장 |

`BRAVE_API_KEY` 가 없으면 아래 둘은 DuckDuckGo 로 찾는데, 몇 곡 만에 자동 검색이 막힌다.

- **AI 가 하는 일:** 스캔본에서는 제목, 코드, 가사, 진행 기호를 읽고 박자가 안 맞는 마디를 다시 읽는다. 타브에서는 연주법, 가사 배치, 코드 폼을 제안한다. 모든 답은 검증을 거쳐야 반영된다.
- **보내는 것:** 스캔본은 악보 그림을 보낸다. 그 밖의 PDF 는 음, 코드명, 가사, 기호 위치를 텍스트로만 보낸다. 웹 검색에는 제목, 가수, 파일 이름을 보낸다.
- **끄는 방법:** `--no-ai` 는 위의 모든 일을, `--no-web` 은 웹 검색만 끈다.

## Audiveris 설치

스캔 악보를 변환하려면 무료 악보 인식 프로그램 [Audiveris](https://github.com/Audiveris/audiveris/releases)가 꼭
있어야 한다. Java 는 함께 들어 있다.

1. [배포 페이지](https://github.com/Audiveris/audiveris/releases)에서 운영체제에 맞는 설치 파일을 받는다. macOS 는
   `.dmg`(Apple Silicon 은 `arm64`), Windows 는 `.msi`, Ubuntu 는 `.deb` 다.
2. 설치한다. macOS 에서는 Audiveris 를 응용 프로그램 폴더로 옮긴다.
3. 스캔 악보를 변환한다. Audiveris 를 찾지 못한다고 나오면 실행 파일 경로를 `.env` 에 적는다.

```bash
AUDIVERIS=/Applications/Audiveris.app/Contents/MacOS/Audiveris
```

## 한계

- 스캔본은 박자가 맞아도 음이 틀릴 수 있다. 두 성부가 겹친 마디가 특히 그렇다. 원본과 대조한다.
- 한글 가사가 있는 악보에서만 가사를 읽는다. 전부 영문인 가사는 건너뛴다.
- 제목·아티스트·가사에는 한국어 cp949 인코딩에 있는 글자만 쓸 수 있다. `é` 같은 악센트 글자는 `e` 로 바꿔 저장하고 알린다. `駆` 처럼 바꿀 글자가 없으면 변환이 멈춘다.
- 4/4 가 아닌 타브 악보는 변환하지만 항상 경고로 끝난다. 이 경로는 실제 악보로 검증하지 않았다.
- 트릴, 트레몰로, 리타르단도 같은 빠르기 변화, 타브에서 줄바꿈을 건너는 타이는 옮기지 않는다.

[옮기는 표기와 옮기지 않는 표기의 전체 목록](docs/guide.md#무엇이-옮겨지고-무엇이-안-옮겨지는가)을 참고한다.

## 기여

개발 환경과 테스트는 상세 안내의 [개발](docs/guide.md#개발) 절에 있다.
이슈와 PR 에 저작권이 있는 악보를 첨부하지 않는다.

## 라이선스

이 저장소의 코드는 [MIT 라이선스](LICENSE)로 공개한다. 의존성에는 각자의 조건이 있다. PyMuPDF 는 AGPL-3.0 과 상용
라이선스 중 하나를 고르는 이중 라이선스이고, PyGuitarPro 는 LGPL-3.0 이다. Audiveris(AGPL-3.0)는 포함하지 않고, 사용자가 설치한
것을 실행만 한다. PyMuPDF 를 함께 묶어 배포하거나
서비스로 제공하면 그 조건도 따라야 한다.

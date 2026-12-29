<div align="center">

# pdf-to-gp-converter

**Turn a PDF guitar tab, lead sheet or scanned songbook into editable Guitar Pro files**

[![License](https://img.shields.io/badge/License-MIT-green)](LICENSE)

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)

[![Buy Me A Coffee](https://img.shields.io/badge/Buy%20Me%20A%20Coffee-FFDD00?style=for-the-badge&logo=buy-me-a-coffee&logoColor=black)](https://buymeacoffee.com/teinam)

[Supported PDFs](#supported-pdfs) · [Quick Start](#quick-start) · [AI](#ai-setup) · [Audiveris](#installing-audiveris) · [Limits](#limits) · [Guide](docs/guide.md)

**English** · [한국어](README.ko.md) · [日本語](README.ja.md)

<img src="docs/assets/demo.gif" alt="A guitar tab PDF titled Morning Arpeggio is converted with one command, and the resulting .gp5 file opens in Guitar Pro with the same notes, chords, and title" width="800">

</div>

pdf-to-gp-converter is a command-line tool that reads the notes, rhythm, chords and Korean lyrics in a
score PDF and writes a Guitar Pro `.gp5` file. Scanned scores and PDFs with several songs work too. It is for guitarists who have a score only as a PDF
and would rather check a converted file than re-enter every bar by hand.

## Why use it

- **Keep the details, not just the fret numbers.** Rhythm, chord diagrams, strokes, hammer-ons, slides, ties, repeats and capo come across too.
- **Get the vocal line as its own track.** The sung melody goes to a Vocal track with Korean lyrics attached to the notes.
- **Get a guitar part from a lead sheet.** With no tab on the page, the tool arranges fingerstyle and strummed accompaniment from the chord names.
- **Know which bars to check.** Doubtful bars are listed by number, and the command exits with code 1.
- **Convert a whole songbook at once.** A scanned book is split into songs, and each one gets its own `.gp5` file.
- **You decide what leaves your computer.** Nothing is sent until you configure an AI provider, and `--no-ai` and `--no-web` turn those steps off.

## Supported PDFs

PDFs from notation software (selectable text and vector lines) give the most reliable result. The tool was
built around Finale scores.

| PDF | Result |
|---|---|
| Guitar tab: a five-line melody staff paired with a six-line tab | Converted. This is the main target |
| Lead sheet: one melody staff per system with chord names, no tab | Converted. The guitar part is a generated arrangement, not a transcription |
| Scores using SMuFL fonts, or older Finale and Sibelius fonts (Maestro, Opus, Petrucci, Sonata) | Music symbols are recognized |
| Tab without a melody staff above it | Rejected |
| Scanned lead sheet (no text layer) | Converted with [Audiveris](https://github.com/Audiveris/audiveris/releases) and an AI model. Compare it with the original |
| Scanned guitar tab | Not supported |
| Several songs in one PDF | Split by title. Use `--pages 3-4,5-6` if the split is wrong |
| Bass or seven-string tab, piano or band score | Not supported |

Other notation programs such as MuseScore and Dorico have not been tested.

## Quick Start

| Requirement | When you need it |
|---|---|
| Git and [uv](https://docs.astral.sh/uv/) | Always |
| [Audiveris](https://github.com/Audiveris/audiveris/releases) (tested with 5.11.0) | **Scanned scores only.** It reads the notes and is not installed by `uv sync` |
| An AI provider in `.env` ([AI setup](#ai-setup)) | Scanned scores need it for titles, chords and lyrics. Optional for other PDFs |

Python 3.15 does not work yet because a dependency has no build for it, so the commands pin 3.14.

```bash
git clone https://github.com/TeiNam/pdf-to-gp-converter.git
cd pdf-to-gp-converter
uv sync --python 3.14
uv run convert.py path/to/score.pdf --tempo 90
```

The result is saved as `score.gp5` in a `gp` folder next to your PDF. If the PDF is in a folder named `pdf`, the
`gp` folder is created beside that folder instead. Messages are in Korean. This is the output for a two-bar test score (title, bars, beats and notes, saved file):

```text
제목   : score
마디   : 2  (표기법 {'fret': 2})
beat   : 8   노트: 8
저장   : /path/to/gp/score.gp5
```

Open the file in Guitar Pro and compare it with the PDF before you rely on it.

## More examples

```bash
uv run convert.py score.pdf --title "My Song" --artist "Me"  # Set the title and artist
uv run convert.py score.pdf --tuning DADGBE --capo 2         # Alternate tuning and capo
uv run convert.py lead-sheet.pdf --style finger              # Choose the accompaniment style
uv run convert.py songbook.pdf                               # One .gp5 per song, in gp/songbook/
uv run convert.py songbook.pdf --pages 5-6                   # Only the song on pages 5-6
uv run convert.py score.pdf -o out/song.gp5 --open           # Choose the output file, then open it in Guitar Pro 8 (macOS)
```

If the score has no tempo mark, the tool looks it up on the web by title and artist. If that fails, or AI is off,
it uses 80 BPM and says so. Set the real tempo with `--tempo`.
The [guide](docs/guide.md) (in Korean) covers every accompaniment style, lyric placement and exit codes.

## AI setup

AI is on by default once `.env` is filled in. Without it, PDFs from notation software still convert, and the tool
says that it is running without AI.

```bash
cp .env.example .env
# Fill in one provider, then convert as usual
```

| Provider | Needs | Web search |
|---|---|---|
| Claude API | `ANTHROPIC_API_KEY` | Built into the model |
| OpenAI | `OPENAI_API_KEY` | Built into the model |
| Amazon Bedrock | `AWS_BEARER_TOKEN_BEDROCK`, or AWS profiles in `BEDROCK_PROFILES` | `BRAVE_API_KEY` recommended |
| OpenAI-compatible server, such as Ollama | `OPENAI_BASE_URL` | `BRAVE_API_KEY` recommended |

Without `BRAVE_API_KEY`, the last two try DuckDuckGo, which blocks automated searches after a few songs.

- **What AI does:** on scans it reads titles, chords, lyrics and signs, and rereads bars whose rhythm does not add up. On tabs it suggests techniques, lyric placement and chord shapes. Every answer is checked before use.
- **What is sent:** for scans, pictures of the score. For other PDFs, only text: notes, chord names, lyrics and symbol positions. Web lookups send the title, artist and file name.
- **Turning it off:** `--no-ai` stops everything above. `--no-web` stops only the web lookup.

## Installing Audiveris

Scanned scores cannot be converted without [Audiveris](https://github.com/Audiveris/audiveris/releases), a free
music recognition program. Java is bundled with it.

1. Download the installer for your system from the [releases page](https://github.com/Audiveris/audiveris/releases):
   `.dmg` for macOS (`arm64` for Apple silicon), `.msi` for Windows, `.deb` for Ubuntu.
2. Install it. On macOS, drag Audiveris to the Applications folder.
3. Convert a scan. If the tool says it cannot find Audiveris, add the path to its executable to `.env`:

```bash
AUDIVERIS=/Applications/Audiveris.app/Contents/MacOS/Audiveris
```

## Limits

- Scans can contain wrong notes even when the rhythm adds up, especially where two voices overlap. Check them against the original.
- Lyrics are read only when the score has Korean lyrics. All-English lyrics are skipped.
- Titles, artists and lyrics can use only characters in the Korean cp949 encoding. Accented letters such as `é` are saved as `e` and reported. A character with no plain form, such as `駆`, stops the conversion.
- Tab scores in a time signature other than 4/4 are converted but always end with a warning, because that path has not been checked against real scores.
- Trills, tremolo, tempo changes such as ritardando, and ties across line breaks in tab are not carried over.

See the [full list of what is and is not converted](docs/guide.md#무엇이-옮겨지고-무엇이-안-옮겨지는가) (in Korean).

## Contributing

Setup and tests are in the [development section](docs/guide.md#개발) of the guide (in Korean).
Do not attach copyrighted scores to issues or pull requests.

## License

The code in this repository is available under the [MIT License](LICENSE). Its dependencies have their own terms:
PyMuPDF is AGPL-3.0 or commercial (dual-licensed), and PyGuitarPro is LGPL-3.0. Audiveris (AGPL-3.0) is not
included; the tool only runs a copy you installed. If you distribute this tool
bundled with PyMuPDF or offer it as a service, you must follow those terms as well.

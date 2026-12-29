<div align="center">

# pdf-to-gp-converter

**Turn a PDF guitar tab or lead sheet into an editable Guitar Pro file**

[![License](https://img.shields.io/badge/License-MIT-green)](LICENSE)

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)

[![Buy Me A Coffee](https://img.shields.io/badge/Buy%20Me%20A%20Coffee-FFDD00?style=for-the-badge&logo=buy-me-a-coffee&logoColor=black)](https://buymeacoffee.com/teinam)

[Supported PDFs](#supported-pdfs) · [Quick Start](#quick-start) · [AI correction](#optional-ai-correction) · [Limits](#limits) · [Guide](docs/guide.md)

**English** · [한국어](README.ko.md) · [日本語](README.ja.md)

<img src="docs/assets/demo.gif" alt="A guitar tab PDF titled Morning Arpeggio is converted with one command, and the resulting .gp5 file opens in Guitar Pro with the same notes, chords, and title" width="800">

</div>

pdf-to-gp-converter is a command-line tool that reads the notes, rhythm, chords and Korean lyrics in an
engraved score PDF and writes a Guitar Pro `.gp5` file. It is for guitarists who have a score only as a PDF
and would rather check a converted file than re-enter every bar by hand.

## Why use it

- **Keep the details, not just the fret numbers.** Rhythm, chord diagrams, strokes, hammer-ons, slides, ties, repeats and capo come across too.
- **Get the vocal line as its own track.** The sung melody goes to a Vocal track with Korean lyrics attached to the notes.
- **Get a guitar part from a lead sheet.** With no tab on the page, the tool arranges fingerstyle and strummed accompaniment from the chord names.
- **Know which bars to check.** Doubtful bars are listed by number, and the command exits with code 1.
- **Stay offline by default.** Conversion runs on your computer. Nothing is sent anywhere unless you add `--ai`.

## Supported PDFs

The PDF must come from notation software, with selectable text and vector lines. The tool was built around
Finale scores.

| PDF | Result |
|---|---|
| Guitar tab: a five-line melody staff paired with a six-line tab | Converted. This is the main target |
| Lead sheet: one melody staff per system with chord names, no tab | Converted. The guitar part is a generated arrangement, not a transcription |
| Scores using SMuFL fonts, or older Finale and Sibelius fonts (Maestro, Opus, Petrucci, Sonata) | Music symbols are recognized |
| Tab without a melody staff above it | Rejected |
| Scanned or photographed score (no text layer) | Rejected. There is no OCR |
| Bass or seven-string tab, piano or band score | Not supported |

Other notation programs such as MuseScore and Dorico have not been tested.

## Quick Start

You need Git, [uv](https://docs.astral.sh/uv/) and a supported PDF. Python 3.15 does not work yet because a
dependency has no build for it, so the commands pin 3.14.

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
uv run convert.py score.pdf -o out/song.gp5 --open           # Choose the output file, then open it in Guitar Pro 8 (macOS)
```

If the score has no tempo mark, the tool uses 80 BPM and says so. Set the real tempo with `--tempo`.
The [guide](docs/guide.md) (in Korean) covers every accompaniment style, lyric placement and exit codes.

## Optional AI correction

`--ai` asks a language model to fill in markings the converter saw but could not interpret, such as accents,
muted notes and crowded lyrics. You do not need it for a normal conversion.

```bash
cp .env.example .env
# Fill in .env, then:
uv run convert.py score.pdf --ai
```

- **Models:** `.env.example` is set up for Claude Opus 5 on Amazon Bedrock and needs `AWS_BEARER_TOKEN_BEDROCK` or AWS profiles listed in `BEDROCK_PROFILES`. You can switch to OpenAI or any OpenAI-compatible server, including local ones such as Ollama.
- **What is sent:** notes, chord names, lyrics and symbol positions as text. No page images are sent.
- **What it can change:** techniques, lyric placement, chord names and chord shapes. Every suggestion is checked before use. Frets and rhythms read from the page are never changed.
- **Cost check:** `--ai-limit 1` sends only the first four bars. Results can vary between runs.

## Limits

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
PyMuPDF is AGPL-3.0 or commercial (dual-licensed), and PyGuitarPro is LGPL-3.0. If you distribute this tool
bundled with PyMuPDF or offer it as a service, you must follow those terms as well.

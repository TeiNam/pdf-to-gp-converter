<div align="center">

# pdf-to-gp-converter

**PDFのギタータブ譜とメロディ譜を、編集できるGuitar Proファイルに**

[![License](https://img.shields.io/badge/License-MIT-green)](LICENSE)

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)

[![Buy Me A Coffee](https://img.shields.io/badge/Buy%20Me%20A%20Coffee-FFDD00?style=for-the-badge&logo=buy-me-a-coffee&logoColor=black)](https://buymeacoffee.com/teinam)

[対応するPDF](#対応するpdf) · [Quick Start](#quick-start) · [AI補正](#ai補正任意) · [制限](#制限) · [詳細ガイド](docs/guide.md)

[English](README.md) · [한국어](README.ko.md) · **日本語**

<img src="docs/assets/demo.gif" alt="Morning Arpeggio というギタータブ譜の PDF を 1 つのコマンドで変換し、できた .gp5 ファイルを Guitar Pro で開くと同じ音・コード・曲名が表示されるまでの流れ" width="800">

</div>

pdf-to-gp-converterは、浄書された楽譜PDFから音符、リズム、コード、韓国語の歌詞を読み取り、Guitar Proの
`.gp5`ファイルとして保存するコマンドラインツールです。PDFしかない楽譜を1小節ずつ手で入力する代わりに、
変換結果を確認して直すだけで済みます。

## 特長

- **フレット番号以外も引き継ぎます。** リズム、コードダイアグラム、ストローク、ハンマリング、スライド、タイ、反復記号、カポも変換します。
- **歌のメロディが独立したトラックになります。** メロディをVocalトラックに入れ、韓国語の歌詞を音符に付けます。
- **メロディ譜からギター伴奏を作れます。** タブ譜がなければ、コード名からフィンガースタイルとストロークの伴奏を作ります。
- **確認すべき小節がわかります。** 疑わしい小節の番号を表示し、終了コード1で終わります。
- **標準ではオフラインで動きます。** 変換は手元のコンピューターで行い、`--ai`を付けない限り外部には何も送りません。

## 対応するPDF

楽譜作成ソフトから書き出したPDFが必要です。テキストを選択でき、線がベクターで描かれているものに限ります。
Finaleの楽譜を基準に作られています。

| PDF | 結果 |
|---|---|
| ギタータブ譜: メロディの五線と6線タブが組になった楽譜 | 変換します。主な対象です |
| メロディ譜: 1段に五線1つとコード名、タブなし | 変換します。ギターパートは採譜ではなく、生成した編曲です |
| SMuFLフォント、または旧来のFinale・Sibeliusフォント（Maestro、Opus、Petrucci、Sonata）の楽譜 | 音楽記号を認識します |
| メロディの五線がないタブ譜 | 受け付けません |
| スキャンや撮影した楽譜（テキストレイヤーなし） | 受け付けません。OCR機能はありません |
| ベースや7弦のタブ譜、ピアノ譜、バンドスコア | 対応していません |

MuseScoreやDoricoなど、ほかの楽譜作成ソフトのPDFは試していません。

## Quick Start

Git、[uv](https://docs.astral.sh/uv/)、対応するPDFが必要です。依存パッケージの1つにPython 3.15用のビルドがなく、
3.15ではまだインストールできないため、3.14を指定しています。

```bash
git clone https://github.com/TeiNam/pdf-to-gp-converter.git
cd pdf-to-gp-converter
uv sync --python 3.14
uv run convert.py path/to/score.pdf --tempo 90
```

結果は、PDFと同じ場所の`gp`フォルダーに`score.gp5`として保存されます。PDFが`pdf`フォルダーの中にある場合は、
そのフォルダーと並べて`gp`フォルダーを作ります。メッセージは韓国語です。次は2小節のテスト用楽譜を変換したときの出力です（曲名、小節数、拍と音符の数、保存先）。

```text
제목   : score
마디   : 2  (표기법 {'fret': 2})
beat   : 8   노트: 8
저장   : /path/to/gp/score.gp5
```

Guitar Proで開き、元のPDFと見比べてから使ってください。

## 使用例

```bash
uv run convert.py score.pdf --title "My Song" --artist "Me"  # 曲名とアーティストを指定
uv run convert.py score.pdf --tuning DADGBE --capo 2         # 変則チューニングとカポ
uv run convert.py lead-sheet.pdf --style finger              # 伴奏の奏法を指定
uv run convert.py score.pdf -o out/song.gp5 --open           # 保存先を指定し、Guitar Pro 8で開く（macOS）
```

楽譜にテンポの表記がなければ80 BPMとし、その旨を表示します。実際のテンポは`--tempo`で指定してください。
伴奏の奏法、歌詞の配置、終了コードは[詳細ガイド](docs/guide.md)（韓国語）にあります。

## AI補正（任意）

`--ai`を付けると、変換ツールが読み取ったものの意味を判断できなかった表記を言語モデルで補います。アクセント、
ミュートノート、詰まった歌詞などが対象です。通常の変換には必要ありません。

```bash
cp .env.example .env
# .envを設定してから実行
uv run convert.py score.pdf --ai
```

- **モデル:** `.env.example`はAmazon BedrockのClaude Opus 5用に設定されており、`AWS_BEARER_TOKEN_BEDROCK`、または`BEDROCK_PROFILES`に並べたAWSプロファイルが必要です。OpenAIのほか、Ollamaなどのローカルサーバーを含むOpenAI互換サーバーにも切り替えられます。
- **送信する内容:** 音符、コード名、歌詞、記号の位置をテキストで送ります。ページの画像は送りません。
- **変更できる内容:** 奏法、歌詞の配置、コード名、コードフォームです。提案はすべて検証してから反映します。楽譜から読み取ったフレットとリズムは変更しません。
- **費用の確認:** `--ai-limit 1`は最初の4小節だけを送ります。結果は実行ごとに少し変わることがあります。

## 制限

- 歌詞を読み取るのは、韓国語の歌詞がある楽譜だけです。英語だけの歌詞は読み飛ばします。
- 曲名、アーティスト名、歌詞に使えるのは、韓国語のcp949エンコーディングにある文字だけです。`é`のようなアクセント付き文字は`e`に置き換えて保存し、画面で知らせます。`駆`のように置き換えられない文字があると変換が止まります。
- 4/4以外のタブ譜も変換しますが、必ず警告付きで終わります。この処理は実際の楽譜で検証していません。
- トリル、トレモロ、リタルダンドなどのテンポ変化、タブ譜で段をまたぐタイは変換しません。

[変換する表記としない表記の一覧](docs/guide.md#무엇이-옮겨지고-무엇이-안-옮겨지는가)（韓国語）も参照してください。

## コントリビュート

開発環境とテストについては、詳細ガイドの[開発](docs/guide.md#개발)の節（韓国語）をご覧ください。
Issueやプルリクエストに、著作権のある楽譜を添付しないでください。

## ライセンス

このリポジトリのコードは[MITライセンス](LICENSE)で公開しています。依存パッケージにはそれぞれの条件があります。
PyMuPDFはAGPL-3.0または商用のデュアルライセンス、PyGuitarProはLGPL-3.0です。PyMuPDFを同梱して配布する場合や、
サービスとして提供する場合は、その条件にも従う必要があります。

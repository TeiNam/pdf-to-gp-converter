<div align="center">

# pdf-to-gp-converter

**PDFのギタータブ譜、メロディ譜、スキャンした歌集を、編集できるGuitar Proファイルに**

[![License](https://img.shields.io/badge/License-MIT-green)](LICENSE)

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)

[![Buy Me A Coffee](https://img.shields.io/badge/Buy%20Me%20A%20Coffee-FFDD00?style=for-the-badge&logo=buy-me-a-coffee&logoColor=black)](https://buymeacoffee.com/teinam)

[対応するPDF](#対応するpdf) · [Quick Start](#quick-start) · [AI](#aiの設定) · [Audiveris](#audiverisのインストール) · [制限](#制限) · [詳細ガイド](docs/guide.md)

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
- **歌集をまとめて変換できます。** スキャンした歌集を曲ごとに分け、それぞれ`.gp5`にします。
- **外部に送る内容を自分で決められます。** AIを設定するまでは何も送りません。設定後も`--no-ai`と`--no-web`で止められます。

## 対応するPDF

楽譜作成ソフトから書き出したPDF（テキストを選択でき、線がベクターのもの）が最も正確です。
Finaleの楽譜を基準に作られています。

| PDF | 結果 |
|---|---|
| ギタータブ譜: メロディの五線と6線タブが組になった楽譜 | 変換します。主な対象です |
| メロディ譜: 1段に五線1つとコード名、タブなし | 変換します。ギターパートは採譜ではなく、生成した編曲です |
| SMuFLフォント、または旧来のFinale・Sibeliusフォント（Maestro、Opus、Petrucci、Sonata）の楽譜 | 音楽記号を認識します |
| メロディの五線がないタブ譜 | 受け付けません |
| スキャンしたメロディ譜（テキストレイヤーなし） | [Audiveris](https://github.com/Audiveris/audiveris/releases)とAIで変換します。原本との照合が必要です |
| スキャンしたギタータブ譜 | 対応していません |
| 複数の曲が入ったPDF | 曲名で分けます。分け方が違うときは`--pages 3-4,5-6`で指定します |
| ベースや7弦のタブ譜、ピアノ譜、バンドスコア | 対応していません |

MuseScoreやDoricoなど、ほかの楽譜作成ソフトのPDFは試していません。

## Quick Start

| 必要なもの | 使う場面 |
|---|---|
| Git、[uv](https://docs.astral.sh/uv/) | 常に必要 |
| [Audiveris](https://github.com/Audiveris/audiveris/releases)（5.11.0で確認済み） | **スキャンした楽譜だけ。** 音符を読むプログラムで、`uv sync`ではインストールされません |
| `.env`のAIプロバイダー（[AIの設定](#aiの設定)） | スキャンした楽譜の曲名、コード、歌詞を読むために必要です。それ以外のPDFでは任意です |

依存パッケージの1つにPython 3.15用のビルドがなく、3.15ではまだインストールできないため、3.14を指定しています。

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
uv run convert.py songbook.pdf                               # 曲ごとにgp/songbook/へ.gp5を保存
uv run convert.py songbook.pdf --pages 5-6                   # 5〜6ページの曲だけ
uv run convert.py score.pdf -o out/song.gp5 --open           # 保存先を指定し、Guitar Pro 8で開く（macOS）
```

楽譜にテンポの表記がなければ、曲名と歌手名を使ってウェブで調べます。見つからない場合やAIを使わない場合は
80 BPMとし、その旨を表示します。実際のテンポは`--tempo`で指定してください。
伴奏の奏法、歌詞の配置、終了コードは[詳細ガイド](docs/guide.md)（韓国語）にあります。

## AIの設定

`.env`を設定すると、AIを標準で使います。未設定の場合はAIなしで変換することを知らせ、楽譜作成ソフトから書き出した
PDFはそのまま変換します。

```bash
cp .env.example .env
# プロバイダーを1つ設定し、いつもどおり変換する
```

| プロバイダー | 必要なもの | ウェブ検索 |
|---|---|---|
| Claude API | `ANTHROPIC_API_KEY` | モデルに内蔵 |
| OpenAI | `OPENAI_API_KEY` | モデルに内蔵 |
| Amazon Bedrock | `AWS_BEARER_TOKEN_BEDROCK`、または`BEDROCK_PROFILES`に並べたAWSプロファイル | `BRAVE_API_KEY`を推奨 |
| OllamaなどのOpenAI互換サーバー | `OPENAI_BASE_URL` | `BRAVE_API_KEY`を推奨 |

`BRAVE_API_KEY`がなければ、下の2つはDuckDuckGoで検索しますが、数曲で自動検索が遮断されます。

- **AIの役割:** スキャンした楽譜では曲名、コード、歌詞、進行記号を読み、拍数が合わない小節を読み直します。タブ譜では奏法、歌詞の配置、コードフォームを提案します。答えはすべて検証してから反映します。
- **送信する内容:** スキャンした楽譜は画像を送ります。それ以外のPDFは音符、コード名、歌詞、記号の位置をテキストだけで送ります。ウェブ検索には曲名、歌手名、ファイル名を送ります。
- **止める方法:** `--no-ai`は上のすべてを、`--no-web`はウェブ検索だけを止めます。

## Audiverisのインストール

スキャンした楽譜の変換には、無料の楽譜認識プログラム[Audiveris](https://github.com/Audiveris/audiveris/releases)が
必須です。Javaは同梱されています。

1. [リリースページ](https://github.com/Audiveris/audiveris/releases)から、OSに合うインストーラーをダウンロードします。
   macOSは`.dmg`（Appleシリコンは`arm64`）、Windowsは`.msi`、Ubuntuは`.deb`です。
2. インストールします。macOSではAudiverisをアプリケーションフォルダーに移します。
3. スキャンした楽譜を変換します。Audiverisが見つからないと表示されたら、実行ファイルのパスを`.env`に書きます。

```bash
AUDIVERIS=/Applications/Audiveris.app/Contents/MacOS/Audiveris
```

## 制限

- スキャンした楽譜では、拍数が合っていても音が違うことがあります。2つの声部が重なる小節は特に注意し、原本と照合してください。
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
PyMuPDFはAGPL-3.0または商用のデュアルライセンス、PyGuitarProはLGPL-3.0です。Audiveris（AGPL-3.0）は同梱せず、
利用者がインストールしたものを実行するだけです。PyMuPDFを同梱して配布する場合や、
サービスとして提供する場合は、その条件にも従う必要があります。

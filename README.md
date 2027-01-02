# xangiOS

[English](README.en.md)

> [!NOTE]
> xangiOS はまだプロトタイプです。使える機能は少なく、現時点での実用性も低いです。

**AI のためにコンピュータを一命令から作り直す**

xangiOS は、専属 AI と一緒に自分の道具を育てる **Personal Agentic OS** の研究プロジェクトです。あなたの好みを学んだ AI が、必要なときにアプリを作る OS を目指しています。将来は、個人版として公開するものを **AI モデルとシステムプロンプトだけ** に絞りたいと考えています。

**[xangiOS Factory で遊ぶ（HTML をダウンロード）](https://github.com/karaage0703/xangios-factory/releases/download/v0.1.0/xangios-factory-v0.1.0.html)**

<details>
<summary>AI に xangiOS Factory の起動を頼む</summary>

```text
この HTML を保存してブラウザーで開いてください。保存済みなら前回のファイルを使ってください。
https://github.com/karaage0703/xangios-factory/releases/download/v0.1.0/xangios-factory-v0.1.0.html
```

</details>

**[AI シェルを起動して会話する（Quick Start）](docs/quick-start.md)**

<details>
<summary>AI シェルのセットアップ用プロンプト</summary>

Codex や Claude Code など、この PC でコマンドを実行できる AI に、次の文をそのまま貼り付けてください。

```text
この PC で xangiOS の AI シェルを使えるようにしてください。
手元に xangiOS がなければ、https://github.com/karaage0703/xangios を新しいフォルダにダウンロードしてください。
Node.js 22 以上が使えるか確認し、インストールが必要なら先に私に聞いてください。
docs/quick-start.md を読み、Codex、Claude Code、muse.ai のどれを使うか私に聞いてください。
ログインが必要なら、私が自分で操作できるように手順を教えてください。
start.mjs のあるフォルダで、選んだサービスの起動コマンドを実行してください。
サーバーは動かしたまま、Open の後に表示された URL と停止方法を教えてください。
下書きをクラウドに送らないよう、入力前に IME の選び方を教えてから、最初の会話を案内してください。
```

</details>

<p>
  <img src="docs/images/xangios-cover.png" alt="青い×印のチップと、同じグラフを表示する2台の端末" width="640">
</p>

[設計思想](docs/design.md) · [レイヤー構成](#xangios-レイヤー構成) · [シェルの使い方](docs/usage.md) · [アプリ開発](docs/app-development.md) · [形式検証](docs/formal-verification.md) · [関連研究](docs/related-work.md)

## 自分自身を書き換える OS

専属 AI が使う人に合わせて [OS そのものを書き換える](docs/design.md#自分自身を書き換える-os)ようになれば、同じ機種でも、一人ひとり違う OS に育っていきます。

AI を有効にした[開発用シェル](docs/usage.md#自分の画面を書き換える)で「この画面を DOS 風にして」と頼むと、AI がシェルの設定を書き換えます。次のひと言は、もう DOS 風の画面で入力できます。気に入らなければ `/undo` で元に戻せます。

Docker 版では、入力を処理するプログラム自体も書き換えられます。

## xangiOS レイヤー構成

この[構成図](docs/design.md#xangios-レイヤー構成)には、将来の構想も含みます。現在は、開発用シェルと仮想マシン上での AI 推論を別々に試作しています。

```mermaid
---
config:
  theme: base
  themeVariables:
    fontFamily: '"Noto Sans CJK JP", "Hiragino Sans", sans-serif'
    fontSize: 14px
    primaryTextColor: '#172f4d'
  themeCSS: |
    .node rect { rx: 7px; ry: 7px; }
    .node foreignObject { overflow: visible; }
    .node p { padding: 0 2em; line-height: 1.3; }
    .option p { padding: 0 1em; }
    .node b { font-size: 16px; }
    .option b { font-size: 14px; }
  block:
    padding: 4
---
block-beta
  columns 3
  shell["<b>専属 AI（シェル）</b><br/>部品の再利用・アプリの生成・シェルの自己編集"]:3
  local["<b>xangiOS 上で推論</b><br/>SUBLEQ で実行"]
  remote["<b>別の PC で推論</b><br/>推論サーバーに接続"]
  cloud["<b>クラウドで推論</b><br/>外部 AI を利用"]
  apps["<b>アプリと UI</b><br/>チャット・電卓・三目並べ ／ キー入力・タッチ操作・画面描画"]:3
  lang["<b>AI ネイティブ言語</b><br/>xang（レジスタとラベル） ／ xan（3 桁の数字で表す命令）"]:3
  assemblers["<b>アセンブラ</b><br/>xang と xan の命令をそれぞれ SUBLEQ の命令列に展開"]:3
  verify["<b>形式検証</b><br/>開発 PC で Z3 と Lean 4 を使用 ／ 将来は実行前に端末で証明を検査"]:3
  bin["<b>機種共通の SUBLEQ バイナリ</b><br/>アプリ・共通の入出力処理・端末内での AI 推論に使う演算"]:3
  hw["<b>ハードウェアと SUBLEQ 実行器</b>　基板ごとの起動と入出力<br/>Arm64（Arduino UNO Q・DGX Spark の VM）／ RISC-V（M5Stack Tab5）"]:3

  classDef header fill:#132f52,stroke:#132f52,color:#ffffff
  classDef option fill:#eaf3ff,stroke:#eaf3ff,color:#154882
  classDef layer fill:#f3f6fa,stroke:#b9cadd,color:#183954
  classDef binary fill:#195ac5,stroke:#195ac5,color:#ffffff
  classDef base fill:#d9f3ef,stroke:#409485,color:#114f49
  class shell header
  class local,remote,cloud option
  class apps,lang,assemblers,verify layer
  class bin binary
  class hw base
```

## 一種類の命令で AI の推論を動かす

xangiOS の出発点は、引き算と条件分岐を組み合わせた **SUBLEQ** という一種類の命令です。AI が文章の続きを予測する計算も、この命令で書けます。

DGX Spark の仮想マシンで xangiOS の試作版を起動し、300 億パラメータの言語モデルを SUBLEQ で動かしました。「フランスの首都はどこ？カタカナの地名だけ答えて。」と入力すると、モデルは「パリ」と答えました。

[仮想マシンでの推論と単独起動の違い](docs/design.md#xangios-上で-ai-を動かす) · [SUBLEQ の推論コードを読む](tools/host/inference/README.md) · [開発 PC で推論を試す](tools/README.md#モデルを選んで-subleq-で推論する)

## 同じバイナリを異なる CPU で動かす

三目並べのバイナリを 1 バイトも変えずに、Arm64 と RISC-V（RV32I）のエミュレーターで動かしました。CPU ごとに SUBLEQ の実行器を用意することで、同じプログラムを使えます。

機器を替えても、同じアプリを同じファイルから開けることを目指しています。[共通プレイヤー](tools/player/README.md)では、命令列と素材をまとめた `.bin` を使います。画面の向きや入力装置の違いは、各機器が吸収します。

`node start.mjs muse --app demo.bin` で AI シェルを起動し、`/app` と入力するとアプリを開けます。途中で[シェルの AI に操作を任せる](tools/host/player/README.md#モデルに操作を渡す)こともできます。手動で遊ぶときは `muse` を省略できます。

将来的には、[独自 CPU](docs/hardware.md#独自-cpu-で同じバイナリを実行する条件)を作ることも考えています。

## AI ネイティブな言語 xang と xan

**[xang](tools/xang/README.md)** と **[xan](tools/xan/README.md)** は、AI がプログラムを書くために設計した言語です。どちらも、アセンブラがプログラムを SUBLEQ の命令列に変換します。

たとえば、メモリ上の 2 か所にある整数を足してみます。整数を 1 つ保存する場所を「セル」と呼びます。

| xang | xan | 動作 |
|---|---|---|
| `load r0 2`<br>`load r1 4`<br>`store 2 r0+r1` | `124` | セル 2 とセル 4 の値を足し、結果をセル 2 に書きます |

xang では 3 行で書く加算を、xan では `124` の 3 桁で表せます。`1` は加算、`2` と `4` はセルの番号です。AI モデルによっては、この 3 桁を 1 トークンで生成できます。

AI に[追加学習](docs/experiments.md#ai-に-xang-と-xan-の書き方を教える)させることで、xang や xan でコードを書く能力を高められます。

xang のアセンブラも xang で書いてあるので、[自分のソースコードを読み込んで自分自身を作り直せます](tools/README.md#xang-アセンブラの自己再構築)。

[開発 PC で試す手順](tools/README.md#制御プログラムと画面の確認)

## プロンプトからバイナリと証明を作る

AI がプログラムを作るたびに、生成したバイナリが仕様どおりに動くことを Lean 4 で証明するのが目標です。将来は [xangiOS が実行前にその証明を検査](docs/design.md#ai-が書いたプログラムを計算機で確かめる)します。

[形式検証入門](docs/formal-verification.md)では、電卓のプログラムを 1 バイトだけ書き換えます。`12 + 30` の「0」の端を押すと、なぜ `15` と表示されるのかを追います。

## ライセンス

xangiOS 本体には [MIT ライセンス](LICENSE) を適用します。Tab5 のビルドで使う [Espressif の液晶初期化データ](adapters/boards/tab5/NOTICE.md)には [Apache License 2.0](adapters/boards/tab5/LICENSE-esp.txt) が適用されます。

# xangiOS の設計

[English](design.en.md) · [使ってみる](usage.md) · [実行仕様](subleq-os.md) · [関連研究](related-work.md)

## 1 人 1 AI と 1 人 1 OS

同じ端末を二人に渡しても、使い続けるうちに、それぞれ違う OS に育っていきます。これが xangiOS の目指す姿です。

シェルの役割を担うのは専属 AI です。人が目的を伝えると、AI は手元にある部品を組み合わせ、足りない処理だけを書きます。繰り返し使う処理は端末に残すので、次にボタンを押したときは AI の返事を待たずに実行できます。

将来、個人版として公開するものは **AI のモデルとシステムプロンプトだけ** に絞りたいと考えています。機器の入出力やプログラムの実行は、共通の xangiOS が受け持ちます。どんな道具を作るかは、使う人と AI が決めます。

## xangiOS レイヤー構成

専属 AI の推論先は、xangiOS 上、別の PC、クラウドの 3 通りを想定しています。どの構成でも、AI が xang や xan で書いたプログラムは、それぞれのアセンブラが SUBLEQ の命令列に変換します。端末では、CPU ごとに用意した実行器がその命令列を実行します。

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

図は将来の構想を含みます。現在は、[仮想マシンでの SUBLEQ 推論と開発用シェル](#xangios-上で-ai-を動かす)を別々に試作しています。今後は、[端末で証明を検査する](#ai-が書いたプログラムを計算機で確かめる)ことと、[FPGA 上の独自 CPU で SUBLEQ を直接実行する](hardware.md#独自-cpu-で同じバイナリを実行する条件)ことを目指します。

## 自分自身を書き換える OS

> この画面を DOS 風にして。

[開発用シェル](usage.md)でこう頼むと、通常版では外観の設定を、Docker 版では[配色と画面の形式を決める xang](../tools/host/shell/os/display/d_theme.xang) を AI が書き換えます。新しい版が起動すれば、次のひと言はもうその画面で入力できます。気に入らなければ、`/undo` で一つ前の版に戻せます。

画面の配色だけでなく、入力にどう応じるかを決めるプログラムも変更できます。Docker 版では AI が既存のファイルを 1 本選びます。シェルが現在のソースを渡すと、AI は変更後の xang を全文返します。シェルはそのファイルを SUBLEQ に変換し、別の環境で起動して、文字入力と `/undo` の判定を検査します。失敗したときは元の版を保ちます。

## xangiOS 上で AI を動かす

DGX Spark で Linux の仮想化機能（KVM）を使い、仮想マシンの中で xangiOS を起動しました。この環境で、300 億パラメータの言語モデルの推論を SUBLEQ で実行しました。仮想マシンの中に Linux は入っていません。GPU を使う構成では、xangiOS が並列に実行する部分を指定し、ホスト側の実行器が GPU に処理を渡します。

開発用シェルは別の試作です。クラウドで推論する構成に加え、DGX Spark の Linux 上でシェルと推論サーバーを動かし、1 台で会話できることも確認しました。このシェルから xangiOS 上の SUBLEQ 推論を呼び出す仕組みは、今後の課題です。

次の目標は、Linux を介さずに[端末](hardware.md)のファームウェアから直接 xangiOS を起動することです。[単独起動の試験](subleq-os.md#単独起動の合格条件)では、開発 PC をつながずに、入力、推論、実行、記録、出力をすべて端末内で行えるかを確かめます。

## AI のために計算機を作り直す

AI にとって書きやすい命令と、計算機にとって実行しやすい命令は同じでしょうか。

まず、引き算と条件分岐を組み合わせた **SUBLEQ** 一種類でプログラムを動かします。実行器を固定すれば、AI が書く言語を変えたときに、生成するプログラムの長さや正答率がどう変わるかを比べられます。

### AI ネイティブな言語 xang と xan

- [xang](../tools/xang/README.md) では、レジスタとラベルを使って処理を書きます。画面を描くプログラムから、xang を SUBLEQ に変換するアセンブラまで書けます。
- [xan](../tools/xan/README.md) では、よく使う操作を 3 桁にまとめています。例えば `124` でセル 4 の値をセル 2 に足せます。これを SUBLEQ に変換するのが、[xang で書いたアセンブラ](../tools/xan/pack.xang)です。

AI 自身にも、新しい命令の組み合わせを探索させたいと考えています。短く書けても、間違いが増えれば修正に時間がかかります。そこで、[命令を選ぶ基準](experiments.md)には、正しさの検査や実行にかかるコストも含めます。

## AI が書いたプログラムを計算機で確かめる

「セル 4 の値をセル 2 に足す」と頼んだところ、AI が `124` を `125` と書き違えたとします。どちらも命令の形式は正しいのですが、足す値の読み出し先が変わります。セル 2、4、5 の値が順に 2、3、1 なら、期待する答えは 5 ですが、実行結果は 3 です。

こうした間違いを見つけるため、**実際に実行する SUBLEQ の命令列が、依頼をもとに決めた仕様を満たすか**を調べます。

**現在**、開発 PC では、[電卓の計算](formal-verification.md)や [xan の実験](experiments.md#xan-をどう評価するか)で Z3 を使って反例を探しています。[実行器そのもの](../formal/executor/README.md)の検証には Z3 と Lean 4 を使います。

**将来**は、AI がアプリを作るたびに、そのバイナリが仕様を満たすことを Lean 4 で証明する仕組みを目指しています。実行前に証明を検査するのは端末です。証明の対象が、実際に動かす命令列と最初に決めた仕様に一致することも確かめます。

```mermaid
flowchart TD
    user["使う人"] -->|目的| ai["専属 AI"]
    ai -->|xang または xan| assembler["アセンブラ"]
    assembler --> binary["SUBLEQ バイナリ"]
    ai --> spec["入力条件と期待する結果"]
    spec --> proof["AI が証明を書く"]
    binary --> proof
    spec --> check["端末が証明を検査する"]
    binary --> check
    proof -->|Lean 4 の証明| check
    check -->|不合格| ai
    check -->|合格| app["仕様・バイナリ・証明を保存"]
    app -->|入力条件を満たすとき| cpu["SUBLEQ 実行器 または 独自 CPU"]
```

人と AI は、答えが分かれる具体例で仕様を確かめます。例えば加算なら、和が扱える整数の範囲を超えたときにどうするかも決めます。証明が保証できるのは、仕様に書いた範囲までです。仕様やバイナリを変えたら、改めて検査します。

## AI や機器を替えても道具を使い続ける

道具を作った AI が手元になくても、端末に残したバイナリは動きます。別の AI に改良を頼むときには、仕様と具体例がこれまでの振る舞いを引き継ぐ手がかりになります。

[三目並べ](../adapters/README.md#バイナリだけで組む版)では、同じバイナリに同じ手を入力し、Arm64 と RISC-V のエミュレーターで盤面と勝敗が一致することを確かめました。CPU ごとに実行器を、基板ごとに起動と入出力の処理を用意しています。

次は、SUBLEQ を直接実行する[独自 CPU](hardware.md#独自-cpu-で同じバイナリを実行する条件)でも、同じバイナリで同じ結果が得られるかを試したいと考えています。

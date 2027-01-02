# xangiOS のアプリ開発

[English](app-development.en.md) · [設計思想](design.md) · [共通プレイヤーのビルド手順](../tools/host/player/README.md#アプリを作る) · [形式検証入門](formal-verification.md)

複数のプログラムや画像、音声をまとめて配布するアプリの例として、[xangiOS Factory](https://github.com/karaage0703/xangios-factory) をおすすめします。島に設備を建て、材料を加工して船を進水させるゲームです。まず建設費の支払いを例に、仕様から実際に配布するファイルまでを追ってみましょう。

小さなアプリを試すだけなら、[港の作例を開く](usage.md#外部のミニアプリを開く)ところから始められます。

## 守りたい振る舞いを決める

養鶏場には木材 3 個と石材 1 個が必要です。不足した建材は 1 個につき硬貨 1 枚で買えます。木材 1 個、石材 0 個の状態で空き地に建てるとき、硬貨の枚数で結果が変わります。

| 手持ちの硬貨 | 建設後の状態 |
| --- | --- |
| 3 枚 | 養鶏場が建ち、硬貨も建材も残らない |
| 2 枚 | 空き地のままで、木材 1 個と硬貨 2 枚が残る |

`spec/README.md` にこの例と「不足分を払えないときは何も消費しない」というルールを書きます。`formal/properties.py` の `construction` では、手持ちの数量を変数にして、支払い後の硬貨、木材、石材と建設の成否を表します。実装を作り直すときも、この条件を引き継ぎます。

## 推奨するファイル構成

```text
factory/
├── spec/                  目的とルール、具体例
├── formal/                実装が変わっても引き継ぐ検証条件
├── test/                  再生する操作と期待値
├── assets/                画像や音声、表示する文字
├── player.json            画面の寸法と構成ファイルの場所
├── generated/
│   ├── xang/
│   │   ├── factory.xapp   入口と部品の一覧
│   │   ├── factory.xang   起動時に呼ぶプログラム
│   │   └── build.xang     建設を処理する部品
│   └── verification/
│       ├── bindings.py    仕様と部品や RAM の対応付け
│       ├── regression.py  この実装の分割と改変を試すテスト
│       └── result.json    検査した版と判定の記録
└── dist/
    └── factory.bin        配布するアプリ
```

AI が生成した xang をアセンブラの入力にします。同じ仕様から毎回同じ実装ができるとは限らないので、当面は検査した `.xapp` と `.xang` も Git に残します。共通プレイヤーのビルドでは `.xapp` の各部品に xang を使います。

Factory では `player.json` の `bundle` に `generated/xang/factory.xapp` を指定します。そのファイルの `entry` は同じディレクトリの `factory.xang` を指し、`modules` に他の部品を並べます。新しいアプリを作るときは[最小の構成例](../tools/host/player/README.md#アプリを作る)を参照してください。

## 配布するファイルを検査する

[ビルド環境](../tools/host/player/README.md#アプリを作る)を用意し、xangiOS と同じ階層に Factory の検証用ファイルを含む版を `factory` という名前で置きます。共通検証エンジンはアプリの `formal/properties.py` と `generated/verification/bindings.py` を Python として実行します。両方の内容を確認し、信頼できるコードだけを使ってください。xangiOS のルートから始めます。

```sh
export XOS="$(pwd)"
cd ../factory
mkdir -p dist
node "$XOS/tools/host/player/build.mjs" . dist/factory.bin
node "$XOS/start.mjs" --check --app "$PWD/dist/factory.bin"
uv run "$XOS/tools/host/verify_app/check.py" dist/factory.bin
```

`--check` は起動と最初の描画を確認します。[共通検証エンジン](../tools/host/verify_app/check.py)は、アプリのルートで `player.json` から部品一覧をたどり、配布ファイルの SUBLEQ 命令列に対して Z3 で反例を探します。硬貨が RAM の 65 番にあることや、建設をどの部品が担当するかは Factory 側の `bindings.py` に書きます。建設から進水までの操作は次のリプレイで確認できます。

```sh
node "$XOS/tools/host/player/replay.mjs" dist/factory.bin test/sail.txt --summary
```

## 検証条件を実装に対応付ける

- `formal/properties.py` の `cases()` は、各ケースに固有の名前 `name`、前提のリスト `assumptions`、アプリが決めた入力と期待値を返します。
- `bindings.py` の `prepare(data, modules)` は展開したバイナリと部品名から番号への辞書を受け取り、初期値などを準備します。不要なら `None` を返せます。
- `bind(case, init, modules)` は、拡張子を除いた部品名の列、入力 RAM、追加の前提、期待する RAM を順に返します。`init` は `prepare` の戻り値です。RAM は番地と値の辞書です。読み出す値は入力か先行する書き込みで与えます。

例えば建設を費用の取得、不足分の計算、支払いと配置に分けたら、部品名に `("build", "shortfall", "settle")` を指定します。検査では途中で終了したり別の部品に進んだりする経路も反例になります。Factory では `uv run generated/verification/regression.py` で一時コピーを分割し、元の検証条件で試せます。

[記号実行](../tools/host/verify_app/subleq.py)は XAZ3 と XAZ4 の中の XSQT を読み、指定した区間を調べます。プレイヤーは入口の部品 0 を含めて 1 回の処理で最大 32 回、部品を実行します。同じ部品を繰り返す場合も毎回数えます。途中から検査する場合は、先に入口を通るため、指定できるのは最大 31 回分です。

32 回目は、検証条件を満たすどの経路でも次の部品を示す `RAM[576]` が 0（終了）になる必要があります。例えば `dispatch limit=32 next=7` は、32 回目の後に部品 7 を呼ぼうとしたことを示します。上限に余裕があれば、検査区間の末尾から別の部品に進めます。

各部品の入口でレジスタと RAM の 576〜579 番を初期化します。部品ごとに最大 512 回の制御プログラム呼び出しを許し、区間全体で通常入力 1 回分の命令とコピーの上限を使います。未対応の命令や上限超過は検査失敗です。

区間内の分岐は調べますが、途中で呼ぶ部品の列はケースごとに固定です。呼び出し元が常に前提を満たすか、実際のイベントで区間に入るまでにどれだけ実行予算が残るかは証明しません。条件の翻訳や対応付け、追加の前提によって調べたい入力が抜けていないかを人が確認します。

## 実装を作り直したとき

現在のビルダーとプレイヤーは XAZ4 を使います。保存した報告が XAZ3 用の場合、XAZ4 で作り直した Factory が同じ検証条件を満たしても `--check-result` で不一致になります。まずオプションなしで検査し、結果を確認してから報告を更新してください。

1. 仕様と検証条件を読み、部品やメモリの配置が変わったら `bindings.py` を見直します。
2. 新しいバイナリで検証とリプレイを実行します。`uv run "$XOS/tools/host/verify_app/check.py" dist/factory.bin --check-result` で、保存済みの報告と今回の結果を照合できます。
3. 新しい版の検査結果を残すときは `--check-result` を `--write-result` に替えます。検査が成功すると `result.json` を更新します。

報告には仕様、検証条件、対応付け、実行バイナリなどの SHA-256 と、検査の範囲や判定を記録します。画像の変更だけでもバイナリが変われば、以前の報告とは一致しません。将来は [Lean 4 の証明をバイナリと一緒に配布して端末で検査する](design.md#ai-が書いたプログラムを計算機で確かめる)ことを目指しています。現在の報告だけではこの証明を代用できません。

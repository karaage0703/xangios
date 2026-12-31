# xangiOS のサンプル

[English](README.en.md) · [開発用シェル](../tools/README.md#起動する)

電卓とゲーム 3 本を試せます。標準版はこのディレクトリがなくても起動できます。作業管理は独立した検証用の実験に移しました。

## 開発用シェルで試す

リポジトリ直下で、[起動手順](../tools/README.md#起動する)のビルド部分を次の 2 行に置き換えます。標準版と別の出力先を使います。

```sh
lab=$(mktemp -d)
sh tools/host/shell/build.sh "$lab" --samples
```

起動後に `/panel` でメニューを開きます。コマンドから直接操作することもできます。

| アプリ | 最初の操作 | 試し方 |
|---|---|---|
| 電卓 | `/calc 80-12+3` | 結果は 71 です。`/monitor` の `05:71` はセル 5 に表示値が入っていることを示します |
| LIGHTS | `/lights` | `/move 5` で中央と上下左右の明かりが反転します。全部消せばクリアです |
| LINES | `/lines` | `/move 1` のように 1、4、2、5、3 の順で打つと X が勝ちます |
| RISE | `/rise` | 次の数字が大きいと予想したら `/high`、小さければ `/low` を入力します |

`/reset` は現在のアプリを初期化し、`/home` はホームに戻ります。保存済みの版は当時の構成を保ちます。新しいビルドを開くときは URL に `?factory=1` を付けます。

## 機器別のサンプル

- [Tab5 液晶版](../tools/README.md#tab5-の液晶版)は 4 本をメニューから選べます。`--games-only` なら電卓を省きます。
- [Tab5 の ESP-IDF 版](../adapters/boards/tab5/README.md#pocket-arcade)は `-D XOS_ARCADE=ON` でゲーム 3 本を組み込みます。
- [三目並べ単体](../tools/README.md#バイナリだけで組む版)は Tab5 と UNO Q で同じゲームと入出力のバイナリを使います。

## 生成元と検査

[共通バイナリ](apps/)のうち [calc.bin](apps/calc.bin) は Muse が生成し、[Z3 の検査](../tools/prove_calc.py)に合格したものです。入力と表示は [calc_ui.py](../tools/calc_ui.py)、ゲームは [arcade.py](../tools/arcade.py) が生成します。シェルではビルド時にこれらを編集用ディスクの `apps/` にコピーします。

[検査環境](../tools/README.md#共通の検査)を用意し、リポジトリ直下で `sh samples/check.sh` を実行します。基板への書き込みや AI モデルの再実行は不要です。

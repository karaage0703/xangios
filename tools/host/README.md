# 開発 PC 専用のデバッグ手順

[開発用シェル](shell/README.md)は、xang の編集と復旧を試す環境です。起動方法は[開発ガイド](../README.md#起動する)を参照してください。電卓とゲームは [`--samples` 指定時](../../samples/README.md)だけ有効になります。

[SUBLEQ 推論の仕組み](inference/README.md)では、モデルの計算を命令列に変換する手順と、CPU や GPU で実行する方法を説明します。

[参照実行](reference.py)、[CPU エミュレーター](emulate.py)、[QEMU](qemu.py)を使った比較は開発 PC 上で行います。これらの Python モジュールを実機にインストールする必要はありません。

## 開発 PC の Arm64 で直接実行する

[Native](native.py) は Python から [Arm64 の実行ループ](../../adapters/arch/arm64/loop.bin)を呼び出す開発用のツールです。CPU はこのループの機械語を実行し、ループが SUBLEQ の命令を読み取って処理します。[Tab5 の液晶版](../../adapters/boards/tab5/README.md#12-本の-subleq-と機械語の分担)では基板上の RV32I の実行器が同じ役割を担います。基板の起動や動作に Python や `Native` は必要ありません。

Apple Silicon の Mac または Linux aarch64 で、Arm64 版の Python 3.10 以降（64 ビット、リトルエンディアン）、`uv`、`clang` または `cc` を用意します。Unicorn は不要です。信頼できるリポジトリの直下で次を実行すると、SUBLEQ の 1 命令でセル 1 の値からセル 0 の値を引き、`5 - 2 = 3` と表示します。

```sh
uv run python - <<'PY'
from struct import pack, unpack
from tools.host.native import Native

program = pack("<I3H", 1, 0, 1, 1)
cells = pack("<2i", 2, 5) + bytes(88)
result = Native(program).execute(cells)
values = unpack("<24i", result)
assert values == (2, 3) + (0,) * 22
print("5 - 2 =", values[1])
PY
```

初回に [run.S](../../adapters/arch/arm64/run.S) とそこから読み込む `loop.bin` を一時ディレクトリで動的ライブラリにします。読み込み後にファイルを削除し、同じプロセスで関数を再利用します。

入力はどちらも `bytes` です。初期化時に [program_table.body](../program_table.py) が命令数付きの命令列 1 本（旧 4 KiB のゼロ埋め形式も可）の全命令を検査します。`execute` は符号付き 32 ビット整数 24 個（リトルエンディアン、96 バイト）のコピーで実行し、成功時だけ全セルを `bytes` で返します。不正な入力や減算のあふれは `ValueError` となり、途中の変更は残りません。非対応環境では `NotImplementedError` になります。

## 外部アプリの読み込み

画面を持つ SUBLEQ を試すには `uv run --with unicorn==2.1.4 python -m tools.host.personal ../calc --panel --open` を使います。フォルダー名が保存IDになります。読み込むのは `program.bin` と画像の `panel.bin` です。アプリ側の HTML や JS は実行しません。セル19〜21に90×160の座標とイベント番号（−1 タップ、0 初期再描画、1〜0x10ffff 文字）を入力します。出力セル3、4、13〜17 の矩形番号を順に転送します。0 の場合は転送しません。保存は端末の検査用で、プログラムか画像が変わったら別の保存先を使います。

[Mac での起動手順](../README.md#mac-で外部アプリを試す)にあるとおり、`--panel` は省略できます。保存IDは `[a-z0-9][a-z0-9._-]{0,95}` に限ります。アプリの manifest、HTML、JS、スタイルシートは読み込みません。開発用モニターは同梱した [panel/](panel/) を使います。

`GET /api/state` で24セル、版番号、画面を復元する矩形番号の列 `tiles` を受け取ります。`POST /api/key` の入力例は `{"action":[15,111,-1],"revision":"直前の版番号"}` です。版違いは HTTP 409 で拒否します。

入力のたびに SUBLEQ が返す7個の番号をすべて検査します。0 はそのまま飛ばし、1〜256 は `panel.bin` の矩形を指します。番号が範囲外、幅や高さが0、矩形が画面外、画素が画像データの範囲外のいずれかなら、HTTP 500 を返し、24セル、画面、版番号を更新しません。再読込すると直前の状態に戻ります。

各矩形は常に同じ場所を不透明な画像で塗り直します。同じ番号を複数回描いた場合、最後の1回だけ残せば重なりも再現できます。例えば 1、2、1 と描いたら `tiles` は `[2,1]` になります。各番号から1を引いて1バイトで記録するため、保存ファイルの増分は最大256バイトです。画面を開き直したときだけ `tiles` を順に描き、入力は再実行しません。

保存先は `~/.xangios/<id>.state` です。CPUの切り替え時は同じファイルを使います。旧形式からは最後の7個の出力で描ける部分だけを復元し、次の入力に成功したときに描画順も保存します。破損やプログラム・画像の不一致では上書きを拒否します。別の保存先を使う場合は `--state-dir` を渡します。

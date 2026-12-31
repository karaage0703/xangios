# DGX Spark で xangiOS を起動して推論する

DGX Spark の Arm64 CPU で開発用の仮想マシンを起動します。ボードの Linux を残し、KVM の中で [xangiOS の起動処理](../../arch/table.c) と [SUBLEQ の命令表](../../arch/banked.h) を実行します。ゲストには Linux、Python、CUDA を組み込みません。既定では CPU だけで実行します。`--cuda` を指定してビルドすると、並列区間の SUBLEQ をホスト経由で GPU 上でも実行できます。ファームウェアへの書き込みやホストの再起動は不要です。

この文書の 30B の測定値は、標準の起動検査に移行する前の開発版で得た参考値です。現在のビルドを重みなしで検査するには、[起動と検査](#起動と検査)を参照してください。

## 30B モデルで試す

リポジトリ直下から実行します。Linux AArch64、GCC と OpenMP、binutils、uv、Python 3.10 以上、読み書き可能な `/dev/kvm` が必要です。KVM API 12、読み取り専用のメモリ領域と immediate exit を使います。利用権限のある Muse Glimmer 1.5 30B のローカル BF16 スナップショットを `SNAPSHOT` に指定します。重みやトークナイザーは同梱しません。

```sh
image="$PWD/spark-image"
uv run --with tokenizers==0.23.3 python -B -m tools.host.inference.pack \
    "${SNAPSHOT:?select your local snapshot}" --spark --out "$image"
printf '東京' | XOS_CPUS=1 TRACE=1 "$image/spark" "$image" encode 1 auto muse_glimmer
printf '東京' | XOS_CPUS=16 TRACE=1 "$image/spark" "$image" text 1 auto muse_glimmer
printf '<|begin_of_text|>' | XOS_CPUS=16 "$image/spark" "$image" text 3 auto muse_glimmer
```

出力先には新しいディレクトリを指定します。重みは元ファイルを読み取り専用で参照するため、元ファイルを移動したり書き換えたりしないでください。起動用の `xos.bin`、命令表・配線・定数を収めた `program.xsi`、`spark` を同じディレクトリに置きます。信頼できる生成物だけを使います。付属の `cpu` は [開発 PC 上の実行器](../../../tools/README.md#モデルを選んで-subleq-で推論する)です。同じイメージを使って結果を照合できます。

- 上の例の実測結果は順に `76577`、`大学`、`# 201` でした。短い入力と生成数 1 から始めてください。固定小数点で計算した結果です。精度や長文での実用的な速度は保証しません。
- `text COUNT LIMIT MODEL` の COUNT は生成数です。LIMIT に `auto` を指定すると、入力と生成数から必要な位置数を決めます。処理できる位置数は、モデルの設定上限、実メモリ、制限時間によって制限されます。入力を毎回渡し直してください。1 要求ごとにゲストを起動し、終了時に履歴と作業領域を破棄します。
- CPU 版では `XOS_CPUS` に 1〜20 を指定できます。既定値はオンライン CPU 数と 16 の小さい方です。`XOS_TIMEOUT` で起動ごとの制限時間を 1〜86400 秒の範囲で指定できます。既定値は 1800 秒です。`XOS_WATCHDOG` は各実行レーンの 1 回の呼び出しで実行できるブロック数です。処理が停止した場合や検査に失敗した場合は出力を返しません。
- 起動用に 1 GiB とバンク用に 64 GiB のゲストアドレス空間を予約し、使うページだけを割り当てます。読み取り専用領域に命令表と最大 128 分割の重みを別に割り当てます。30B の重みだけで約 60 GB あります。事前に空きメモリを確認してください。

## GPU でも同じ命令表を使う

DGX Spark の GB10、CUDA Toolkit 13.0 で検査しました。ビルドには `nvcc` が必要です。実行には [CPU と GPU でページテーブルを共有できる環境](https://docs.nvidia.com/cuda/cuda-programming-guide/02-basics/understanding-memory.html)を使います。起動時に対応状況を検査します。機器が対応していない場合や実行中にエラーが発生した場合は処理を止めます。

```sh
image="$PWD/spark-cuda"
uv run --with tokenizers==0.23.3 python -B -m tools.host.inference.pack \
    "${SNAPSHOT:?select your local snapshot}" --spark --cuda --out "$image"
printf '東京' | XOS_CPUS=1 TRACE=1 "$image/spark-gpu" "$image" text 1 auto muse_glimmer
printf '<|begin_of_text|>' | XOS_CPUS=1 "$image/spark-gpu" "$image" text 3 auto muse_glimmer
```

- `spark-gpu` は KVM の仮想 CPU を 1 個使います。xangiOS が入力を処理して並列区間を指定します。[ホスト側の処理](../../../tools/host/spark/device.c)が [CUDA 実行器](../../../tools/host/inference/gpu.cu)を呼び、全レーンの完了を待ちます。通常の実行ループでは、GPU の各レーンが符号付き 32 ビットの減算、桁あふれ検査、分岐とバンク入出力を行います。高速版は[命令列と配線を照合](../../../tools/host/inference/README.md#gpu-でまとめて実行する条件)し、条件を満たす区間では複数の演算をまとめます。実行器はモデル用の行列演算ライブラリや外部サーバーを呼びません。
- `XOS_GPU_LANES` に指定できる範囲は 1〜65536 で、既定値は 20480 です。1 レーンのレジスタは最大 256 個です。命令表を作り直さずにレーン数と生成数を変更できます。`TRACE=1` で並列区間の呼び出し回数を確認できます。
- 重みファイルを GPU が直接参照する試験で、途中の積和や最終スコアが変動しました。GPU 版は並列区間が使う重みをホストが作業領域にコピーしてから実行します。30B では最大約 2.7 GB の領域を再利用します。ファイルの読み出しとコピー時間を含めて測ります。
- 同じディレクトリの `spark` でゲストの CPU 版、`cpu` と `gpu` で開発 PC 上の直接実行を試せます。開発 PC 用だけを作る場合は `--cuda` を指定し、`--spark` を省きます。`--interpret` は GPU 側の命令展開も無効にします。
- 実機の GPU 検査を有効にするには、リポジトリ直下で `XOS_TEST_CUDA=1 uv run python -B -m unittest tests.test_cuda_lanes tests.test_inference_predecode tests.test_inference_group_gpu tests.test_inference_history -v` を実行します。Arm64 で KVM を利用できる場合はゲストからの呼び出しと時間切れも検査します。

従来の実行器で「東京」から「大学」を生成したとき、同じ命令表で CPU 版（16 仮想 CPU）は 35.108 秒、GPU 版は 3 回で 18.569 秒、16.579 秒、18.933 秒でした。GPU の読み出しを 8 組ずつ先行させ、CPU の長い命令列を展開した後の実行時間は 10.482 秒と 10.298 秒でした。起動から終了までを測りました。最終 Q16 スコアはすべて 7958682 でした。開発 PC 版で並列区間ごとに CPU と GPU の作業領域の先頭 605 万セルを比較し、全 2296 回で一致しました。

開始トークンから 3 トークンを生成したときは GPU 版で 61.047 秒から 19.669 秒に短縮しました。CPU 版と GPU 版で出力 `# 201` と最終 Q16 スコア 8237344 が一致しました。いずれも同一の `program.xsi` で比較しました。実行器は命令列や配線の一致を確認してから展開したコードを使います。各減算のオーバーフロー、番地、残りの実行回数を検査します。

## 入力のまとめ処理と生成の終了

Muse のテキスト推論用イメージを作るとき、入力を何位置ずつ各層に渡すかを指定できます。下の例は Muse Glimmer 1.5 30B のローカルな `tokenizer.json` で `<|eot|>` が ID 200008 の場合を想定しています。実際に使うモデルの終了 ID を確認します。入力テンプレートの自動挿入はありません。

```sh
image="$PWD/spark-batched"
uv run --with tokenizers==0.23.3 python -B -m tools.host.inference.pack \
    "${SNAPSHOT:?select your local snapshot}" --spark --cuda \
    --prefill-batch 32 --text-stop 200008 --out "$image"
q='<|start|>user<|message|>日本の首都はどこ？地名だけ答えて。<|eot|><|start|>assistant to=user<|message|>'
time printf '%s' "$q" | OMP_WAIT_POLICY=PASSIVE TRACE=1 "$image/spark-gpu" "$image" text 8 auto muse_glimmer
```

- `--prefill-batch` には、層間で一時的に保持する位置数を 1～1024 の範囲で指定します。既定値は 1 です。入力長や生成数は要求ごとに変えられます。各層は過去から順に処理し、入力がグループをまたぐ場合も KV キャッシュを維持します。各層の境界を定義していないモデルでは 1 を使います。
- 2 以上では履歴の走査をヘッドごとにまとめます。通常は 8 以上で 8 位置分の MLP を連続して実行できるように組み立てます。対応する 30B の場合、参照表だけで 8 × 19968 × 256 セル（156 MiB）を使います。生成中は直前の出力に依存するので 1 位置ずつ処理します。
- GPU 版のホストは、4 MiB 以上の重みを最大 6 スレッドで分担してコピーします。上の例では OpenMP の待機中に CPU をほかの処理に譲ります。並列区間の実行中に次の重みを先読みすることがあります。`TRACE=1` の `read-ahead copies` はコピーの回数、`history scans` は履歴の走査回数、`groups` は複数位置の積和をまとめた回数です。`retries` は圧縮した表の使用条件を満たさず、各行を通常の方法で実行した回数です。
- 層を渡る隠れ状態を SUBLEQ で退避・復元します。GPU は既存の作業領域内で読み取り専用の重みだけを再利用します。要求ごとに新しいゲストを起動し、前回の回答や KV キャッシュを引き継ぎません。
- `--text-stop` は単一のテキストモデルで有効です。生成した ID を SUBLEQ で比較し、一致したらその ID を含めずに復号します。入力中の同じ ID では終了しません。省略時と `ids` モードでは従来どおり指定数を生成します。要求した上限まで生成できるコンテキスト長を確保します。
- `TRACE=1` では終了理由、返却トークン数、最後の予測の Q16 スコアを標準エラーに記録します。終了 ID で止まったときは、その ID のスコアになります。

この例の入力は 20 トークンでした。終了判定付きで、入力を 1 位置ずつ処理した実行は 253.215 秒、32 位置までまとめた実行は 143.098 秒でした。どちらも「東京」で終了し、最後のスコアは 9117133 でした。各条件で 1 回ずつ計測しました。ファイルキャッシュの状態や他の処理の負荷は異なります。長文での対話速度は確認していません。

### 16 位置の重み読み出しをまとめる

Muse Glimmer 1.5 30B のテキスト推論で同じモデルに続けて質問する場合は、次の手順で新しいイメージを作ります。実行には下の「重みを保持して続けて質問する」の Python の例を使います。

```sh
image="$PWD/spark-compact"
uv run --with tokenizers==0.23.3 python -B -m tools.host.inference.pack \
    "${SNAPSHOT:?select your local snapshot}" --spark --cuda \
    --prefill-batch 32 --compact-prefill --text-stop 200008 --out "$image"
export XOS_CPUS=1 XOS_PIN_MIB=12288
```

- `--compact-prefill` には事前展開、`--spark --cuda`、16 以上の `--prefill-batch` と対応するテキストモデル 1 個が必要です。省略すれば MLP をまとめる幅は従来どおり最大 8 位置です。16 は独立した積和をまとめる幅で、入力長や生成長の上限には影響しません。

- 先頭から 1,024 位置以内で、KV の折り返しがない場合は、4 位置から履歴をまとめて走査します。中間層では Q と K の正規化に投影先のバンクを使い、実在する位置の K と V だけを履歴に書き込みます。正規化と残差の処理をまとめる際は、[実行器](../../../tools/host/inference/bridge.cuh)が生成時の命令と入出力の配線を照合します。
- `XOS_PIN_MIB` は常駐する重みのうち CUDA の固定メモリに置く分の上限（0～39000 MiB、既定 0）です。長い行を持つ行列や語彙表を優先します。固定中は OS がこの領域を回収できません。空き容量に余裕のある環境で使い、確保できない場合は値を下げるか、環境変数を外して再起動します。実際の使用量は `TRACE=1` の `CUDA host allocation bytes` で確認できます。
- 2 問の再現試験では下の例の `"text", "16"` を `"text", "800"` に変更します。予測した終了 ID は返却しません。「東京、パリ」と「パリ」を生成したときの終了 ID の Q16 スコアは、それぞれ 9095367 と 7339463 でした。起動から `XSR1` までの準備時間と、質問送信から回答全文の受信までを別々に記録します。試験後は `unset XOS_CPUS XOS_PIN_MIB` で設定を戻せます。

### 並列に実行する範囲

- 入力をまとめる構成では、履歴を参照する際の回転と重み付き更新の処理を、[リンカー](../../../tools/inference/fusion.py)がそれぞれ 1 回の並列実行にまとめます。入力と出力の番地、係数の選択、初期値を照合し、途中に分岐先や層の境界がある場合は元の処理を残します。各レーンは SUBLEQ で行と列を求め、途中のセルも書き込みます。
- 正規化の平方和は 16 要素ずつ計算します。上位と下位を別々に保持し、下位が 2 の 29 乗に達するたびに繰り上げます。端数の合計も最後の上位セルに反映します。6,656 要素の場合、416 組の部分和に通常は 832 セルを使います。Muse の投影後の正規化では 1 組 3 セル、計 1,248 セルを使い、各組の中でも桁上げします。
- GPU で命令列と配線が一致し、行数が 32 の倍数かつ 8,192 以下のとき、[実行器](../../../tools/host/inference/sections.cuh)が各行の列を 8 区間に分けます。各区間ではすべての減算を順に実行し、64 ビットで途中の最小値と最大値を記録します。前の区間までの合計を加味して符号付き 32 ビットの範囲を検査します。途中であふれて最後に範囲内へ戻る場合も拒否します。

### 複数トークンを最後まで生成して比べる

同じバッチ版イメージを使い、次のコマンドを Bash で実行します。組み立て後、毎回ゲストを起動して、質問の符号化から終了 ID の検出、復号とゲストの終了までを測ります。推論プロセスには質問だけを渡します。正解の照合はプロセスの終了後に行います。

```bash
(
    set -eu
    trial=$(mktemp -d)
    echo "$trial"
    q='<|start|>user<|message|>日本とフランスの首都を順に「、」で区切って。地名だけ答えて。<|eot|><|start|>assistant to=user<|message|>'
    time printf '%s' "$q" | XOS_CPUS=1 XOS_TIMEOUT=1200 TRACE=1 \
        "$image/spark-gpu" "$image" text 16 auto muse_glimmer \
        >"$trial/answer" 2>"$trial/trace"
    cat "$trial/trace"
    printf '東京、パリ' | cmp - "$trial/answer"
    grep -Fx 'text tokens 4, limit 16, stop token' "$trial/trace"
    grep -Fx 'last raw Q16 score 9095367' "$trial/trace"
    grep -F 'xangiOS core and XSQT completed' "$trial/trace"
)
```

この例の ID とスコアは同じ重みとトークナイザーで実行器を検査するための値です。複数回測る場合は実行順を入れ替えます。出力上限に達した試行や、起動に失敗した試行は成功に含めません。プロンプトや量子化の異なる常駐サービスとの比較は、利用者が回答を待つ時間の参考値として扱います。

同じ質問で `39c1616` は 218.127 秒、各層の参照表の共有、GPU 上の重みの並べ替え、要素ごとの並列化、桁上げ処理の展開を加えた `5130464` は 92.408 秒でした。表の並列生成、語彙表の 1 行読み取り、転送済みの重みと履歴の再利用を加えると 74.283 秒でした。いずれも上の 4 トークンと終了 ID、最終スコアを確認しました。ファイルキャッシュや負荷の違いを含む各 1 回の測定なので、短縮率は一定ではありません。

履歴参照の並列区間をまとめ、列と平方和を分けた版は 61.908 秒でした。`TRACE=1` の並列区間の呼び出し回数は 325,846 回から 164,115 回に減りました。コピーした重みは引き続き約 265 GB で、起動中の別の推論サーバーの処理や回答は使っていません。別の試験では 2 位置の入力を使い、開発 PC 版の全 5,315 区間で作業領域の先頭 605 万セルと平方和の 832 セルを CPU と GPU で照合しました。

入力と出力の ID を調べる場合は、上の例の `q` を使って次を実行します。`ids` は指定数を生成するので、終了 ID も出力に含まれます。`5130464` での確認時は 240.891 秒かかり、プロセスのストレージ読み取り量が 11 GB を超えました。実行時間には大きなばらつきがあります。

```bash
(
    set -eu
    q='<|start|>user<|message|>日本とフランスの首都を順に「、」で区切って。地名だけ答えて。<|eot|><|start|>assistant to=user<|message|>'
    ids=$(printf '%s' "$q" | "$image/spark-gpu" "$image" encode 1 auto muse_glimmer)
    time printf '%s' "$ids" | XOS_CPUS=1 TRACE=1 "$image/spark-gpu" "$image" ids 5 auto muse_glimmer
)
```

別の実行器と比較する場合は、同じテンプレートを含めた入力を `encode` に渡し、入力 ID の**全要素**が一致することを確認します。実測時の入力 ID は 32 個で、出力 ID は終了 ID を含めて `76577,942,15008,4897,200008`でした。履歴を空にして生成数の上限を 16 トークンに設定し、各段階で最高スコアの ID を選びます。プロンプトの再利用を無効にし、入力の全位置が処理されたことを確認します。起動を含む時間と常駐プロセスの応答時間を区別して記録します。

並列化の詳しい条件は [SUBLEQ 版の実行方法](../../../docs/subleq-os.md) に記載しました。`TRACE=1` の `tiled row loops` は GPU 用に並べ替えたコピーを使った回数を示します。各入力に依存する表や計算結果を次の要求へ持ち越すことはありません。

### 重みを保持して続けて質問する

同じモデルで何度も計算するときは、上で作った `spark-gpu` に `XOS_RESIDENT_MIB` を指定します。読み取り専用の重みを圧縮して保持します。質問ごとに新しい KVM ゲストを起動し、終了後に入力、KV キャッシュ、出力を含むゲストの RAM を破棄します。モデルの選択、生成数の上限、コンテキスト長を変えるときはプロセスを起動し直します。

```bash
uv run python -B - "$image" <<'PY'
import os, struct, subprocess, sys, time
from pathlib import Path

image = Path(sys.argv[1])
env = dict(os.environ, OMP_WAIT_POLICY="PASSIVE", TRACE="1", XOS_RESIDENT_MIB="39000")
cmd = [image / "spark-gpu", image, "text", "16", "auto", "muse_glimmer"]
start = time.perf_counter()
with subprocess.Popen(cmd, env=env, stdin=-1, stdout=-1) as proc:
    if proc.stdout.read(4) != b"XSR1":
        raise RuntimeError("モデルの準備に失敗")
    print("準備", time.perf_counter() - start, flush=True)
    for q in ("日本とフランスの首都を順に「、」で区切って。地名だけ答えて。",
              "フランスの首都はどこ？カタカナの地名だけ答えて。"):
        data = f"<|start|>user<|message|>{q}<|eot|><|start|>assistant to=user<|message|>".encode()
        start = time.perf_counter()
        proc.stdin.write(struct.pack("<I", len(data)) + data)
        proc.stdin.flush()
        size, = struct.unpack("<I", proc.stdout.read(4))
        result = proc.stdout.read(size)
        if len(result) != size:
            raise RuntimeError("応答が途中で終了")
        print(result.decode(), time.perf_counter() - start, flush=True)
    proc.stdin.write(bytes(4))
    proc.stdin.flush()
    if proc.wait():
        raise RuntimeError("終了処理に失敗")
PY
```

- `XOS_RESIDENT_MIB` は圧縮した重みと例外一覧（行の索引を含む）に使うメモリの上限を MiB 単位で指定します。辞書、ゲスト、作業用メモリは別に必要になります。上限に収まらない行列は従来どおり転送します。実行中は元のモデルファイルとイメージを変更しないでください。
- 事前展開付きの Spark GPU 版で `text` を使うときだけ有効です。モデルの保存先は 4 KiB 境界の `O_DIRECT` 読み出しに対応している必要があります。準備に失敗すると終了します。環境変数を外すと単発の標準入出力に戻ります。
- 準備後に標準出力へ `XSR1` を書きます。以降は入力と応答の先頭にバイト数を符号なし 32 ビットのリトルエンディアンで付けます。長さ 0 の入力で終了します。途中で切れたフレームや実行エラーではセッションを終了します。`TRACE=1` の GPU 統計はプロセスの累計です。終了理由とスコアは質問ごとに出力します。

#### 生成時の読み出しと計測

- `XOS_DEVICE_MIB`（0〜39000、既定 0）は、`XOS_RESIDENT_MIB` のうち CUDA デバイスメモリに置く圧縮行列の上限です。上の例で `env.update(XOS_DEVICE_MIB="39000", XOS_PIN_MIB="0")` を起動前に追加します。符号化と検査を終えた行列から順に転送し、転送元を解放します。辞書・例外・行索引はホストに残します。枠を超えた行列には従来の配置を使います。転送中は 1 行列分の作業領域が余分に必要で、空き容量の検査や CUDA の確保・転送に失敗した場合は起動を中止します。準備時間と常駐後の応答時間を分けて比較します。
- 生成時は単一位置の入力を列順に並べ、4 列分をまとめて読み出します。入力処理の複数位置用の表、例外の加算、途中の桁あふれの検査は従来どおりです。質問ごとに同じ命令表で新しいゲストを起動します。重みの配置は再起動するまで変わりません。
- `TRACE=1` の `device weight bytes` で実際の配置量を確認します。最高スコアの選択を事前展開できた場合は、要求ごとに `selections`、`first`、`subsequent` を標準エラーに出します。`first` はゲスト起動の直前から最初の選択までの時間をミリ秒で示し、入力処理の時間も含みます。`subsequent` は最初から最後の選択までの時間をミリ秒で示します。選択回数は終了 ID を含むので、表示トークン数と停止理由も確認します。途中で失敗した試行は別に数えます。
- 生成の速度は選択回数が 2 以上で全選択を計測できたときに `(selections - 1) × 1000 / subsequent` で求めます。利用者から見た速度は、表示トークン数を要求の送信から応答を読み終わるまでの秒数で割ります。応答はまとめて返すため、最初の選択時点では画面に文字は出ません。
- 投影後の二乗和に[桁あふれ対策](../../../tools/host/inference/README.md#正規化の桁あふれ対策)を適用するには、上の手順で実行器と `program.xsi` を作り直します。

#### 生成候補の検証

Muse Glimmer 1.5 30B の Q4_K を検証するときは、[変換条件](../../../tools/README.md#dgx-spark-で-subleq-推論を実行する)を確認し、上の `pack` に `--muse-q4-k "$GGUF" --compact-prefill` を指定します。`source-0` 用に約 52 GiB が必要です。出力先は BF16 と分けます。`--compact-prefill` を既に指定していれば重ねて指定する必要はありません。

実行時には `XOS_RESIDENT_MIB=39000 XOS_DEVICE_MIB=39000 XOS_PIN_MIB=0` を指定します。`TRACE=1` の `affine media` に、256 要素ごとの整数の等間隔性を検査して GPU に置いた行列数が表示されます。全 417 行列を格納した場合、圧縮した重みは 13,668,475,392 バイトです。格納できなかった行列は 16 ビットのまま読み出します。この形式では `XOS_PACK_BITS` による辞書の選択は行いません。

上の `pack` に `--draft-batch 16` を加えると、生成中も最大 16 位置を一度に計算します。入力用の `--prefill-batch` と同じか、それ以下の値を指定します。既定の `--draft-batch 1` では候補を作りません。候補を作る条件は[組み立て手順](../../../tools/README.md#dgx-spark-で-subleq-推論を実行する)、途中で候補が外れたときの挙動は[候補の検証手順](../../../tools/host/inference/README.md#投機生成と候補の検証)を参照してください。候補を作れない文章では逐次生成し、候補が外れると余分な計算が発生します。

#### 開発ホストからの候補入力

[木を使った検証手順](../../../tools/README.md#dgx-spark-で-subleq-推論を実行する)では、同じ Spark の PyTorch で DFlash2 の候補だけを作ります。大きな射影に FP8 を使い、各候補の優先度に直前の ID との組み合わせを反映します。候補生成器は採否も出力も決めません。木のビルドでは 4 ビットの重みを 8 行単位で並べ替え、16 位置分を同時に投影します。

`XOS_PROPOSAL_FD` は起動時に専用の Unix ソケット対から継承します。32 セルの転送命令列と両端のバンクを照合してから、前回の送信位置、今回の確定済み層入力の長さ、次に処理する ID、層 2・14・26・38・50 の未送信分を送ります。各値はリトルエンディアンの符号付き 32 ビット整数です。返答は候補数、15 個の ID、根を含む 16 個の親番号です。接続が切れた場合はエラーで終了します。ソケットの指定がない場合は候補数を 0 とします。

#### 常駐する重みの格納方法

[実行器](../../../tools/host/inference/resident.cuh)は、命令、配線、番地と実行回数を照合した区間で、重みを読んだときに ROM が返す上位・下位の値の組に番号を付けます。元のモデルや SUBLEQ 命令表は変更しません。取り得る組が 4,095 種類に収まる場合は 12 ビットで表現できます。残りの番号で不正な値を検出します。

- 既定では行列ごとに先頭の最大 2 MiB を調べ、出現頻度の高い 1,023 組に [10 ビットの番号](../../../tools/host/inference/palette.cuh)を割り当てます。残りの値は列番号と一緒に行ごとに保存し、元の 128 列の区間内で加算します。丸めや切り捨ては行いません。途中で桁あふれが起きないと保証できない場合は元の命令列で再検査します。
- 標本のうち例外が 0.3% を超える場合は 12 ビットを使います。変換中に例外一覧と行索引が圧縮による節約分の半分を超えるか、常駐量の上限を超える場合も 12 ビットを試します。どちらも入らない行列は必要なときに転送します。
- BF16 から変換した行列の辞書を 12 ビットに固定するには、上の例で `env["XOS_PACK_BITS"] = "12"` をプロセスの起動前に追加します。この設定を省略するか `"10"` を指定すると、格納方法を自動で選択します。切り替えには常駐プロセスを起動し直します。ビルドは共通で、変更を取り込むときだけ新しい実行器が必要になります。
- `TRACE=1` の `resident media` と `packed bytes` で行列数と使用量、`ten-bit media` と `listed cells` で 10 ビットを使った行列数と例外の個数が分かります。例の 30B では 417 行列のうち 412 行列が 10 ビットとなり、例外は 2,887,786 個でした。格納量は 12 ビット固定の 39,762,837,504 バイトから 33,498,044,440 バイトに減りました。初回の辞書作成にかかる時間は質問ごとの応答時間と分けて計測します。
- `--compact-prefill` を指定した SM 8.0 以降の CUDA 実行器では、4,096 行以上の 10 ビット行列の 16 位置を[整数の行列積](../../../tools/host/inference/integer.cuh)で処理します。公差を符号付き 8 ビットの 3 桁に分けて計算し、128 列ごとに例外を反映します。桁が足りない場合や途中の桁あふれを否定できない場合は再検査します。起動時に `XOS_MMA=0` を指定するとこの処理を無効にできます。`XOS_TEST_CUDA=1 uv run python -B -m unittest tests.test_inference_integer -v` で CPU の整数和と照合できます。
- `XOS_TEST_CUDA=1 uv run python -B -m unittest tests.test_inference_resident -v` で実際のゲストと CPU 版を比較できます。

## 実行時間と照合方法

高速化を反映するには、上の手順で新しいディレクトリに組み立て直します。旧版の重みファイルをそのまま利用できます。ゲストの計算と PC 側の実行器の両方に適用します。

DGX Spark の KVM 上で 16 仮想 CPU、同じ 30B のテキスト用重みを使い、起動から終了まで測りました。組み立て時間は除きました。各条件の一例で、機器の負荷やファイルキャッシュにより変動します。

- 「東京」から 1 トークンを直接生成した時間は変更前の `4829b8c` で 148.488 秒、高速化後で 35.578 秒でした。いずれも「大学」で、最終 Q16 スコアは 7958682 でした。

冒頭の CPU 版の手順で作った高速版と同じ `program.xsi` を従来の実行ループで検査する場合は、次のコマンドを実行します。`--interpret` はビルド時の命令展開だけを無効にします。512 列ごとの処理は両方のイメージに含まれます。

```sh
image="$PWD/spark-image"
ref="$PWD/spark-interpret"
uv run --with tokenizers==0.23.3 python -B -m tools.host.inference.pack \
    "$SNAPSHOT" --spark --interpret --out "$ref"
cmp "$image/program.xsi" "$ref/program.xsi"
for dir in "$image" "$ref"; do
    time printf '東京' | XOS_CPUS=16 TRACE=1 "$dir/spark" "$dir" text 1 auto muse_glimmer
    printf '\n'
done
```

`TRACE=1` では命令と配線が一致した組の数を表示します。上の 30B 単独のビルドでは高速版が 417 組、解釈版が 0 組でした。

## 起動と検査

[ホスト側](../../../tools/host/spark/launch.c)が入力と起動情報を書き、[各 CPU](entry.S) が個別のスタックと共通のアドレス表を使って起動します。[CPU 0](board.c) は[標準の起動検査](../../../docs/subleq-os.md#標準版の起動検査)が成功した後に XSI2 の XSQT を検査して入力を渡します。並列区間の開始位置は SUBLEQ が決めます。各レーンは別々の作業セルを使います。すべてのレーンが処理を終えると CPU 0 が先へ進みます。終了レジスタへの書き込み、起動と完了の印、出力範囲をホストが検査します。

```sh
uv run python -B -m unittest discover -s tests -p test_inference_image.py -v
```

Linux 上で命令表と不正入力を検査します。Arm64 で KVM が使える場合は 1 CPU と 4 CPU の構成で起動し、破損した表、旧形式、実行回数の上限も検査します。試験用のバイト列だけで実行できます。

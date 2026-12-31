# M5Stack Tab5（ESP32-P4）

## 液晶とタッチのバイナリ版

対象は基板 v3 の ESP32-P4 v1.3、ST7121、ST712x（FW 1）です。[組み立てと検査](../../../tools/README.md#tab5-の液晶版) · [実機で確かめた範囲](../../../docs/hardware.md#tab5-の液晶版) · [初期化データの出典と利用条件](NOTICE.md)

液晶サンプルを起動すると、縦画面に **POCKET ARCADE** が開きます。メニューの上から 3 本はゲーム、最下段は電卓です。1 本の指で操作し、次のタップの前に指を離してください。ゲームは左下の RESET でやり直し、右下の HOME でメニューに戻ります。

- **LIGHTS** は押したマスと上下左右が反転します。全部消せばクリアです。
- **LINES** は交互に X と O を置く三目並べです。左上から右へ 1〜9 と数えて 1 → 4 → 2 → 5 → 3 と押すと、X が上段に並びます。
- **RISE** は次の数が大きければ HIGH、小さければ LOW と予想します。同じ数は数えず、7 回中 4 回正解で勝ちです。
- **CALC** は 3 桁の整数電卓です。最下段から開き、`1 2 + 7 =` で 19、`AC 8 − 1 3 =` で −5 になります。AC で消去し、右上の HOME でメニューへ戻ります。

### 12 本の SUBLEQ と機械語の分担

[可変長の命令表](../../../docs/subleq-os.md#可変長の命令表)には、電卓とゲームの構成で 12 本、`--games-only` で電卓を除いた構成では 9 本を格納します。起動時に全行と全命令を検査します。タッチや描画などの入出力処理も、表からプログラム番号で呼び出します。

- ゲームは LIGHTS、LINES、RISE の 3 本です。起動時にタスク管理や集計を実行しません。
- [panel_input.bin](../../../samples/apps/panel_input.bin) がタップ位置から操作を決め、[panel_view.bin](../../../samples/apps/panel_view.bin) が背景、盤面、数字などの描画順を返します。[絵と文字](panel_art.bin)は 90 × 160 の画面に合わせた 256 色の素材です。縦横を 8 倍にして 720 × 1280 で表示します。
- 電卓は [calc_input.bin](../../../samples/apps/calc_input.bin) がキーを決め、[calc.bin](../../../samples/apps/calc.bin) が 1 回分の操作を処理し、[calc_view.bin](../../../samples/apps/calc_view.bin) が描く数字や記号を選びます。[アプリ一覧](../../../tools/panel.py)に入力・操作・描画の呼び出し先を登録します。
- 基板側の SUBLEQ は [panel_power.bin](panel_power.bin) が工場出荷時の補正値から電源設定を選び、[panel_port.bin](panel_port.bin) が転送の進行と再試行の上限を管理します。[panel_decode.bin](panel_decode.bin) が最大 10 点のうち先頭から最初に見つかった有効な座標を選び、[panel_event.bin](panel_event.bin) が押し始めを 1 回だけ伝えます。読み取りに失敗したサンプルは破棄します。
- [panel_entry.bin](panel_entry.bin) の先頭 8 KiB にアプリ情報、起動と実行器の機械語、初期セルを格納しました。RV32 の機械語は SUBLEQ の呼び出し、[転送表](panel_data.bin)に沿ったレジスタ操作、画素の展開、DMA の再開を担います。待ち時間にはチップ内蔵 ROM の関数を使います。フラッシュ起動には書き込み済みの ESP-IDF ブートローダーが必要です。アプリに ESP-IDF、BSP、LVGL をリンクしません。

### 液晶転送に使うメモリ

フラッシュ起動時にブートローダーが使うメモリの一部は、起動後に DMA の転送表になります。[起動コード](../../../tools/panel_entry.py)は ESP32-P4 の ROM 関数 `Cache_Invalidate_Addr` で転送表（81,920 バイト）と描画領域（230,400 バイト）の L1 データキャッシュを無効にします。どちらもキャッシュ行の境界にそろえ、全体を専用に確保してから、キャッシュを通さないアドレスで初期化します。DMA には通常のアドレスを渡します。

背景やボタンを転送中の画面に直接描くと、数字を重ねる前の背景が一瞬見えることがあります。そこで描画領域の直後（`0x4FF78400` から）に、90 × 160 の画面を 1 画素 1 バイトの色番号で 2 枚分、計 28,800 バイト確保します。ここは CPU だけが使います。片方にすべての絵を重ねてから、もう片方に残した前回の色番号と比較します。初回は全画素を、次からは変わった画素だけを RGB565 に変換して転送用の画面に書きます。DMA は毎回画面全体を読み出します。

タッチは画面転送の完了ごとに読みます。転送表が壊れるとタッチも止まるので、[自動入力試験](../../../samples/tests/fixtures/tab5/README.md)は RAM 起動とフラッシュ起動の両方で行います。

### タッチの読み取り

この基板の ST712x は起動時に 10 点対応と返します。1 フレームに 1 回、0x0010 の bit 3 で座標の有無を調べます。ほかのビットが立っていても座標があれば 0x0014 から 70 バイトをまとめて読みます。[M5GFX の読み取り手順](https://github.com/m5stack/M5GFX/blob/master/src/lgfx/v1/platforms/esp32p4/Touch_ST7123.inl)と同様に、接点番号 0 が空でも残りを調べます。

ESP32-P4 の受信 FIFO は 32 バイトです。1 回の通信中に 14 バイトずつ 4 回取り出し、最後の 14 バイトは通信完了と残量を確認してから読みます。途中で失敗した場合は押下も解放も通知しません。[実装](../../../tools/panel_touch.py) · [検査](../../../samples/tests/test_panel_touch.py)

## ESP-IDF を使う試験版

[起動処理](main/main.c)から [RV32I 実行器](../../arch/rv32i/run.S)を使います。標準版は[演算と分岐の検査](../../../docs/subleq-os.md#標準版の起動検査)を行って戻ります。エラーは ESP-IDF に通知します。

## 開発 PC で通常版をビルドする

[ESP-IDF 5.4.4](https://docs.espressif.com/projects/esp-idf/en/v5.4.4/esp32p4/get-started/index.html) の環境を有効にし、このディレクトリで実行します。生成した設定を混ぜないよう、構成ごとに別のビルド先と設定ファイルを使います。

```sh
uv run --python "$IDF_PYTHON_ENV_PATH/bin/python" python "$IDF_PATH/tools/idf.py" \
  -G "Unix Makefiles" -B build-normal -D SDKCONFIG="$PWD/build-normal.config" build
```

## USB チャット端末

標準の起動検査が通ると [AI 画面](../../../tools/tab5/ai_panel.c)が開く。開発用の構成で、USB Serial/JTAG は質問と返答の通信に使う。シリアルモニターとは同時に使わない。ESP-IDF 5.4.4 と IDF Component Manager を有効にし、BSP 1.3.1 と LVGL 9.3.0 を使う。Pocket Arcade とは別々にビルドする。

```sh
uv run --python "$IDF_PYTHON_ENV_PATH/bin/python" python "$IDF_PATH/tools/idf.py" \
  -G "Unix Makefiles" -B build-ai -D SDKCONFIG="$PWD/build-ai.config" \
  -D XOS_AI=ON build
```

リポジトリのルートで次を実行すると、ELF 内の RV32I コードと XSQT を使い、模擬応答で 2 回の送受信を検査できる。液晶、タッチ、実際の USB 接続は実機で確認する。

```sh
uv run --with unicorn==2.1.4 --with pyelftools==0.33 python -m tools.tab5_elf adapters/boards/tab5/build-ai/xos_tab5.elf
```

書き込みの前に[実行と復元](#実行と復元)の注意事項を確認する。次に PC 側で [llama-server と USB の中継](../../../tools/README.md#tab5-から-usb-で質問する)を起動する。**Count** は生成上限で初期値は 800。キーボードのアイコンでかな入力に切り替え、**abc** で戻る。**Send** で送り、回答はスクロールして読む。**Edit question** で次の質問を入力できる。**Stop waiting** は端末の待機を解除する。PC は処理を続け、遅れて届いた古い応答は端末が番号を照合して破棄する。

## 横画面の開発用シェル

[ビルドと USB 接続](../../../tools/README.md#tab5-で開発用シェルを試す)では `XOS_SHELL=ON` とコンパイル済みの `XOS_LAYOUT` を指定します。USB チャット端末（`XOS_AI`）、Pocket Arcade（`XOS_ARCADE`）とは別々にビルドします。Tab5 Keyboard は ExtPort1（SDA 0、SCL 1、アドレス `0x6d`）に接続します。起動後の装着も検出します。画面上の `USB / waiting` は中継待ち、`NO KEYBOARD` は未検出を示します。この構成では開発 PC のシェルが会話と編集状態を管理します。

## Pocket Arcade

3 本のゲームをタッチで選べるサンプルです。この構成では IDF Component Manager を有効にし、BSP 1.3.1 と LVGL 9.3.0 を用意します。次のコマンドはこのディレクトリで実行し、ゲーム専用のビルド先と設定を使います。

```sh
uv run --python "$IDF_PYTHON_ENV_PATH/bin/python" python "$IDF_PATH/tools/idf.py" \
  -G "Unix Makefiles" -B build-arcade -D SDKCONFIG="$PWD/build-arcade.config" \
  -D XOS_ARCADE=ON build
```

- **Crosslight**（1 人）　タップしたマスと上下左右の明かりが反転します。明るい「+」を全部消すとクリアです。解ける初期配置が 9 種類あります。
- **In Line**（2 人）　1 台を交互に使います。X が先手で、縦・横・斜めに 3 個並べた人の勝ちです。埋まったマスを押しても手番は変わりません。
- **Rise & Fall**（1 人）　1〜9 の次の数字を Higher（大きい）か Lower（小さい）で予想します。同じ数字は数えず、7 回中 4 回以上正解で勝ちです。

**New game** で最初から遊べます。もう 1 回遊ぶには **Play again** を押します。**Menu** から別のゲームに移ると、次に開いたときは新しい盤面で始まります。ゲームの実行に外部 AI や開発 PC は必要ありません。

[画面](../../../tools/tab5/arcade.c)は入力と描画を担当し、[ゲームのバイナリ](../../../samples/apps/)は盤面・得点・勝敗を計算します。[一手の入出力](../../../docs/subleq-os.md#ゲームの実行)は機種に依存しません。ゲーム版は起動時に専用の 24 セルで各ゲームを 1 回試し、`arcade:` で始まる 20 行を出力します。遊ぶ人の盤面には引き継ぎません。

リポジトリ直下から ELF を検査します。実機では[書き込み前の確認](#実行と復元)を済ませ、ゲーム版で試します。起動 1 回分のシリアルログを保存したら、次の 2 行目で全 480 セルを照合できます。起動時の検査に指によるタッチは含まれません。

```sh
uv run --with unicorn==2.1.4 --with pyelftools==0.33 python -m tools.tab5_elf adapters/boards/tab5/build-arcade/xos_tab5.elf
uv run python -m tools.check_arcade arcade.log
```

[基板の初期化](touch/touch.c)では、BSP 1.3.1 がタッチコントローラーを検出する前に液晶とタッチのリセットを解除します。基板 v3 でこの手順を省くと、`Unsupported board version!` で再起動が続きました。起動ログの `Tab5 display and touch ready` は、画面と入力デバイスの初期化、操作画面の作成、バックライト点灯要求の成功を示します。

## ビルドした機械語の検査

リポジトリ直下で標準版の ELF を実行し、起動検査と終了を確かめます。


```sh
uv run --with unicorn==2.1.4 --with pyelftools==0.33 python -m tools.tab5_elf \
  --boot adapters/boards/tab5/build-normal/xos_tab5.elf
```

## 実行と復元

状態は RAM にだけ保存され、再起動すると消えます。上記のビルドと検査では実機に書き込みません。実機に書き込む前に基板のリビジョン、フラッシュ容量、PSRAM、既存のパーティション構成を確認し、元のファームウェアとデータのバックアップ、復元手順を用意します。ゲーム版は 16 MB 設定でパーティション構成も異なります。元に戻す際は元のブートローダー、パーティション表、アプリ、保存データを対応する配置で復元します。

実機書き込みの前に [Tab5 の仕様](https://docs.m5stack.com/en/core/Tab5)と対象ポートを確認します。横画面の開発用シェルは、基板 v3 の試作機と開発 PC を接続して表示、タッチ、物理キー入力を確認しました。左右の切り替えはエミュレーターで検査しました。

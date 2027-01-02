# M5Stack Tab5（ESP32-P4）

Tab5 のファームウェアはすべて ESP-IDF 5.4.4 と FreeRTOS を使います。[タッチ入力と液晶](touch/)は、画面を使う構成で共有します。

## ビルドの選び方

- **アプリを動かす**　[共通プレイヤー](../../../tools/tab5/player/README.md)で USB 転送済みの XAZ4 を内蔵一覧から選びます。microSD の `/apps` からも開けます。USB シェルを有効にすると、会話画面とアプリを切り替えられます。
- **基板や入出力を試す**　このディレクトリでビルドします。標準では起動検査だけを行います。画面を使う場合は [USB チャット端末](#usb-チャット端末)、[横画面の開発用シェル](#横画面の開発用シェル)、[Pocket Arcade](#pocket-arcade) のどれか 1 つを選びます。

## 基板の起動検査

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

このディレクトリの試験用ビルドは状態を RAM に保持し、再起動すると消えます。共通プレイヤーのアプリは NVS に保存できます。上記のビルドと検査では実機に書き込みません。実機に書き込む前に基板のリビジョン、フラッシュ容量、PSRAM、既存のパーティション構成を確認し、元のファームウェアとデータのバックアップ、復元手順を用意します。ゲーム版は 16 MB 設定でパーティション構成も異なります。元に戻す際は元のブートローダー、パーティション表、アプリ、保存データを対応する配置で復元します。

実機書き込みの前に [Tab5 の仕様](https://docs.m5stack.com/en/core/Tab5)と対象ポートを確認します。横画面の開発用シェルは、基板 v3 の試作機と開発 PC を接続して表示、タッチ、物理キー入力を確認しました。左右の切り替えはエミュレーターで検査しました。

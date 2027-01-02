# ハードウェアに依存する処理

[CPU 別の実行器](arch/)と[基板の起動・入出力](boards/)を分けます。CPU が同じなら実行器を共有できます。

## 基板の起動と入出力

- [UNO Q](boards/uno-q/README.md) は UEFI から起動します。機器上の入力を待たず、検査結果を返します。
- [Tab5](boards/tab5/README.md) は ESP-IDF と FreeRTOS を使います。基板の起動検査やゲームを試す場合と、[共通プレイヤー](../tools/tab5/player/README.md)でアプリを開く場合でビルド先が分かれます。
- [仮想ボード専用コード](../tools/qemu/README.md)は開発 PC で使います。

## RAM と呼び出し規約

[`xos_start()`](arch/ports.h) は一時領域 24 セルを用意して [SUBLEQ を 1 本実行](../docs/subleq-os.md#標準版の起動検査)します。起動時にアプリの状態を用意する必要はありません。

## 実行ループ

[両 CPU の共通処理](arch/table.c)は `xos_run_table(image, size, id, cells)` で [XSQT 第 1 版](../docs/subleq-os.md#可変長の命令表)の先頭、バイト数、プログラム番号、一時領域 24 セルを受け取ります。呼び出し側は 4 バイト境界から始まる読み取り専用の領域と、その範囲に収まるサイズを渡します。全命令を検査してから指定の 1 本を実行し、成功は 0、失敗は −1 を返します。失敗したときは一時領域を破棄します。`xos_run(program, cells)` は旧 4 KiB 版専用です。

- [Arm64](arch/arm64/run.S) は命令数を検査し、X8 に最初の命令のアドレス、W9 に命令数、X10 にセル先頭を設定します。[100 バイトのループ](arch/arm64/loop.bin)では、減算結果が正なら `B.GT` で次の命令の検査に戻り、0 以下なら W2 の分岐先を W4 に移してから戻ります。ループ先頭から `+0x70` が正常終了、`+0x90` が拒否の分岐先です。
- [RV32I](arch/rv32i/run.S) は a0 に命令列の先頭、a1 にセル先頭を設定します。[ループ](arch/rv32i/loop.bin)の冒頭 12 バイトと元の `+0x18` 以降を使います。旧版の 682 命令の検査は固定長専用の入口に移しました。元の `+0x88` の EBREAK はエラー復帰への分岐に替えます。成功時も失敗時も s2〜s8 を復元します。[機械語の一覧](arch/rv32i/loop.hex)で元の配置を確認できます。

[比較試験](../tools/README.md#共通の検査) · [機器ごとの実測範囲](../docs/hardware.md)

## バイナリだけで組む版

[UNO Q の組み立て方と操作](../tools/README.md#バイナリだけで組む版) · [実行器の検査](../samples/tests/test_raw.py) · [UEFI 起動試験](../samples/tests/test_raw_efi.py)

UNO Q で三目並べを起動するサンプルです。Python 標準ライブラリと次のバイナリから UEFI アプリを組み立てます。

- SUBLEQ の 3 本は[三目並べ](../samples/apps/lines.bin)、[キー入力と盤面表示](../samples/apps/lines_io.bin)、[UEFI 入出力ドライバ](boards/uno-q/port.bin)です。
- [Arm64 の機械語](boards/uno-q/entry.bin)は起動、セルの初期化、呼び出し先の制限、命令実行、UEFI の操作を行います。[実行ループ](arch/arm64/loop.bin)を 1 回収録します。[命令語](../tools/raw_efi.py)から再生成して照合できます。

### 起動とセルの受け渡し

[組み込み順](../tools/raw.py)は 0 が三目並べ、1 が入力と表示、2 がドライバです。起動時に新しい 24 セルで 0 を実行し、1 で盤面を組み立てます。セル 0〜17 は[ゲームの状態](../tools/arcade.py)です。セル 18 が次の処理、19 が受信値や状態、20 が送信文字（0 は入力要求）、21 が表示位置、22〜23 は作業用です。ドライバから戻るときに作業用セルをクリアします。

- セル 18 の 0〜2 は同じ番号のプログラムを呼びます。0 の後は必ず 1 へ戻ります。5 は終了です。
- 3 は入力、4 は出力です。操作の後は 2 へ戻り、[ドライバ](../tools/line_io.py)が次の操作を選びます。
- UNO Q では UEFI の ReadKeyStroke と OutputString を使います。EFI_NOT_READY は −1 でドライバへ渡します。ファームウェア内部のデバイス制御はこのイメージに含まれません。

[検査](../samples/tests/test_raw.py)では UEFI 呼び出しを模擬します。さらに [QEMU の UEFI](../samples/tests/test_raw_efi.py) でも起動します。

# QEMU の仮想機専用コード

[English](README.en.md) · [開発ガイド](../README.md)

## QEMU virt で直接起動する

リポジトリ直下で Clang、AArch64 用 GNU リンカー、QEMU を使います。[起動コード](virt.S)と [PL011 出力](virt.c)を組み込んだ ELF を直接起動します。仮想機に Linux、ディスク、ネットワークは不要です。

```sh
sh tools/build-virt.sh xos.elf
qemu-system-aarch64 -M virt -cpu cortex-a53 -nodefaults -display none \
  -serial stdio -monitor none -nic none -kernel xos.elf
```

[SUBLEQ の起動検査](../../docs/subleq-os.md#標準版の起動検査)が成功すれば無出力、失敗すれば `!` を出して停止します。入力は読みません。[テスト](../../tests/test_virt.py)で確認できます。

## 1 本ずつ比較する

[起動ページ](probe.bin)は 4 KiB 形式のプログラムと 24 セルを 1 組だけ実行します。[ホスト](../host/qemu.py)が起動ごとに渡し、[不正な入力を含む試験](../../tests/test_portability.py)で両 CPU と比較します。実機には書き込みません。

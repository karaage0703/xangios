# Arduino UNO Q の UEFI 起動

QRB2210（Arm64）上で U-Boot の UEFI から [`efi_main()`](efi.c) を呼び出します。開発 PC に Clang と LLD の `lld-link` を用意し、リポジトリ直下でビルドします。このコマンドはファイルを生成するだけで、機器の書き換えは行いません。

```sh
sh tools/build-efi.sh xos.efi
```

[Arm64 実行器](../../arch/arm64/run.S)で[演算と分岐](../../../docs/subleq-os.md#標準版の起動検査)を検査します。文字入力を待たず、正常なら EFI_SUCCESS、失敗なら EFI_DEVICE_ERROR を UEFI に返します。三目並べは別の[サンプル](../../../samples/README.md)で試せます。

## 実機の接続と確認範囲

[開発用 UNO Q](../../../docs/hardware.md#開発用-uno-q-の運用) は Debian を通常の起動先に残します。USB-C で試験用ファイルを転送し、次の 1 回だけ xangiOS を起動します。試験結果は Debian に戻ってから回収します。

USB-C の ADB や Arduino Router は Debian のサービスなので、単独起動中は使えません。システムコンソールは [UNO Q データシートの JCTL 端子表](https://docs.arduino.cc/resources/datasheets/ABX00162-datasheet.pdf)の SE4 です。1.8 V の信号に対応した機器を使います。

今回の起動検査は [Unicorn](../../../tests/test_efi.py) と QEMU の UEFI で確認しました。実機での確認は旧版に限ります。

# 同じバイナリを別の機器で動かす

[English](hardware.en.md)

移植の基準は、同じ命令列と入力から同じ応答と状態が得られることです。CPU ごとに [SUBLEQ 実行器](../adapters/arch/)を、基板ごとに起動と入出力の処理を用意します。[セル幅、バイト順、分岐、エラーの扱い](subleq-os.md#バイナリの読み方)は共通にします。

## 共通アプリを開く条件

新しい機器では [共通プレイヤーの入出力と移植手順](../tools/player/README.md)に従い、同じアプリと入力で画面とメモリを比較します。CPU の起動検査とアプリの動作確認は別に行います。

- ブラウザーでは WebAssembly 版がファイルを開きます。Chromium と WebKit で、横画面と縦画面のアプリを同じ HTML から開く操作を検査しました。
- C 版には、開発用の[画面なしの再生例](../tests/player_native.c)と [Tab5 の入出力](../tools/tab5/player/README.md)があります。
- 以下の UNO Q の起動試験は アプリの動作確認には含めていません。

## Tab5 のファームウェア

M5Stack Tab5 の ESP32-P4 では、すべてのビルドで ESP-IDF と FreeRTOS を使います。アプリの SUBLEQ 命令は基板上の RV32I 実行器が処理します。

```text
Tab5  ESP-IDF ＋ FreeRTOS
├─ tools/tab5/player       共通プレイヤー
│  ├─ Apps                 内蔵を優先し microSD も選択可能
│  ├─ USB シェル（任意）   PC から起動・直接操作・AI 操作
│  └─ XAZ4 → XSQT          選んだアプリを RV32I 実行器で実行
└─ adapters/boards/tab5    基板の試験（次のいずれか）
   ├─ 標準                 SUBLEQ の起動検査
   ├─ XOS_SHELL            USB 開発用シェル
   ├─ XOS_AI               USB チャット端末
   └─ XOS_ARCADE           Pocket Arcade のゲーム 3 本
```

[共通プレイヤー](../tools/tab5/player/README.md)では、USB で内蔵のアプリをまとめて入れ替えます。内蔵の 13 MiB に収まらない場合は microSD の `/apps` からも開けます。更新時にファームウェアを再ビルドする必要はありません。手動プレイは PC から切り離して使えます。[基板の試験](../adapters/boards/tab5/README.md)では目的に合う構成を 1 つ選びます。USB チャット端末の推論は接続した PC の llama.cpp が担当します。

## Arduino UNO Q の起動経路

[通常版の `xos.efi`](../adapters/boards/uno-q/README.md) は、U-Boot の UEFI から起動し、SUBLEQ の演算と分岐を検査して結果を UEFI に返します。Boot Services は維持します。GPIO 直結や独自ドライバーの試験は別に記録します。

### 開発用 UNO Q の運用

開発機では Debian を通常の起動先にして、USB-C から更新とログ回収を繰り返せるようにします。xangiOS が動く間は Linux を起動しません。製品には Debian を含めません。

1. Debian の起動中に USB 経由で試験用の EFI と入力を転送します。Debian の起動項目を残し、次の 1 回だけ試験用の項目が選ばれることを確認します。
2. 再起動して UEFI から xangiOS を直接実行します。自動試験用の EFI が応答を起動領域に記録して再起動します。試験中は Debian の ADB を使えません。応答が止まった場合は、電源を入れ直して Debian に戻れるようにします。
3. Debian が起動し、USB 接続が戻ったことを確認します。今回の試験の入力と応答を照合し、試験用に追加したファイルと起動項目だけを片付けます。

試験には起動回数を管理できるブートマネージャーと自動試験用の EFI が必要になります。通常版は記録や再起動を行いません。

[基板別の手順](../adapters/boards/uno-q/README.md)

## DGX Spark の開発用ゲスト

[起動手順](../adapters/boards/spark/README.md)では Linux の KVM を使い、Arm64 のゲストで標準の起動検査を終えてから SUBLEQ 推論を実行します。GPU 構成ではゲストが並列処理を要求し、ホストの CUDA 実行器が同じ SUBLEQ 命令表の並列区間を処理します。重みと命令表はゲストから読み取り専用で参照できます。ホストから独立してファームウェアから起動できるかどうかは、まだ検証していません。

## 独自 CPU で同じバイナリを実行する条件

別の Arm 基板に移すなら実行器を共有できます。FPGA で SUBLEQ を直接実行するなら、減算、条件分岐、停止、異常終了を回路で実装します。どちらもソフトウェア版と終了理由と全 24 セルを照合します。

専用命令を追加する場合は、同じ処理を既存の命令に展開した版と比べます。速度、電力、回路規模に加え、同じ結果になることを確かめる手間も判断材料にします。

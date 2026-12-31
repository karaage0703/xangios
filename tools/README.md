# 開発 PC でのビルドとデバッグ

[English](README.en.md) · [製品の設計](../docs/design.md#自分自身を書き換える-os) · [使い方](../docs/usage.md)

ここでは開発 PC を使って試作の動作を調べます。開発 PC で Linux を使うのはデバッグ時に限ります。製品では、Linux を介さずに起動し、開発 PC をつながずに動くことを目指しています。

リポジトリ直下で実行します。標準版は[演算と分岐](../docs/subleq-os.md#標準版の起動検査)を検査します。開発用シェルでは入力や自己編集を試せます。以前の作業管理は独立した実験に移しました。

- [Quick Start](../docs/quick-start.md) の通常版と Docker 版は、横長の画面で右に電卓とゲームの一覧を表示します。[手動でビルド](#起動する)して同じ一覧を使う場合は、ビルドの行を `sh tools/host/shell/build.sh "$lab" --samples` に変更します。標準版と別の空ディレクトリを使います。
- [サンプル一覧と操作方法](../samples/README.md) · [機種別の検査](#機種別の検査) · [共通の検査](#共通の検査)

## 開発用シェルの構成

通常版と Docker 版で、入力から画面表示までの流れは共通です。たとえば `/calc 80-12+3` を送ると、xangiOS が計算結果の「71」を電卓の画面に描きます。ゲストが画面を PNG に変換し、ホストを通じてブラウザーに返します。引数なしで起動すると、これらの処理はすべて手元の PC で完結します。

```mermaid
---
config:
  theme: base
  themeVariables:
    fontFamily: '"Noto Sans CJK JP", "Hiragino Sans", sans-serif'
    fontSize: 19px
    primaryTextColor: '#172f4d'
  themeCSS: |
    .node rect { rx: 7px; ry: 7px; }
    .node b { font-size: 22px; line-height: 1.6; }
    .headline b { font-size: 30px; }
    .option b { font-size: 20px; }
    .base b { font-size: 21px; }
  block:
    padding: 12
---
block-beta
  columns 1
  titlebar["<b>xangiOS 開発用シェルの構成</b>"]
  block:clients
    columns 2
    browser["<b>ブラウザー</b><br/>キーとタップを送信・PNG を表示"]
    ai["<b>AI（任意）</b><br/>ローカルまたはクラウドで推論"]
  end
  host["<b>ホスト（Node.js）</b><br/>ブラウザーとは /frame で通信　／　AI とは CLI または HTTP で通信"]
  guest["<b>ゲスト（Node.js）</b><br/>標準入出力でホストと通信　／　入力の受け渡しと画面の PNG 変換"]
  programs["<b>xangiOS（SUBLEQ）</b><br/>日本語入力・会話履歴・画面描画・電卓やゲーム"]
  block:executors
    columns 2
    portable["<b>通常版（WebAssembly）</b><br/>Node.js の子プロセスで実行"]
    docker["<b>Docker 版（ネイティブ）</b><br/>隔離したコンテナ内で実行"]
  end

  classDef header fill:#132f52,stroke:#132f52,color:#ffffff
  classDef option fill:#eaf3ff,stroke:#eaf3ff,color:#154882
  classDef layer fill:#f3f6fa,stroke:#b9cadd,color:#183954
  classDef binary fill:#195ac5,stroke:#195ac5,color:#ffffff
  classDef base fill:#d9f3ef,stroke:#409485,color:#114f49
  classDef headline fill:#ffffff,stroke:#ffffff,color:#102a43
  class titlebar headline
  style clients fill:#132f52,stroke:#132f52
  class browser,ai option
  class host header
  class guest layer
  class programs binary
  style executors fill:#d9f3ef,stroke:#d9f3ef
  class portable,docker base
```

- **通常版**では、ホストが[ゲスト](host/shell/guest/)を Node.js の子プロセスとして起動します。[WebAssembly 実行器](host/shell/portable/port.mjs)のインスタンスをシェルとミニアプリで分け、アプリにはタップの座標やタイマーの通知だけを渡します。
- **Docker 版**では、ネットワークを切ったコンテナ内でゲストと[ネイティブ実行器](host/shell/runtime/build-port.sh)を動かします。AI を有効にすると、シェルの自己編集や編集した版の起動も試せます。

青色の [xangiOS](host/shell/os/) は両方の実行器で動きます。AI を有効にすると、[ホスト](host/shell/server/)が接続を担当します。図は開発 PC 上の試作版を示しています。製品で目指す構成は[設計図](../docs/design.md#xangios-レイヤー構成)を参照してください。

### 通常版を起動する

[Quick Start](../docs/quick-start.md) の [`node start.mjs`](../start.mjs) は、同梱の [WebAssembly 実行器と圧縮した日本語フォント・辞書](host/shell/portable/)を使って、サンプル入りのシェルを AI なしで起動します。AI を使う場合は末尾に `codex`、`claude`、`muse.ai` のいずれかを付けます。ログインの診断には末尾に `--check` を付けます。Codex では自己編集用の起動オプションも `codex exec` のヘルプ表示で検査します。起動時に `--no-open` を付けると URL だけを表示します。

- `node` が見つからない場合は Node.js 22 以上をインストールしてターミナルを開き直します。`start.mjs` が見つからない場合は ZIP を展開してからファイルのあるフォルダに移動します。
- Linux ではブラウザーの起動に `xdg-open` を使います。手動で開く場合は `node start.mjs --no-open` を実行し、同じ PC のブラウザーに URL を貼り付けます。
- Windows で Codex や Claude Code を使うときは同じ PowerShell で `codex login status` または `claude` を確認します。通常版では実行ファイルか npm の標準インストール先にある CLI を使います。Claude Code のファイル認証と muse.ai のログインにはユーザーフォルダと一時フォルダが同じドライブ上にある必要があります。
- 通常版の[自己編集](../docs/quick-start.md#docker-なしでミニゲームを作る)は外観、定型の返信、ミニアプリ 1 本に限ります。変更はサーバーを停止するまでメモリに保持します。[テストと再生成の手順](host/shell/README.md#通常版の検査と再生成)も参照してください。

### Docker で自己編集を試す

`sh tools/host/shell/quick-start.sh` も引数なしでは AI に接続せず、下書きの送信やモデルの切り替えはありません。電卓、三目並べ、`/source`、IME は使えます。自己編集には末尾に `codex`、`claude`、`muse.ai` のいずれかを付けます。

Docker 版の[起動スクリプト](host/shell/quick-start.sh)は、[Dockerfile](host/shell/Dockerfile) からビルド環境を作り、サンプル版と辞書・字形 ROM を生成します。ホストの Node.js がサーバーと AI 接続を担当し、シェルはネットワークを切った Docker コンテナで動きます。`XOS_IMAGE_NODE=1` でコンテナ内の Node.js を使います。接続先は `127.0.0.1` です。

- Docker が起動しない場合は Linux の Docker Engine または Docker Desktop を起動し、`docker info` が成功するのを待ちます。マウントを拒否されたら、リポジトリと起動時に `Workspace` と表示されたフォルダが Docker Desktop の共有対象か確認してください。
- AI が応答しない場合は、起動したターミナルで `node start.mjs muse.ai --check` など、接続先に合わせて診断を実行します。Codex は ChatGPT でログインします。Claude Code は macOS の[標準キーチェーン](https://code.claude.com/docs/en/authentication)を使えるよう、専用の `CLAUDE_CONFIG_DIR` を指定しません。起動前に `ANTHROPIC_API_KEY` を設定している場合はそのキーを優先します。

### 起動する

Mac、Windows、Linux で手軽に試すには[通常版](#通常版を起動する)を使います。以下は Linux 開発機で個別にビルドする手順です。

Linux 開発機に Node.js とヘッダー、C コンパイラ、Docker、下記のローカルイメージを用意します。使いたいモデルを準備します。

- **Codex（開発用の `server/main.mjs` を直接起動したときの既定）**　Codex CLI に ChatGPT でサインインします。回答の逐次表示には [Codex App Server](https://developers.openai.com/codex/app-server/) と CLI のファイル認証を使います。
- **Muse（ローカル）**　開発機で [llama.cpp のサーバー](#llamacpp-で-muse-に質問する)を起動し、シェルの URL に `/?model=muse` を指定します。
- **Claude Code**　[Claude Code CLI](https://code.claude.com/docs/en/cli-reference) でログインし、`~/.claude/.credentials.json` を使える状態にするか、起動前に `ANTHROPIC_API_KEY` を設定します。画面の表示は「Claude」、URL は `/?model=claude` です。シェルはツールを無効にし、毎回空の作業ディレクトリで実行します。
- **muse.ai（クラウド）**　[サードパーティーの muse-cli](https://github.com/nikships/muse-cli) を `uv tool install muse-cli` で導入します。[初期設定](../docs/quick-start.md#muse-の無料枠で試す)ではブラウザーのログイン情報を使います。信頼できる場合だけ本人が設定してください。`node start.mjs muse.ai --check` は接続先にログインを確認し、チャットの作成や質問の送信はしません。`muse-cli status` の出力にはアカウント情報が含まれるので、共有しないでください。

以前の手順で muse-cli のバージョンを固定した場合、`uv tool upgrade muse-cli` では[指定した版が維持されます](https://docs.astral.sh/uv/concepts/tools/#upgrading-tools)。固定を外して更新するには `uv tool install --upgrade muse-cli` を実行します。

muse.ai は `node start.mjs muse.ai` または `sh tools/host/shell/quick-start.sh muse.ai` で起動します。URL の指定は `/?model=muse-cloud` です。ホストが `uv tool dir` から muse-cli の Python を探します。別の環境を使う場合だけ `XOS_MUSE_PYTHON` に muse-cli を入れた Python の絶対パスを指定します。

通常版と Docker 版で AI を指定すると「AI変換」で始まります。**「AI変換」では、送信前の下書きや IME の未確定文字も選択中のモデルに渡します。** Codex、Claude Code、muse.ai はクラウド、ローカルの Muse は開発機内で処理します。入力中の補完を止めるには、書き始める前に「IME」を選びます。送信時には会話履歴も渡します。自己編集では対象のソースや起動結果も渡します。Docker 版では 1 ファイルの全文を送ります。

**muse.ai ではタブごとに、AI変換、会話、自己編集の専用チャットを必要に応じて作ります。** 「AI変換」で下書きがあると、入力を約1秒止めた時点で変換候補を依頼します。空欄では送りません。会話と操作の判定にはシェルの指示や履歴を送ります。Docker 版では編集対象の選択とソース生成のたびに新しいチャットを開きます。入力の変更、タイムアウト、再読み込み、「新しい会話」の後も送信済みの内容はサービスに残ります。連携先への操作権限も有効です。秘密情報は入力せず、再送前には履歴を確認してください。

muse.ai で変更した版は再読み込み後も使えます。`skin.json` 以外を変更した版では、起動時にブラウザーでクラウドへの送信を確認します。キャンセルした場合、再読み込みか版の切り替えまで AI への送信を止めます。

辞書と字形 ROM があれば、そのディレクトリを `d` に指定します。以降は muse.ai の接続だけが Python を使います。

<details>
<summary>ROM を初めて作る場合（uv と Noto Sans CJK JP を使用）</summary>

```sh
d=$(mktemp -d)
uv run python -B -m tools.xang.lexicon "$d/words.rom" --terms tools/host/shell/terms.tsv > "$d/words.sha256"
uv run --with pillow python -B -m tools.host.external.font "$d/font.rom"
```

[シェル用の語彙](host/shell/terms.tsv)には「にほん → 日本」などがあります。IPADIC を併用する場合は `--terms` を残したまま、EUC-JP の CSV と `matrix.def` があるディレクトリを `--ipadic` で指定します。既存の追加語彙も使う場合は両方をまとめて `--terms` に渡し、新しいディレクトリで ROM とハッシュを作り直します。

</details>

同じシェルでリポジトリ直下から実行し、表示された URL を開きます。既定はループバックです。別端末で試すときは最後のコマンドに `--host` で Tailscale IPv4、`--port` で空きポートを指定します。接続できるのは同じ所有者のタグなし端末で、ホストで用意したモデルを利用できます。

```sh
lab=$(mktemp -d)
sh tools/host/shell/build.sh "$lab"
mkdir "$lab/rom"
cp "$d/words.rom" "$d/words.sha256" "$d/font.rom" "$lab/rom/"
chmod -R a+rX "$lab/rom"
image=$(docker image inspect ubuntu:24.04 --format '{{.Id}}')
XOS_DEVICE="$lab/device" XOS_ROM="$lab/rom" \
  node "$lab/tree/tools/host/shell/server/main.mjs" --image "$image" --versions "$lab/versions"
```

モデル名を押すか `F4` で Codex → Muse → Claude → muse.ai の順に切り替えます。会話と下書きは選択先ごとに分かれます。AI変換と IME は `F3` で切り替えます。`Tab` で候補を選び、`Enter` で挿入します。もう一度 `Enter` で送信します。[使い方](../docs/usage.md)のかな漢字変換を試すときは「IME」を選びます。

### Tab5 で開発用シェルを試す

USB でつないで使う開発用の構成です。Tab5 では [横画面の配置とタッチやキーの判定](tab5/landscape.xang)を RV32I 上で実行します。シェル本体、辞書、Muse、編集後の起動検査は開発 PC が担当します。Mac などの USB 接続機は[中継プログラム](host/tab5_shell.py)でキー操作と画面を渡します。Tab5 版の接続先はローカルの Muse に固定しています。AI変換中の下書きも開発 PC の Muse に届きます。

上の手順で新しい `$lab` にシェルをビルドします。サーバー起動行に `--host 127.0.0.1 --port 19070` を加え、Muse を用意します。ESP-IDF 5.4.4 を有効にした別の端末で `lab` に同じ絶対パスを設定し、リポジトリ直下で実行します。

```sh
node tools/tab5/build-layout.mjs "$lab" "$lab/layout.xsqt"
(
  cd adapters/boards/tab5
  uv run --python "$IDF_PYTHON_ENV_PATH/bin/python" python "$IDF_PATH/tools/idf.py" \
    -G "Unix Makefiles" -B "$lab/build-shell" -D SDKCONFIG="$lab/sdkconfig.shell" \
    -D XOS_SHELL=ON -D XOS_LAYOUT="$lab/layout.xsqt" build
)
uv run --with unicorn==2.1.4 --with pyelftools==0.33 python -B -m tools.tab5_elf \
  --boot "$lab/build-shell/xos_tab5.elf"
uv run --with pillow python -B -m unittest tests/test_tab5_shell.py
```

[書き込み前の確認](../adapters/boards/tab5/README.md#実行と復元)を済ませ、このビルドの構成に合わせて書き込みます。USB 接続機で `PORT` に確認済みのシリアルポートを指定し、モニターを閉じてから次を実行します。開発 PC が別なら、先に SSH の `-L 127.0.0.1:19070:127.0.0.1:19070` で開発 PC のポートを転送します。

```sh
uv run tools/host/tab5_shell.py --serial "$PORT" --port 19070 --version-file "$HOME/.tab5-shell-version"
```

[キーボードの操作](../docs/usage.md#tab5-のキーボード)を試せます。版の識別子だけを指定ファイルに保存します。新しい開発環境には別のファイルを使います。USB を抜いた場合は接続を確認して中継を起動し直してください。

### Web検索を切り替える

[初期設定](host/shell/server/settings.mjs)では検索しません。Codex の回答で検索を許可するには、起動コマンドの `XOS_DEVICE=...` の前に `XOS_WEB_SEARCH=live` を付けます。検索語が外部に送られる場合があります。

設定を外すか `disabled` にして再起動すると無効に戻ります。特定のタブだけ無効にするには `/?search=off` で開きます。この設定は入力補完、自己編集、ほかのモデルには適用されません。

### 外部 AI から直接操作する

電卓とゲームを使うには、起動手順のビルドを `sh tools/host/shell/build.sh "$lab" --samples` に変更します。標準版でも接続と閲覧はできるが、アプリの操作は状態コード 8 で拒否されます。

サーバーを起動したまま別のターミナルで次を実行します。URL は起動時の表示に合わせます。スマホで見るときは同じ所有者の Tailscale 端末から届くアドレスを使います。

```sh
node tools/host/shell/control.mjs http://127.0.0.1:8080
```

最初の応答の `watch` を閲覧端末で開きます。次の JSON を標準入力へ 1 行ずつ送り、三目並べの中央に X、左上に O が出ることを確認します。AI も同じ入出力で操作できます。座標のクリックやモデルの呼び出しは発生しません。

```jsonl
{"action":"open","app":"lines"}
{"action":"move","position":5}
{"action":"move","position":1}
{"action":"state"}
```

- `open` は `lines`、`lights`、`rise`、`calc` です。`move` は左上から右下へ 1〜9 です。ほかに `high`、`low`、`reset`、`home`、`{"action":"calculate","expression":"120+45-8"}`（各数 0〜999、先頭のみ負数可、加減算 1〜12 回）が使えます。
- 応答の `state` にはアプリ名、結果、状態コード（`status`、0 は成功）が入ります。三目並べの `board` は空き 0、X が 1、O が 2 です。`outcome` は進行中 0、勝者 1 または 2、引き分け 3 です。進行中は `turn` が次の手番です。
- 終了時に `{"action":"close"}` を送ると閲覧リンクも失効します。ビルド時の初期状態で独立した端末を作り、通常端末と合わせて最大 6 台です。最終操作から 1 時間、または枠不足で終了します。閲覧や状態取得で寿命は延びません。

#### HTTP で接続する場合

`POST /control` に `Content-Type: application/json` と接続先に一致する `Origin` を付けます。`{"action":"start"}` で受け取る `token` は操作専用です。以後は各命令に `token` と直近の応答の `sequence` を加えます。`state` は `token` だけで構いません。通信が途切れた場合や HTTP 409（古い番号）、429（処理中）の場合は再送前に状態を確認します。

共有するのは閲覧専用の `/watch#<view>` だけにします。閲覧端末は `POST /watch` に `view` と表示済み番号 `after`（初回 0）を送り、最新の PNG と `X-Sequence` を受け取ります。変化がなければ最大 20 秒待ち、204 で再接続します。遅い端末では途中の画面を飛ばします。404 は端末の失効を示します。

### 開発用シェルの検査

<details>
<summary>自動テスト</summary>

サーバー停止後に同じシェルで、入出力、字形、[自己編集と復旧](../tests/native_shell.mjs)を検査します。推論にはテスト用の応答を使います。

```sh
node --test tests/native_device.mjs tests/native_muse.mjs tests/native_ai_parity.mjs
node tests/native_editor.mjs "$lab/tree"
node tests/native_dos_colors.mjs "$lab/tree"
node tests/native_app_parts.mjs "$lab/tree"
node tests/native_font.mjs "$lab/tree" "$lab/rom"
node tests/native_shell.mjs "$lab/tree" "$lab/rom" "$image"
node tests/native_live.mjs "$lab/tree" "$lab/rom" "$image"
```

サンプル版を検査するときは、最後の 2 コマンドの末尾にそれぞれ `--samples` を加えます。

</details>

## llama.cpp で Muse に質問する

開発 PC に C コンパイラ、uv、llama.cpp、利用できる Muse Glimmer の GGUF を用意します。`GGUF` にファイルのパスを設定し、サーバーを起動します。

```sh
llama-server -m "$GGUF" --host 127.0.0.1 --port 8001 --alias muse-glimmer-1.5-30b --jinja
```

別の端末でリポジトリのルートから実行します。

```sh
printf '日本の首都はどこ？地名だけ答えて。' | uv run python -B -m tools.host.llama_chat
```

`apps/ai_panel.xsqt` は、SUBLEQ プログラムを番号で取り出せる [XSQT 形式](../docs/subleq-os.md#xsqt-とは)のファイルです。0 番の[制御プログラム](xang/ai_panel.py)が質問を送信用に組み立て、応答を解析して番号を照合します。モデルの計算は開発 PC の llama-server が行います。標準起動にモデルやサーバーは不要です。

1 回に 1 問ずつ送ります。質問は UTF-8 で 1〜512 バイト、返答は 1〜4096 バイトです。接続先は 127.0.0.1 に固定し、`--port` と `--model` はサーバーのポートと別名に合わせます。既定は `--max-tokens 800 --timeout 600`（秒）です。出力上限で途切れたり、別名が異なったりするとエラーで終了します。再生成には `uv run python -B -m tools.xang.ai_panel > apps/ai_panel.xsqt` を使います。

### Tab5 から USB で質問する

[専用の ESP-IDF 版](../adapters/boards/tab5/README.md#usb-チャット端末)を使う。上の llama-server を起動した POSIX 環境の開発 PC に Tab5 を USB で接続し、`PORT` に確認済みのデバイスパスを設定する。

```sh
uv run python -B -m tools.host.ai_bridge --serial "$PORT" --port 8001
```

シリアルモニターは閉じておく。中継は 115200 bps、8N1 で 1 問ずつ処理する。終了は Ctrl+C。`--serial` を省くと標準入出力で検査できる。質問は `XAI1 番号 4 生成上限 質問`、応答は `XAR1 番号 状態 返答` の形式で、末尾は LF。番号は 1〜999999、状態は成功が 0、エラーが 1。本文は UTF-8 バイト列を小文字の 16 進数で表す。質問と返答の長さの上限は PC 版と同じ。

## Mac で外部アプリを試す

Python 3.10 以上と uv を用意し、リポジトリのルートで実行します。`../calc` を [2つのバイナリを置いたフォルダー](host/README.md#外部アプリの読み込み)に替えます。開発機では実行器と表示端末だけを動かします。

```sh
uv run --with unicorn==2.1.4 python -m tools.host.personal ../calc --open
```

既定は Arm64 です。Ctrl+C で終了し、次の起動で `--cpu rv32i` を追加すると、同じ24セルと画面から再開します。差分だけを描くアプリでも、前の入力で描いた部分が残ります。SUBLEQ が無効な矩形を指定すると、その入力を破棄して直前の保存内容を保ちます。

## 制御プログラムと画面の確認

Linux 開発 PC 用の[検査端末](host/xang_native.cpp)で、アプリの生成、操作、画面出力、日本語変換を試します。ビルドには uv、C と C++17 のコンパイラ、zlib の開発ファイルが必要です。Arm64 は実機と同じ命令ループ、ほかのリトルエンディアン環境は比較用の C 実行ループを使います。

```sh
work=$(mktemp -d)
printf 'にほんご 日本語 10\nへんかん 変換 20\nへんかん 返還 30\n' > "$work/terms"
sh tools/build-xang.sh "$work/bin" --terms "$work/terms" --geometry-only
app=tools/xang/examples/touch.xang
"$work/bin/xang" app "$app" "$work/result" 2 120 50 0
"$work/bin/xang" check "$app" "$work/result/control.bin"
printf '000124\n' > "$work/add.xan"
"$work/bin/xang" xan "$work/add.xan" "$work/add.bin"
"$work/bin/xang" convert nihongohenkan
"$work/bin/xang" convert nihongohenkan 0 1
```

ビルド後は Python なしで、xang のアプリを実行し、xan をバイナリに変換できます。日本語変換の出力は順に「日本語変換」「日本語返還」です。

- **xang** の [touch.xang](xang/examples/touch.xang) は、タップした x 座標を 40 番に保存します。上の例では `result/frame.png` の円の中心が (30, 120) から (120, 120) に移ります。`control.bin` はイベント処理の命令列、`state.bin` は最後に確定した 104 語です。
- **xan** の `000124` はセル 0 をゼロにし、セル 2 にセル 4 の値を足します。[アセンブラ](xan/pack.xang)が 4 命令の SUBLEQ を生成します。`xan` コマンドは命令形式を検査して新規ファイルに保存します。実行や個別の仕様に対する証明は行いません。[命令と初期値](xan/README.md)を参照してください。

`app` は初期化後にイベント番号（0 初期化、1 時計、2 タップ、3 キー、4 再描画）、x、y、キーを 4 語ずつ受け取ります。[event.xang](xang/src/event.xang) が 32〜35 番に入力を置きます。アプリが [描画用の領域](xang/README.md#アプリの入出力)に書いた値から、[assets.xang](xang/src/assets.xang) が色や字形を選び、[raster.xang](xang/src/raster.xang) が 360 × 480 の画面を描きます。全段が成功すると 24〜127 番と画面を確定します。

- 文字・数値には `--geometry-only` を外して Noto Sans CJK Bold を使います。`--chars ファイル` で UTF-8 の文字を追加し、`--sizes 16 24` のように収録サイズを指定できます。`--latin` では Pillow 付属の欧文フォントを使います。色、文字幅、配置、サイズの選択は SUBLEQ が行います。未収録の文字やサイズ、領域超過はエラーになります。
- `convert.bin` は最大 420 文字のローマ字を確定して、かな漢字変換に渡します。読みの後に文節ごとの候補番号を 0 から指定できます。`--terms` は読み・表記・費用を空白で区切ります。`--ipadic` は EUC-JP の辞書ディレクトリ、`--dictionary ROM SHA256` は [lexicon](xang/lexicon.py) で作った辞書とダイジェストを受け取ります。辞書を指定しなければ読みを返します。ビルドした端末には辞書と字形が入るため、個人用の出力は配布しません。
- [Z3 検査](host/xang_check.hpp)は xang の組み立て時に、生成した命令列の各手順で、桁あふれがなければ次の番号、転送要求、レジスタが中間表現と一致することを調べます。`check` は保存済みの命令列を同じ方法で検査します。アプリの仕様全体、すべての入力での停止、転送処理の C 実装は証明の範囲外です。
- Python は初回の ROM 作成と開発・検証に使います。アプリを作るたびにアセンブラを作り直す必要はありません。`sh tools/check.sh` で再生成一致、改変検出、両 CPU の転送、拒否時の状態保持を検査します。

## xang アセンブラの自己再構築

xang アセンブラと [xan アセンブラ](xan/pack.xang) はどちらも xang で書いています。まず xang アセンブラを再構築し、その 2 世代目で xan アセンブラを組み立てます。

通常の `build-xang.sh` は、次の 3 本の [SUBLEQ バイナリ](../apps/xang/) を起点にします。

- [assemble.xang](xang/src/assemble.xang) が 2 段の呼び出しを制御します。片方でも失敗したら出力しません。
- [read.xang](xang/src/read.xang) がソースを読み、ラベルと式を解釈して中間表現を作ります。
- [emit.xang](xang/src/emit.xang) が中間表現を SUBLEQ の命令列に変換します。

[検査端末 xangc](host/xangc.cpp) は、指定ディレクトリから上の 3 本を読み込みます。ソースのバイト列をメモリに置き、CPU 実行ループを呼び、生成結果を Z3 で検査して保存します。構文の解釈と命令の選択は SUBLEQ が行います。端末にアセンブラの命令列は埋め込みません。

次の例は初回に開発用の Z3 ライブラリとデータを用意します。`z3` には `include/z3++.h` と `lib/libz3.so.4.15` があるディレクトリが入ります。以後はこのディレクトリと用意したデータを使い、Python なしで再構築できます。アセンブラ単体の再構築には辞書や字形も不要です。

```sh
work=$(mktemp -d)
z3=$(uv run --with z3-solver==4.15.4.0 --with pillow==12.3.0 python -B \
  -m tools.xang.package "$work/kit" --geometry-only)
mkdir "$work/seed"
for part in read emit assemble; do
    cp "apps/xang/$part.bin" "$work/seed/"
done
sh tools/build-xangc.sh "$work/host" "$z3"
sh tools/selfhost.sh "$work/host/xangc" "$work/seed" tools/xang/src "$work/gen"
diff -qr apps/xang "$work/gen/second"
sh tools/build-xang.sh "$work/bin" --kit "$work/kit" "$z3"
diff -qr "$work/gen/second" "$work/bin/images"
```

[selfhost.sh](selfhost.sh) は起点の 3 本から 11 本を作り、次にその出力の 3 本を読み直して同じソースから 11 本を作ります。世代間で差があれば停止します。上の `diff` では保存版とも照合します。通常の端末には 2 世代目を組み込みます。作業ディレクトリは毎回新しく用意します。

1 本だけ変更して試す場合は `"$work/host/xangc" "$work/gen/second" 入力.xang 出力.bin` を使います。[文法とメモリ配置](xang/README.md)も参照してください。自己再構築の範囲は xang の命令列で、C/C++ の検査端末、CPU 実行ループ、Z3、辞書・字形・ローマ字規則のデータは別に用意します。データの配置や内容を変更した場合はキットも作り直します。

## アプリのバイナリはどこから来るか

[`apps/`](../apps/) と [`samples/apps/`](../samples/apps/) に置くのは、機種をまたいで使える SUBLEQ バイナリです。作り方はプログラムによって違います。

- [xang の処理系](../apps/xang/)は [`.xang` のソース](xang/src/)から組み立てます。[開発用シェル](host/shell/os/)の入力や描画も xang で書いています。
- 三目並べなどのゲームは [arcade.py](arcade.py) が命令列を作ります。電卓本体の [calc.bin](../samples/apps/calc.bin) は Muse が生成した候補から [Z3 で検査](prove_calc.py)して選びました。入力と表示は [calc_ui.py](calc_ui.py) が作ります。

## ローカルの送受信

Linux で [2 本の制御プログラム](xang/peer.py)を試します。[作業メモリの配置](../docs/subleq-os.md#ローカル通信の待ち時間と入出力)に従い、各 XSQT に制御プログラム、受信部品、送信部品をこの順に入れます。初期状態はリトルエンディアンの符号付き 32 ビット整数 24 語で用意します。

```sh
work=$(mktemp -d)
cc -std=c11 -O2 -Iadapters/arch tools/host/peer_socket.c \
  adapters/arch/transfer.c tools/host/reference_loop.c -o "$work/peer"
"$work/peer" offer.xsqt listen.xsqt initial.bin
```

Arm64 では参照用の C ファイルを `adapters/arch/arm64/run.S` に替えられます。2 番目の引数に `-` を指定すると標準入力の接続済み Unix `SOCK_SEQPACKET` を使います。標準出力の各行はプロセス番号と作業メモリの 24–35 番です。外部ネットワークを使いません。信頼できる命令表だけで試します。

## バイナリだけで組む版

[機種別の実行器とドライバ](../adapters/README.md#バイナリだけで組む版)を使って、三目並べのサンプルを動かします。次のコマンドは未作成のディレクトリに 2 ファイルを出力します。組み立てに必要なのは Python 標準ライブラリとリポジトリのバイナリだけです。テストでは Unicorn と QEMU の UEFI も使います。

```sh
uv run python -B -m tools.raw images
uv run --with unicorn==2.1.4 python -B -m unittest discover -s samples/tests -p 'test_raw*.py' -v
```

- `images/tab5-ram.bin` は Tab5 の ESP32-P4 に RAM ロードするための試作です。**フラッシュには書き込まないでください。** USB Serial/JTAG から入力と出力を行います。液晶やタッチを使う [Pocket Arcade](../adapters/boards/tab5/README.md#pocket-arcade) は別のビルドです。
- `images/BOOTAA64.EFI` は UNO Q 向けの Arm64 UEFI アプリです。テストは一時ディレクトリの仮想ディスクから起動します。開発機の Debian や起動設定は変更しません。

初期表示は `.........1` です。左上から右下へ 1〜9 を割り当て、数字を 1 つ入力するたびに盤面を左上から 9 文字で返します。末尾は次の手番 1（X）または 2（O）、勝者 X または O、引き分けは = です。例えば 1 → 4 → 2 → 5 → 3 で `XXXOO....X` です。0 でリセットし、# で終了します。UNO Q はファームウェアに戻り、Tab5 はリセットを待ちます。

## Tab5 の液晶版

基板 v3 用の [Pocket Arcade](../adapters/boards/tab5/README.md#液晶とタッチのバイナリ版) を作ります。このサンプルの組み立てには [panel.py](panel.py)、[登録一覧](panel_apps.py)、Python 標準ライブラリと保存済みのバイナリだけを使います。出力先には新しいファイル名を指定します。

```sh
uv run python -B -m tools.panel panel.bin
uv run python -B -m tools.panel --ram panel-ram.bin
uv run python -B -m tools.panel_probe panel-test-ram.bin
uv run --with unicorn==2.1.4 python -B -m unittest discover -s samples/tests -p 'test_panel*.py' -v
```

電卓の再検査は次の 2 行で行います。学習と生成は開発時にだけ行うため、再検査にモデルや学習用 GPU は不要です。

```sh
uv run --with unicorn==2.1.4 python -B -m unittest discover -s samples/tests -p 'test_calc*.py' -v
uv run --with z3-solver==4.15.4.0 python -B -m tools.prove_calc
```

- `panel.bin` は既存のブートローダーが読み込むアプリのみです。フラッシュ全体のイメージではありません。対象機、パーティション配置、退避した内容を確認してからアプリ領域だけを更新します。起動検査用の `--trace` は USB に転送回数や座標を出します。通常版に診断出力は含めません。
- `panel-ram.bin` と `panel-test-ram.bin` は ROM の RAM ロード専用です。**フラッシュには書き込まないでください。**
- 起動経路による違いを調べる場合だけ、`uv run python -B -m tools.panel_probe --flash panel-test-flash.bin` で 3 セグメントの診断版を作ります。[自動入力](panel_probe.py)は CALC から始まり、最後に HOME へ戻ります。指で操作するには通常版に戻します。[旧版の実機記録](../samples/tests/fixtures/tab5/README.md)と画面の照合は検査コマンドに含まれます。

### 表示順を指定する

`uv run python -B -m tools.panel sorted.bin --menu rise lights lines calc` で、RISE を先頭にしたイメージを作ります。[登録一覧](panel_apps.py)の全 ID を 1 回ずつ指定します。標準版で省略すると保存済みの画面と入力処理を使います。指定するとメニュー画像とタッチ判定を再生成します。既定の順を指定すると通常版と同じバイト列になります。

ID は `samples/apps/<ID>.bin` の入口に対応し、登録順が処理の番号、表示順は画面上の位置を決めます。形式は XSQT 第 1 版（可変長、24 セル）で、必要な入出力はタッチと液晶です。重複、未対応の版・入出力、登録にない入口や不正な命令は組み立て時に拒否します。起動時はキー 0 で初期化し、入力ごとに操作と再描画を行い、HOME でメニューに戻ります。アプリの作業領域は次の起動で再利用し、終了時に破棄します。アプリごとの状態保存や任意の外部プログラムの読み込みは扱いません。

### ゲーム 3 本に CALC を加える

開発 PC で同じソースから次の 2 版を作ります。RAM ロード専用です。**フラッシュには書き込まないでください。**

```sh
uv run python -B -m tools.panel --ram three-ram.bin --games-only --menu rise lights lines
uv run python -B -m tools.panel --ram four-ram.bin --menu rise lights lines calc
```

`--games-only` では 4 枠目の登録行をゼロにし、CALC の命令列を省いて背景だけを描きます。この 3 本版（`--trace` なし）は CALC の命令ファイルを読みません。4 本目を加えるには、この指定を外し、表示順にも `calc` を加えてください。[CALC の 3 本](../samples/apps/)を組み込み、操作・入力・表示の入口を登録します。メニューのタッチ判定（SUBLEQ）と画像を再生成します。Tab5 の機械語、ドライバ、周辺機器用データは同一です。枠の拡張や実行中の追加は扱いません。

上の `test_panel*.py` で[イメージの差分](../samples/tests/test_panel_apps.py)と[RV32I の実行](../samples/tests/test_panel.py)を検査します。RAM 版は順に 84,352、103,488 バイトです。3 本版の空き枠を押しても起動せず、4 本版では CALC で `12 + 7 =` などを操作し、HOME から LIGHTS に移って 1 手進めました。各入力後に状態と画面を参照実行と照合し、登録表、配置表、全命令列の保持を確認しました。通常のフラッシュ用ファイルは 103,536 バイトです。今回の比較は開発 PC 上で行い、実機の指操作と表示は未確認です。

## 機種別の検査

- [DGX Spark](../adapters/boards/spark/README.md#起動と検査) は `uv run python -B -m unittest tests.test_inference_image -v` で検査します。KVM を利用できる Arm64 環境では、仮想 CPU を 1 個と 4 個に設定して標準の起動検査と模擬推論を実行します。モデルの重みは不要です。
- [Arm64 の仮想機](qemu/README.md)は `sh tools/build-virt.sh xos.elf` でビルドします。[起動試験](../tests/test_virt.py)では成功時の無出力と破損時の `!` を確かめます。
- [UNO Q](../adapters/boards/uno-q/README.md) は `sh tools/build-efi.sh xos.efi` でビルドします。[UEFI 試験](../tests/test_efi.py)は終了状態を確かめます。
- [Tab5](../adapters/boards/tab5/README.md#開発-pc-で通常版をビルドする) は ESP-IDF で標準版を作れます。タッチで遊べるゲーム 3 本は `-D XOS_ARCADE=ON` を指定した場合だけ組み込みます。

## DGX Spark で SUBLEQ 推論を実行する

[llama.cpp で Muse に質問する](#llamacpp-で-muse-に質問する)場合は、開発 PC の `llama-server` がモデルを実行します。ここでは [DGX Spark 用の起動手順](../adapters/boards/spark/README.md)に従い、xangiOS の SUBLEQ 命令表で Muse Glimmer 1.5 30B のテキスト推論を実行します。どちらを使うかは起動するコマンドで決まります。

`pack --spark` で組み立てた xangiOS を KVM で起動すると、Arm64 のゲストが SUBLEQ を実行します。`--spark --cuda` を指定すると、並列区間をホストの GPU で実行する `spark-gpu` も使えます。ゲストを起動せずに開発 PC で実行する場合は `cpu` または `--cuda` で追加される `gpu` を使います。

入力の 16 位置で重みの読み出しを共有するには、ビルド時に `--spark --cuda --prefill-batch 32 --compact-prefill` を指定します。[常駐実行の手順](../adapters/boards/spark/README.md#重みを保持して続けて質問する)では、重みの一部を CUDA の固定メモリに置く方法と回答の照合例を紹介します。BF16 から変換した重みは値を保ったまま行列ごとに 10 ビットか 12 ビットで格納します。起動時に `XOS_PACK_BITS=12` を指定すると、この辞書の番号を 12 ビットに固定します。Q4_K から変換した行列には[別の圧縮方式](../adapters/boards/spark/README.md#生成候補の検証)を使います。

この設定では、投影後の正規化、残差の加算、次の正規化を位置ごとにまとめて処理します。先頭から 1,024 位置の範囲では、4 位置以上のまとまりで履歴を一括走査できます。空きを埋めるために複製した入力は履歴に書き込みません。

既定では 1 トークンずつ生成します。`--prefill-batch 16 --draft-batch 16` で組み立てると、SUBLEQ が確定済みの生成 ID から次の候補を作って検証します。`--draft-batch` は 1〜16 かつ `--prefill-batch` 以下で、既定値は 1 です。

- 0〜999 の単一トークンの数が同じ区切りで並ぶ場合は、直近 3 数の差が一定なら続きを予測します。
- 末尾の 8 ID と同じ並びが 64 位置以内にあれば、過去の続きをコピーします。周期が 4 以下のときは末尾の 4 ID を使います。`--ids-only` ではコピーだけを使います。
- 候補は先頭から順に通常の最大値選択と照合します。不一致なら本体が選んだ ID から再開します。候補がないときと KV の保存先が折り返した後は、逐次生成に戻ります。

開発用 Spark で DFlash2 の候補を木に並べて検証するには、テキスト用の `pack` に `--spark --cuda --muse-q4-k "$GGUF" --compact-prefill --prefill-batch 32 --draft-batch 16 --proposal-tree --text-stop 200008` を指定します。入力のバッチ数には 16 も選べます。次の例で `IMAGE` は出力先、`GGUF` は組み立てに使った重み、`DRAFT` は同じモデル用の DFlash2 GGUF です。信頼できるローカルファイルと CUDA 対応の PyTorch を使ってください。候補用の行列と KV に使うメモリは常駐上限に含まれません。

```sh
XOS_RESIDENT_MIB=39000 XOS_DEVICE_MIB=39000 XOS_PIN_MIB=0 TRACE=1 \
  uv run --with torch==2.13.0 --with numpy==2.5.5 python -m tools.host.inference.proposals \
  "$IMAGE" "$GGUF" "$DRAFT" 336
```

標準入出力は [Spark の常駐実行](../adapters/boards/spark/README.md#重みを保持して続けて質問する)と同じ XSR1 形式です。起動時に候補用の重みを変換し、質問ごとに履歴を消します。[開発ホストの Python と PyTorch](host/inference/proposals.py) が候補を最大 15 個作り、[SUBLEQ の命令列](inference/tree.py)が候補を検証して出力 ID を決めます。生成時間には候補の計算と転送も含めます。このイメージを `spark-gpu` で直接起動すると、候補が届かないため逐次生成します。通常の逐次生成と、確定済みの ID から候補を作る方式では PyTorch を使いません。

`XOS_DEVICE_MIB` で圧縮行列を CUDA デバイスメモリに置く上限を MiB 単位で指定できます。既定の 0 ではホストに置きます。常駐版で `TRACE=1` を指定すると、最初のトークンを選ぶまでの時間とその後の生成時間を確認できます。Muse の投影後の正規化では二乗和を複数のセルで集計します。この修正を使うには、実行器と命令表を作り直してください。

## モデルを選んで SUBLEQ で推論する

開発機で手元のモデルを一度組み立てると、同じ実行ファイルとイメージで、入力・生成数・文脈長・モデルを実行ごとに変更できます。リトルエンディアンの64ビット Linux、OpenMP 対応の GCC、Python 3.10 以降、uv を使います。以下では Muse のディレクトリを `SNAPSHOT` に設定し、出力先には未作成のディレクトリを指定します。通常の基板用ビルドには含めません。

```sh
image="$PWD/local-inference"
uv run --with tokenizers==0.23.3 python -B -m tools.host.inference.pack "$SNAPSHOT" --out "$image"
export OMP_NUM_THREADS=10 OMP_WAIT_POLICY=passive
printf '東京' | "$image/cpu" "$image" text 1 65536 muse_glimmer
printf '東京' | "$image/cpu" "$image" encode 1 auto
printf '11196' | "$image/cpu" "$image" decode 1 auto
printf '200000' | "$image/cpu" "$image" ids 3 auto
```

- [pack](host/inference/pack.py) が `config.json` と BF16 重みのヘッダーを読み、定数表、辞書、命令列、メモリの接続を `program.xsi` にまとめます。重みは `model.safetensors` または `model.safetensors.index.json` に記載された分割ファイルへのリンクで参照します。元のファイルはそのまま保持し、生成物や重みは配布しません。ID 入力専用なら `--ids-only` を指定でき、tokenizers は不要です。
- 実験用の `--muse-q4-k "$GGUF"` は Muse Glimmer 1.5 30B のテキスト用 Q4_K（GGUF v3、32 バイト境界）専用です。上の `pack` コマンドに追加し、対応する BF16 スナップショットを 1 個指定します。そこから `config.json` と `tokenizer.json` を読みます。`--ids-only` とは併用できません。テキスト用の依存ライブラリと GCC（`_Float16`、OpenMP）でオフライン変換します。CPU と `--spark` の KVM で使う `source-0` は約 52 GiB です。変換後の実行器は元の GGUF を参照しません。DFlash2 で候補を作る場合は、起動時にも元の GGUF が必要です。投影は符号付き Q15、出力層は Q13、埋め込みと正規化係数は BF16 で、生成結果は BF16 版と異なる場合があります。
- 実行形式は `cpu IMAGE MODE COUNT LIMIT [MODEL]` です。`text` は標準入力の UTF-8 テキストから指定数を生成し、生成部分だけを復号します。`ids` はカンマ区切りの ID を読み、空白区切りで生成 ID と最終最大スコア（小数部16ビット）を出力します。`encode` と `decode` は変換だけを行い、生成数と上限は使いません。チャット書式や開始トークンは自動追加しません。既定では終了トークンを含めて指定個数まで生成します。テキスト用に `--text-stop ID` を指定して組み立てると、その ID を選んだ時点で終了し、終了 ID を除いて復号します。
- 追加のモデルは `pack "$SNAPSHOT" "$RNN_SNAPSHOT" --out "$image"` のように型ごとに1個指定します。実行時の `auto` または省略時は先頭のモデルを使います。再帰型モデルを選ぶ例は `printf '0,2' | "$image/cpu" "$image" ids 6 auto xos_rnn` です。文字変換に対応するのは Muse です。入力数 + 生成数 − 1 が指定した上限を超えると、入力を切り捨てずに中止します。上限の `auto` はモデル設定を使います。

### 実行時の分担

テキスト推論の命令表は、ビルド時に Python で組み立てます。`pack --spark` は SUBLEQ の命令列、配線、定数を `program.xsi` に保存します。[推論コードの読み方](host/inference/README.md#推論コードの読み方)では、共通の演算とビルド時に加わる命令列の両方をたどれます。

[入力処理](inference/boot.py) がモデル名を照合し、[文字の分割](inference/split.py)、[BPE と復号](inference/bpe.py)、入力数と生成数の検査を SUBLEQ で行います。[共通の生成処理](inference/core.py) の SBQ3 転送表は組み立て時だけ使います。[命令列への変換](inference/lower.py) で行と列の反復、番地、転送、分岐を SUBLEQ に展開します。[演算用の命令列](../apps/inference/) が内積、位置更新、同点時に先頭を選ぶ最大値探索などを行い、選んだ ID が次の入力になります。

高速版を使うには、新しい出力先にもう一度 `pack` してください。条件が合うと投影の積和を 512 列ずつ処理します。ビルド時に短い SUBLEQ 命令列の組を展開し、起動時に命令と配線が一致した箇所だけで使います。`TRACE=1` で一致数を確認できます。[比較手順](../adapters/boards/spark/README.md#実行時間と照合方法)の `pack --interpret` では命令を 1 つずつ解釈します。`--compact-prefill` と `--proposal-tree` はどちらも `--interpret` と併用できません。

[GPU 実行器](host/inference/gpu.cu)は、拡張子が `.cuh` の CUDA C++ ヘッダーをビルド時に取り込みます。例えば [整数の積和](host/inference/integer.cuh)では、命令列と配線を照合した区間を GPU の行列積命令でまとめて計算します。値の範囲を保証できない場合は元の命令列に沿って再検査します。[推論の実行手順](host/inference/README.md#繰り返す命令列の実行)に照合条件をまとめています。

[開発機の実行器](host/inference/machine.c) は XSI1 と XSI2 のイメージを検査し、メモリを割り当て、各ブロックの前後で指定された端子とセルをつなぎます。各命令列は24セルを使い、内部の分岐は前方だけです。次のブロックに進む場合以外は、次の番地を現在の命令列のセルから取ります。並列実行時は各 CPU に番号と総数を渡します。Arm64 では既存の機械語ループを使います。`--cpu portable` で汎用 C 版を選べます。組み立てた実行器を直接起動する場合、推論時に Python や外部 API は使いません。固定小数点の近似で予測が変わる場合があります。範囲外の番地や減算の桁あふれを検出すると途中の出力を破棄します。信頼できるイメージだけを使います。`XOS_WATCHDOG` で CPU ごとの実行ブロック数に上限を設けられます。

- [Muse Glimmer 1.5 30B](inference/models/muse.py) のテキスト部分は `muse_glimmer` です。52層のうち39層で直近2,048位置を循環利用し、13層で全履歴を保持します。全履歴を扱う計算時間には長さの二乗に比例する部分があります。上限はモデルの `text_config.max_position_embeddings` です。検査した構成では1,048,576位置で、作業用 RAM の見積もりは28,109,194,500バイトです。重み、固定表、実行器は別に必要です。
- [再帰型モデル](inference/models/rnn.py) の `xos_rnn` は別の構成を検証する小型の言語モデルです。設定は `hidden_size`、`vocab_size`、`max_position_embeddings` を使います。隠れ幅を H、語彙数を V として、`embedding.weight` と `lm_head.weight` は V 行 H 列、`recurrent.weight` は H 行 H 列です。初期状態はゼロです。各位置で前の状態に再帰行列を掛け、埋め込みを足し、負値をゼロにします。[試験](../tests/test_inference_models.py)は3語の重みを一時生成します。

モデルの追加時は [Model](inference/model.py) と `Graph.position`、`Graph.project` を実装し、[対応表](inference/models/__init__.py)に登録します。各層の履歴は別々のメモリ領域に置き、領域内の語番地を符号付き32ビットに収めます。実行器はモデルの上限まで仮想メモリを確保します。重み、固定表、文字変換用の領域はモデルの作業用 RAM に含めません。

### 検査

1行目は生成せずに入力長と重みを検査します。開発用の `run` と `text` は上限を `--context-length`、`XOS_CONTEXT_LENGTH`、Muse では旧設定 `MUSE_CONTEXT_LENGTH`、モデル設定の順で選びます。2行目は手元の辞書との比較です。3行目は軽量な計算で履歴の折り返しと生成を検査します。最後の2行はモデルなしで実行できます。Lean 4.28.0 と Z3 で入力の保持、生成数、履歴の分離、番地の計算と積和ループなどを検査します。実行器全体や全入力での数値精度は証明の対象外です。

```sh
uv run --with tokenizers==0.23.3 python -B -m tools.host.inference.text "$SNAPSHOT" --file prompt.txt --context-length 65536 --plan 32000
uv run --with tokenizers==0.23.3 python -B -m tools.host.inference.check_text "$SNAPSHOT" "$image" --prompt prompt.txt
uv run python -B -m tools.host.inference.longcheck "$image/cpu" --shape 5001 5000
uv run --with unicorn==2.1.4 python -B -m unittest discover -s tests -p 'test_inference*.py' -v
sh formal/inference/check.sh
```

## 共通の検査

Lean 4.28.0、uv、Python 3.10 以降、C/C++ コンパイラ、Clang、LLD、Arm64 用 GNU binutils、QEMU（Arm64）、UEFI ファームウェアを用意します。`XOS_EDK2` に `QEMU_EFI.fd` のパスを指定します。Clang は AArch64 と RV32I の両方が必要です。`uv` が検査用の Python ライブラリを取得します。

```sh
sh formal/executor/check.sh --negative
sh tools/check.sh
sh samples/check.sh
```

1. [実行器の検証](../formal/executor/README.md)は Lean の証明と両 CPU の機械語を検査し、改変したコピーの誤りも検出します。
2. [標準版の検査](check.sh)はプログラムの境界条件、両 CPU の実行結果、QEMU、xang、推論などを調べます。ここまでの検査は `samples/` がなくても実行できます。
3. [サンプルの検査](../samples/check.sh)は三目並べ、液晶の入出力、電卓の計算などを確認し、Z3 で電卓の入力・計算・表示を検証します。

開発リポジトリの GitHub Actions は手動実行のみです。公開用リポジトリでは main 向け PR と main への push でも実行します。対象リポジトリのチェックアウトで、検査するリモートブランチ名を `branch` に設定します。最初の 2 項目は `gh workflow run core.yml --ref "$branch"`、3 番目は `gh workflow run apps.yml --ref "$branch"` で実行します。

Docker を使う試験については、[開発用シェルの検査](#開発用シェルの検査)を参照してください。どの検査でも基板への書き込みは行いません。

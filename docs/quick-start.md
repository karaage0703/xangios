# xangiOS の Quick Start

[English](quick-start.en.md) · [README](../README.md)

Mac、Windows、Linux で [Node.js](https://nodejs.org/) 22 以上とブラウザーがあれば、xangiOS のシェルを動かせます。電卓やゲームを試すだけなら、Docker も AI のログインも不要です。

## 起動する

1. このリポジトリをクローンするか、GitHub の **Code → Download ZIP** を選んで展開します。
2. `start.mjs` があるフォルダでターミナルを開きます。
   - **Mac** ではターミナルに `cd ` と入力し、フォルダをドラッグして Enter を押します。
   - **Windows** ではエクスプローラーのアドレスバーに `powershell` と入力して Enter を押します。
   - **Linux** ではファイルマネージャーの「端末で開く」を選ぶか、端末で `cd` を使って移動します。
3. 次のコマンドを実行します。

```sh
node start.mjs
```

ブラウザーが開き、入力欄の上に **AI なし** と出れば準備完了です。開かなければ、ターミナルの `Open` に続く URL を開いてください。終了するときはターミナルで `Ctrl+C` を押します。次回は新しい状態で始まります。

Linux で `xdg-open` がない場合やブラウザーを自分で選びたい場合は、`node start.mjs --no-open` で起動し、表示された URL を同じ PC のブラウザーで開きます。

![AI なしで起動した画面の左に入力欄と右にアプリ一覧](images/desktop-local.png)

引数なしでは AI に接続せず、下書きも送信しません。電卓、三目並べ、`/source` によるソース閲覧、IME が使えます。

## Codex や Claude Code に起動を頼む

手順 3 を AI に任せる場合は、展開したフォルダを Codex または Claude Code で開いて、次のプロンプトを貼り付けます。

```text
この PC で xangiOS の通常版を起動してください。
start.mjs があるフォルダで Node.js 22 以上が使えることを確認し、
node start.mjs を引数なしで実行し、AI なしで起動してください。
サーバーを動かしたまま、Open の後に表示された URL と停止方法を教えてください。
ブラウザーが自動で開かなければ、その URL を開いてください。
起動できないときは、原因と解決方法を教えてください。
```

設定済みの AI で起動するには、プロンプトの 3 行目を「`node start.mjs muse.ai` を実行してください。」などに替えます。接続先に合わせて `muse.ai`、`codex`、`claude` から選びます。

## 最初の一手

入力欄に `/calc 80-12+3` を貼り付けて Enter を押し、電卓に **71** が表示されれば成功です。

続いて `/lines` で三目並べを開き、盤面の中央をクリックします。中央に X が入ったら、次は O の番です。`/panel` でアプリ一覧に戻れます。

## シェルの中で AI と話す

起動中なら `Ctrl+C` で停止します。[muse.ai の無料枠で試す](#muse-の無料枠で試す)場合は、先に接続を設定します。ログイン済みの Codex は `node start.mjs codex`、Claude Code は `node start.mjs claude` で起動します。

**Codex、Claude Code、muse.ai は、通常版も Docker 版も「AI変換」で始まります。** 入力中の下書きや変換中の文字もクラウドに送ります。下書きを送らずに使うには、入力前に「IME」を選ぶか `F3` を押します。

たとえば「三目並べで次はどこに置くといい？」と送ってみてください。

![左で会話しながら右で三目並べを操作する画面](images/desktop-shell.png)

横長の画面では左で会話しながら、右でアプリを操作できます。画像の会話にはテスト用の応答を使っています。

Codex と Claude Code は空欄でも書き出しの候補を求めます。muse.ai は文字を入力してから候補を求めます。

### Muse の無料枠で試す

[muse.ai](https://muse.ai/) には[利用上限つきの無料枠](https://www.meta.com/help/subscriptions/1021145227643680/)があります。Codex や Claude Code は不要です。ローカルで動く「Muse」とは別のクラウドサービスです。

1. [uv](https://docs.astral.sh/uv/getting-started/installation/) を用意し、`uv tool install muse-cli` を実行します。
2. **第三者製の muse-cli がブラウザーのログイン情報を PC に保存します。** 信頼できる場合だけ、Firefox で自分の muse.ai アカウントにログインし、[muse-cli の初回設定](https://github.com/nikships/muse-cli#log-in-once)を行います。認証情報を AI に渡さないでください。
3. `node start.mjs muse.ai --check` で `CLI login OK` が出たら、次のコマンドで起動します。

```sh
node start.mjs muse.ai
```

入力欄の上で **muse.ai** と **AI変換** を確認します。「こん」と入力して約 1 秒待つと、補完候補をリクエストします。入力補完でも無料枠を消費することがあります。送った下書きや会話履歴は muse.ai のチャットに残ります。

### アプリが動いても AI に接続できないとき

入力欄の上にあるモデル名を確認し、起動したのと同じターミナルでいったん `Ctrl+C` を押します。接続先に合わせて次のコマンドを実行します。

- Codex は `node start.mjs codex --check`
- Claude Code は `node start.mjs claude --check`
- muse.ai は `node start.mjs muse.ai --check`

`CLI login OK` はログイン確認の成功を示します。Codex では `Codex exec options OK` も確認してください。これは自己編集用の起動オプションを CLI が受け付けたという意味です。この診断では AI に質問を送りません。

上の起動コマンドで再起動し、新しい URL で「こんにちは」と送ってみてください。Codex で会話だけ成功する場合は、続いて `/rewrite 背景を黒にして` を試します。変更は `/undo` で戻せます。起動オプションのエラーが出たら、xangiOS を更新してから同じターミナルで `codex --version` と `node start.mjs codex --check` を確認します。

muse.ai で失敗したら、同じターミナルで `uv tool dir` と `uv tool list` を実行し、一覧に `muse-cli` があるか確認します。[muse-cli の設定](../tools/README.md#起動する)も確認してください。

Codex や Claude Code が見つからない場合は、このターミナルで `codex --version` または `claude --version` が動くか確認します。ログインを求められたら、Codex は `codex login` で ChatGPT を選び、Claude Code は `claude` を起動してログインします。診断を共有するときは、キーや認証ファイルの中身を貼らないでください。

## Docker なしでミニゲームを作る

通常版を `node start.mjs codex`、`node start.mjs claude`、`node start.mjs muse.ai` のいずれかで起動し、シェルの入力欄に貼り付けます。

```text
落ちてくる星をタップして得点するゲームを作って
```

起動検査を通るとゲームが開きます。星をクリックして得点が増えたら、「星が落ちる速度を半分にして」と続けてみてください。会話だけで終わったときは、依頼の先頭に `/rewrite ` を付けると直接編集を頼めます。

![左でゲームを依頼し右で星をタップして1点取った画面](images/desktop-app.png)

画面例では AI の応答に[テスト用の星のゲーム](../samples/apps/star.xang)を使いました。実際の見た目や動きは生成結果によって変わります。

- 「戻る」でゲームを閉じ、`/app` で再開します。`/source os/app.xang` でコードの冒頭を読めます。
- `/undo` で一つ前の版、`/factory` で最初の状態に戻ります。**サーバーを終了すると変更は消えます。**
- 通常版で変更できるのは、配色などの外観、定型の返信、ミニアプリ 1 本です。編集時には対象の設定やコードを選んだ AI に送ります。

## Docker 版でシェルを書き換える

入力処理やシェル本体のプログラムまで変更する場合は、Docker 版を使います。

Linux では Docker Engine または Docker Desktop、Mac と Windows では Docker Desktop を起動します。Windows では Docker と連携した WSL 内に Node.js 22 以上を用意します。ターミナル（Windows では WSL）で `docker info` が成功することを確かめ、リポジトリ直下で次を実行します。

```sh
sh tools/host/shell/quick-start.sh
```

このままなら AI なしで起動します。自己編集には、ログイン済みの CLI に合わせて末尾に `codex`、`claude`、`muse.ai` のいずれかを付けます。WSL では CLI のログインも WSL 内で行います。

初回はビルド環境をダウンロードします。`Open` に続く URL を開きます。AI を指定すると「AI変換」で始まります。下書きを送らない場合は、入力前に「IME」を選んでください。

AI を有効にしたら「この画面を DOS 風にして」と送ってみてください。変更後に `/undo` で前の版に戻せます。終了は `Ctrl+C` です。

[通常版と Docker 版の構成図](../tools/README.md#開発用シェルの構成) · [起動のトラブル対処](../tools/README.md#通常版を起動する) · [シェルの使い方](usage.md)

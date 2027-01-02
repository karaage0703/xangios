# xangiOS を使ってみる

[English](usage.en.md) · [設計思想](design.md) · [開発用シェルの起動手順](../tools/README.md#起動する)

Mac、Windows、Linux では [Quick Start](quick-start.md) の `node start.mjs` を実行すると、AI なしで起動します。Docker 版も引数なしなら AI に接続せず、下書きの送信やモデルの切り替えはありません。電卓、三目並べ、`/source`、IME が使えます。AI を有効にすれば、通常版で[ミニゲームを作ったり](#docker-なしでミニゲームを作る)、画面を変更したりできます。

横長のウィンドウでは、左に会話と入力欄、右にアプリが並びます。通常版と Docker 版では、起動直後に右の一覧から電卓、ライト、三目並べ、ハイローを選べます。`/panel` で一覧に戻ります。サンプルを省いた手動ビルドでは、右に自作アプリの一覧が出ます。`/app 1` のように番号を指定して開けます。

ソースを読むときは `/source` や `/source os/user.xang` と入力します。長いソースは右側をスクロールして読めます。「戻る」を押すと元のアプリや一覧に戻ります。

ウィンドウを狭くすると、同じ会話やゲームを縦画面で続けられます。会話の右上に「アプリに戻る」が出ているときは、そこを押してゲームや電卓を操作します。

[Factory で遊ぶ](#xangios-factory-で遊ぶ) · [AI と会話する](#ai-と会話する) · [ミニゲームを作る](#docker-なしでミニゲームを作る) · [Docker 版でシェルを書き換える](#docker-版でシェルを書き換える)

## 外部のミニアプリを開く

通常版では、別のリポジトリにある `.xang` ファイルを直接開けます。次の例では、付属の港の作例を検査してから起動します。

```sh
node start.mjs --check --app samples/apps/harbor.xang
node start.mjs --app samples/apps/harbor.xang
```

ファイル名は手元のパスに置き換えてください。`--check` は組み立て、起動、初回描画を確認して終了します。通常の起動でも同じ検査を行います。ブラウザーを自分で開く場合は `--no-open` を付け、表示された URL にアクセスします。

- 単体の `.xang` はシェル用のミニアプリ 1 本です。ASCII で 16 KiB までのファイルを起動時に一度だけ読みます。元ファイルの変更を読み込むときはサーバーを起動し直します。
- `.xang` と `.xapp` では内蔵の AI チャットはオフです。接続先の指定は併用できません。元ファイルへの書き込みや、同じフォルダのスクリプトの実行はありません。
- 「戻る」で画面を閉じても、同じタブで `/app` と入力すれば続きから再開できます。別のタブや再読み込みでは最初から動きます。

[港の作例](../samples/apps/harbor.xang)は、画面をタップすると止まり、もう一度タップすると動きます。描画には 4096 セルのメモリと 83 個のスプライトを使います。通常版と Docker 版で共通の[描画とメモリの指定方法](../tools/host/shell/README.md#ミニアプリのメモリとスプライト)を参照してください。

## xangiOS Factory で遊ぶ

[HTML ファイルをダウンロード](https://github.com/karaage0703/xangios-factory/releases/download/v0.1.0/xangios-factory-v0.1.0.html)してブラウザーで開きます。プレイヤーが入っているのでオフラインでも遊べます。島に工場を建てて、最初のザンギ（鶏の唐揚げ）を作ってみましょう。

左に島、右に 4 つの設備が表示されます。

![左に最初の島、右に＋の付いた4つの設備が並ぶ画面](images/factory-start.png)

1. 右の **＋** から設備を選び、島の空き地を押して **ここに決定**。養鶏場、製粉所、搾油所、フライヤーを好きな順に建てます。
2. **＋ つなぐ** で鶏肉、小麦粉、油をフライヤーにつなぎます。3 本の線が緑になれば準備完了です。
3. **ザンギを作る** で数量を 1 個にして **ザンギを揚げる** を押します。材料が育つまで待ち、**在庫1** になったら **出荷** で硬貨 4 枚を受け取れます。

**自動保存はありません。** タブを閉じる前に **保存** を押します。続きから遊ぶときは前回と同じブラウザーで同じファイルを開き、**読込** を 0.6 秒以上押して離します。ゲームの仕組みは[アプリ開発ガイド](app-development.md)で紹介しています。

### シェルから Factory を起動する

`tools/host/player/build.mjs` を含む XAZ4 対応の xangiOS を使います。シェルが動いていたら、ターミナルで `Ctrl+C` を押して止めます。

**対応する `factory.bin` が手元にある場合**は、`start.mjs` と同じフォルダに置き、`node start.mjs --app factory.bin` を実行して、**▶ xangiOS Factory** を押す手順まで進んでください。ソースから作る場合は次の手順で起動します。

1. [xangiOS Factory](https://github.com/karaage0703/xangios-factory) を開き、**Code → Download ZIP** で取得した ZIP ファイルを展開します。`player.json` が入っているフォルダの名前を **xangios-factory** に変更し、xangiOS のフォルダと同じ階層に置きます。
2. `start.mjs` がある xangiOS のフォルダでターミナルを開きます。

Node.js 22.16 以降、[uv](https://docs.astral.sh/uv/getting-started/installation/)、Noto Sans CJK Bold が必要です。フォントが[標準の場所](../tools/host/player/README.md#アプリを作る)にない場合は、環境変数 `XANG_FONT` にフォントファイルの絶対パスを設定します。

次のコマンドを順に実行します。`dist` がすでにあれば 1 行目は省けます。

```sh
mkdir ../xangios-factory/dist
node tools/host/player/build.mjs ../xangios-factory ../xangios-factory/dist/factory.bin
node start.mjs --app ../xangios-factory/dist/factory.bin
```

次回から同じファイルで遊ぶときは最後の 1 行だけで起動できます。ターミナルは開いたままにします。ブラウザーが開かなければ、`Open` に続く URL を開いてください。

シェルで **▶ xangiOS Factory** を押すか、`/app` と入力すると島が開きます。

## 機器を替えても同じアプリを開く

Factory のように複数のプログラムと素材を 1 本のバイナリにまとめる手順は、[アプリ開発ガイド](app-development.md)を参照してください。

共通プレイヤーに対応した機器では、同じ `.bin` をそのまま使います。ブラウザーで使う[共通プレイヤー](../tools/player/README.md)は、`node tools/host/player/preview.mjs --player player.html` で一度作れば使い回せます。`player.html` を開き、**追加・更新** を押します。組み込み機器では機器側の読み込み手順に従います。画面の向きはアプリに記録されています。保存した状態は端末間で同期されません。

複数のアプリを使う場合は `node start.mjs --apps ../my-apps` で起動して **アプリ一覧** から選びます。Tab5 には同じフォルダーを USB で転送します。大容量のアプリは microSD の `/apps` からも開けます。[追加と更新の方法](../tools/host/player/README.md#複数のアプリを管理する)を参照してください。

`node start.mjs muse --app demo.bin` で普段の AI シェルにアプリが加わります。`muse` の部分は普段使うモデル名に替えられます。省略すると手動操作だけになります。`/apps` でアプリを確認し、`/app` または `/app demo` で開きます。**← シェル** または Esc で戻り、同じタブで `/app` を入力すると再開します。

`/app demo 四角を置いて` のように指示も入れられます。**AI への指示** から[シェルの AI に操作を任せる](../tools/host/player/README.md#モデルに操作を渡す)ことができます。画面に触れると自分に戻ります。[USB でホストに接続した対応機器](../tools/host/player/README.md#usb-で操作を渡す)でも同じように操作を渡せます。バイナリの実行に `--agent` は使えません。

## AI から操作して実行中のアプリを書き換える

通常版の `--agent` は、手元の AI やテストプログラムがアプリを 1 本だけ動かすための入口です。標準入力と標準出力に 1 行ずつ JSON を流します。シェルからモデルへの送信はありません。ブラウザーは同じ画面の閲覧専用です。まずは手で試せます。

```sh
node start.mjs --app samples/apps/island.xang --agent
```

[島の倉庫](../samples/apps/island.xang)の最初の応答で、`sequence` は 1、`state.observe` は在庫と累計出荷数の `[0,0]` です。次の行を順に入力します。全角に変換せず、各行の応答を待ってください。

```jsonl
{"action":"act","sequence":1,"values":[1]}
{"action":"source"}
{"action":"edit","sequence":2,"before":":make\nset r1 1+r1","after":":make\nset r1 3+r1"}
{"action":"act","sequence":3,"values":[1]}
{"action":"act","sequence":4,"values":[2]}
{"action":"undo","sequence":5}
{"action":"close","sequence":6}
```

最初の生産で在庫は 1 個です。生産量を 3 個に変え、もう一度生産すると 4 個になります。出荷すると `[0,4]`、変更前に戻すと `[1,0]` です。`undo` は書き換え直前のコードとメモリを 1 世代分復元します。その後の操作も取り消されます。

- `--agent` では、標準入力から `source` でソースを読み、`edit` で置換し、`undo` で復元できます。公開する値も変更できるため、信頼できる相手にだけ操作を任せてください。元ファイルは変わらず、終了時に変更は消えます。
- `{"action":"state"}` で最新の状態と番号を取得できます。`state` と `source` は番号を進めません。操作には直近の番号が必要です。古い番号、入力不正、実行失敗、変更案の検査失敗では、番号も状態も変わりません。
- `act` は `state.actionWords` 個の整数を渡します。`state.ticking` が真のときは `{"action":"tick","sequence":1}` のように 1 回分の時間を進められます。観覧や待機だけでは進みません。1 行の上限は改行を除いて 65536 バイトです。入力を閉じても終了できます。
- `edit` は指定した文字列が 1 か所だけにある場合に置換します。通常は実行中の状態を引き継ぎます。メモリ配置や任意の版番号 `# @state` を変えた場合は、新しい初期状態で起動し、応答の `state.restarted` が `true` になります。どちらも `undo` で編集直前に戻れます。[状態を引き継ぐ条件](../tools/host/shell/README.md#アプリの観測と操作)も参照してください。

## 複数の部品で動くアプリを試す

通常版では、入口になるプログラム、部品の一覧、データの容量を `.xapp` ファイルにまとめられます。[倉庫の作例](../samples/apps/warehouse/warehouse.xapp)は入力、在庫管理、描画を 3 本に分け、262144 個の倉庫を切り替えます。

```sh
node start.mjs --check --app samples/apps/warehouse/warehouse.xapp
node start.mjs --app samples/apps/warehouse/warehouse.xapp
```

左右の矢印で倉庫を選び、上のプラスで入庫、下のマイナスで出庫します。画面上部の数値が倉庫番号です。倉庫 0 から左に進むと最後の倉庫に移ります。別の倉庫に移っても在庫は残ります。タブを再読み込みすると初期状態に戻ります。

通常起動では、ソースと初期データを一時ディレクトリにコピーし、部品を初めて呼ぶときに組み立てます。`--check` は起動時に使わない部品もすべて組み立てます。データファイルを指定した場合は、その分のディスク空き容量が必要です。作例は空のページから始めるので 1 GiB のファイルは不要です。

### 在庫管理の部品だけを書き換える

```sh
node start.mjs --app samples/apps/warehouse/warehouse.xapp --agent
```

次の入力で、最後の倉庫に 1 個入庫してから、部品 1 の入庫数を 4 個に変更できます。

```jsonl
{"action":"modules"}
{"action":"act","sequence":1,"values":[1,262143]}
{"action":"source","module":1}
{"action":"edit","module":1,"sequence":2,"before":"set r2 1+r2","after":"set r2 4+r2"}
{"action":"act","sequence":3,"values":[1,262143]}
{"action":"undo","sequence":4}
{"action":"act","sequence":5,"values":[1,262143]}
{"action":"close","sequence":6}
```

`state.observe` は倉庫番号と在庫です。変更後は 5 個、復元すると 1 個、もう一度入庫すると 2 個になります。`modules` で返る配列の添字が部品番号です。`module` を省くと入口の 0 番を選びます。部品の並びとデータ容量は起動時に決まります。詳しくは[パッケージの仕様](../tools/host/shell/README.md#複数の部品とページを使う)を参照してください。

## AI と会話する

通常版と Docker 版の起動コマンドの末尾に `codex`、`claude`、`muse.ai` のいずれかを付けます。たとえば [muse.ai の初期設定](#muse-の無料枠で試す)が済んだら、通常版は `node start.mjs muse.ai` で起動します。

モデル名を押すか `F4` で Codex、ローカルの Muse、Claude Code、muse.ai を切り替えます。どちらの版でも、たとえば「画面クロにして」と送ると、背景を変更できます。`/undo` で元に戻せます。

Codex、Claude Code、muse.ai で起動すると「AI変換」が選ばれ、下書きや IME の未確定文字もクラウドに送ります。送信時には履歴、編集時には対象のソース（Docker 版では 1 ファイルの全文）や起動結果も渡します。muse.ai ではこれらが用途別のチャットに残ります。入力中の送信を止めるには、書き始める前に「IME」を選びます。[起動手順](../tools/README.md#起動する)で各サービスの設定を確認してください。

[最初のメッセージを送る](quick-start.md#最初のメッセージを送る)

起動手順のサンプル辞書を使って、日本語を入力してみましょう。「かな」のまま `dentaku` と打ち、「変換」「確定」の順に押すと「電卓」と入力できます。`←` と `→` で、入力中はカーソルを動かし、変換中は文節を選びます。`Backspace` は左側、`Delete` は右側の文字を消します。

Codex と Claude Code は空欄でも書き出しの候補を求めます。muse.ai は文字を入力してから候補を求めます。

### Muse の無料枠で試す

[muse.ai](https://muse.ai/) には[利用上限つきの無料枠](https://www.meta.com/help/subscriptions/1021145227643680/)があります。Codex や Claude Code は不要です。ローカルで動く「Muse」とは別のクラウドサービスです。

1. [uv](https://docs.astral.sh/uv/getting-started/installation/) を用意し、`uv tool install muse-cli` を実行します。
2. **第三者製の muse-cli がブラウザーのログイン情報を PC に保存します。** 信頼できる場合だけ、Firefox で自分の muse.ai アカウントにログインし、[muse-cli の初回設定](https://github.com/nikships/muse-cli#log-in-once)を行います。認証情報を AI に渡さないでください。
3. `node start.mjs muse.ai --check` で `CLI login OK` が出たら、次のコマンドで起動します。

```sh
node start.mjs muse.ai
```

入力欄の上に **muse.ai** と表示されます。「AI変換」では、入力の途中で約 1 秒待つと補完候補をリクエストします。入力補完でも無料枠を消費することがあります。送った下書きや会話履歴は muse.ai のチャットに残ります。下書きを送らずに使うには、入力前に **IME** を選んでください。

[最初のメッセージを送る](quick-start.md#最初のメッセージを送る)

### アプリが動いても AI に接続できないとき

入力欄の上にあるモデル名を確認し、起動したのと同じターミナルでいったん `Ctrl+C` を押します。接続先に合わせて次のコマンドを実行します。

- Codex は `node start.mjs codex --check`
- Claude Code は `node start.mjs claude --check`
- muse.ai は `node start.mjs muse.ai --check`

`CLI login OK` はログイン確認の成功を示します。Codex では `Codex exec options OK` も確認してください。これは自己編集用の起動オプションを CLI が受け付けたという意味です。この診断では AI に質問を送りません。

[接続先に合うコマンド](quick-start.md#シェルの中で-ai-と話す)で再起動し、新しい URL で「こんにちは」と送ってみてください。Codex で会話だけ成功する場合は、続いて `/rewrite 背景を黒にして` を試します。変更は `/undo` で戻せます。起動オプションのエラーが出たら、xangiOS を更新してから同じターミナルで `codex --version` と `node start.mjs codex --check` を確認します。

muse.ai で失敗したら、同じターミナルで `uv tool dir` と `uv tool list` を実行し、一覧に `muse-cli` があるか確認します。[muse-cli の設定](../tools/README.md#起動する)も確認してください。

Codex や Claude Code が見つからない場合は、このターミナルで `codex --version` または `claude --version` が動くか確認します。ログインを求められたら、Codex は `codex login` で ChatGPT を選び、Claude Code は `claude` を起動してログインします。診断を共有するときは、キーや認証ファイルの中身を貼らないでください。

## Tab5 のキーボード

[USB 接続の試験版](../tools/README.md#tab5-で開発用シェルを試す)では左に入力欄と候補、右に会話が並びます。`Ctrl+S` で左右を入れ替えます。切り替えは Tab5 内で完結し、再起動すると入力欄は左に戻ります。`TAB5 KEYBOARD` が表示されたら「AI変換」「かな」で `konn` と打ち、候補が出てから `Tab` で選び `Enter` で挿入します。もう一度 `Enter` で送信します。`Ctrl+J` で AI変換と IME、`Ctrl+L` でかなと英数を切り替えます。

「かな」をタップして「英数」に切り替えます。`/` は左端の `Sym` を押しながら、数字の `8` のすぐ下にある `*` を押します。[キー配列](https://docs.m5stack.com/en/tab5/Tab5_Keyboard)の右上に青で記された記号です。`/factory` を入力して `Enter` を押すと、シェルが標準版に戻ります。

空の入力欄で `Ctrl+D` を押すと下の依頼が入り、`Ctrl+U` で `/undo` が入ります。内容を確認して `Enter` で送信します。自己編集の対象は開発用シェルです。基板のファームウェアとキーの割り当ては変わりません。

## 自分の画面を書き換える

AI を有効にして、通常版か Docker 版のシェルに次のように頼みます。

> この画面を DOS 風にして。

新しい版が起動したら、同じ入力欄に次の指示を入れてみましょう。画面の見た目に加えて、入力に対する返事も変えられます。

```text
/rewrite 「合言葉」と入力したら「SUBLEQ」と返すようにして
```

変更後に「合言葉」と入力して、返事を確かめてください。新しい版の起動検査に失敗した場合は、元の版が残ります。

| 操作 | 結果 |
|---|---|
| `/version` | 変更履歴を表示します |
| `/undo` | 一つ前の版に戻します |
| `/factory` | 起動時の標準状態に戻します |

通常版では、外観の設定、定型の返信、タップやタイマーで動くミニアプリ 1 本を変更できます。作ったアプリは `/app` で再表示します。別のアプリに作り替えたら、`/undo` で前のアプリに戻せます。版は AI の接続先ごとに分かれます。同じ URL で再読み込みすると版は残り、会話とゲームの進行はリセットされます。サーバーを止めるとすべての変更が消えます。

`os/user.xang` などのシェル本体を編集するには [Docker 版](#docker-版でシェルを書き換える)を使います。一度に変更できるのは既存の xang ファイル 1 本です。「自己編集を試す回数を6回にして」と頼んだら、`/source os/a_control.xang` で `set r1 5` が `set r1 6` に変わったことを確認できます。回数は次の編集から変わります。

Docker 版で「DOS風にして」と頼むと、標準の配色から黒い背景と白・灰色の文字に変わります。色を自分で指定した場合は、その配色を保ちます。

Docker 版では、ミニアプリを 8 本まで保存できます。「左右のボタンで数を増減するカウンターを作って」のように頼むと、縦画面では上部、横画面では右側にアプリが開きます。別のアプリを作るときは「新しく作って」、今のアプリを改造するときは「このアプリの左ボタンを青くして」のように頼んでください。

`/apps` で一覧を表示し、`/app 1` や `/app 2` で切り替えます。`/app` は直前のアプリを開きます。切り替えても得点や計測値は残り、タイマーは表示中だけ動きます。再読み込みや編集、`/undo` で版を開き直すと、アプリはその版のソースから初期状態で始まります。

入力や自己編集ができなくなったら、同じブラウザーで `/?factory=1` を開きます。モデルを指定している場合は、元の URL に `&factory=1` を付けます。たとえば `/?model=muse&search=off&factory=1` です。AI や変更後の入力処理を使わずに、選んだモデルの起動先を初期版に戻せます。以前に保存した版は当時のファイルで動くので、新しいビルドを試すときにも使えます。

## Docker なしでミニゲームを作る

通常版を `node start.mjs codex`、`node start.mjs claude`、`node start.mjs muse.ai` のいずれかで起動します。シェルの AI に、落ちてくる星をタップして得点するゲームを作ってもらいましょう。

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

[通常版と Docker 版の構成図](../tools/README.md#開発用シェルの構成) · [起動のトラブル対処](../tools/README.md#通常版を起動する)

## 電卓と三目並べを試す

**サンプル版**で `/panel` を入力すると、[電卓とゲーム 3 本](../samples/README.md)が並びます。コマンドで直接開くこともできます。

- **三目並べ**　`/lines` を入力し、`/move 1`、`/move 4`、`/move 2`、`/move 5`、`/move 3` の順で打ちます。上の一列が X でそろい、先手の勝ちです。`/home` でホームに戻れます。
- **電卓**　`/calc 80-12+3` を入力すると、端末が計算して 71 と表示します。AI が有効なら「電卓で 80 から 12 を引いて 3 を足して」と頼むと、AI が依頼を解釈して電卓を使います。

## コンピュータの中をのぞく

電卓に 71 を表示したまま `/monitor` を入力してみましょう。実行中のバイナリは `calc.bin` です。モニターの **`05:71`** は、電卓の表示と同じ値が RAM のセル 5 に入っていることを示します。

<p>
  <img src="images/calculator.png" width="240" alt="80−12＋3 の答え 71 を表示した電卓">
  <img src="images/monitor.png" width="240" alt="実行モニターで calc.bin の RAM 24 セルを表示。セル 5 は 71、セル 8 は 2">
</p>

`08:2` は「計算結果を表示中」を表します。[セルの使い方](subleq-os.md#電卓の実行)はアプリごとに異なります。ホーム画面ではモニターは使えません。

標準版でも、`/source os/user.xang` でシェルの入力処理を読めます。「合言葉」の変更を試した方は、`/undo` の前後でソースを見比べてみてください。

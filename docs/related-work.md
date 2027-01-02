# xangiOS の先行研究と比較対象

[English](related-work.en.md) · [設計思想](design.md) · [命令セットを選ぶ基準](experiments.md)

**専属 AI が使う人に合わせて道具を作るとき、計算機のどこまでを変えると役に立つでしょうか。** [シェルの画面を書き換える](design.md#自分自身を書き換える-os)場合から CPU に命令を加える場合まで、それぞれの効果を分けて考えるために、先行研究を次の四つの問いで整理しました。

| 設計上の問い | 比較の手がかり | xangiOS での判断 |
|---|---|---|
| [使う人の手元に何を残すか](#personal) | Dynabook、Malleable Software、[Zero-App OS](#zero-app-os-と-xangios) | 画面や機器を替えても、記録と動く道具を引き継げますか |
| [AI に何を任せるか](#control) | Exokernel、Proof-Carrying Code、[PICK と TiCoder](#intent) | 本人の意図をどう確かめ、許可した範囲だけを更新しますか |
| [どの処理を命令にするか](#instructions) | Superoptimizer、[SUBLEQ](#subleq)、DreamCoder、命令拡張の研究 | 既存の命令を組み合わせる場合と比べて何を節約できますか |
| [AI の能力をどう測るか](#evaluation) | ISA-Bench、[命令の実行と生成](#learn-isa)、LoRA | 正しいプログラムを書けるか、正しく実行できるかをどう測り分けますか |

2026 年 12 月に調査しました。論文にはプレプリントを含みます。以下の表では原資料が示したことと、そこから導いた xangiOS の設計上の問いを分けました。開発者の報告値や制作例は、xangiOS で同じ効果が得られることを保証しません。

<a id="personal"></a>

## 使う人の手元に何を残すか

### 個人が所有する計算環境

| 原資料 | 対象 | 設計への示唆 |
|---|---|---|
| [Kay・Goldberg, Personal Dynamic Media](https://augmentingcognition.com/assets/Kay1977.pdf) | 個人が所有し、多様な知的活動に使うDynabookの構想 | 記録や道具を個人が長く使えることを出発点にします |
| [Urbit OS（公式文書）](https://docs.urbit.org/urbit-os/what-is-urbit-os) | Unix上の仮想マシンで動く個人用サーバーOS | 物理端末を替えても保つ状態を定義します |
| [Vulos（開発元の説明）](https://vulos.org/) | 自己所有の機器上にデスクトップと個人用AIを置き、ブラウザから利用します | 専用環境を所有する効果と、AI が内部構成を変える効果を分けます |

### 必要なときに作る画面とプログラム

| 原資料 | 対象 | 設計への示唆 |
|---|---|---|
| [Kay, Computer Software](https://worrydream.com/refs/Kay_1984_-_Computer_Software.pdf) | User Illusion（利用者がシステムの動作を予想するための理解） | 見た目が変わっても「閉じる」と「停止」の意味を保ちます |
| [Ink & Switch, Malleable Software（論考）](https://www.inkandswitch.com/essay/malleable-software/) | 利用者が日常的に道具を作り替える構想 | 本人が変更を修正・撤回できるかを問います |
| [Geoffrey Littの翻訳GUI（制作例）](https://www.geoffreylitt.com/2023/07/25/building-personal-tools-on-the-fly-with-llms) | 繰り返す対話をLLMで専用画面に変換します | 画面だけで要件を満たせる場合の比較対象にします |
| [Zero-App OS（実装）](https://github.com/alesha-pro/llm.asm/blob/eed379cc35ad46d69c94c9727f74a89e7938916f/06-zero-app-os/README.md) | 端末でアセンブリを生成・実行し、診断情報から修正します | [生成した道具をどの機器で使えるか](#zero-app-os-と-xangios)を比べます |

### Zero-App OS と xangiOS

[shi3z 氏の紹介記事](https://wirelesswire.jp/2026/12/95023/)が描く、必要な道具をその場で作り、使う人に合わせてコンピューターを育てる将来像は xangiOS と重なります。**Zero-App OS は端末内で x86-64 向けのプログラムを生成して実行します。xangiOS は CPU を替えても同じバイナリを使えることを重視します。** 例えば[三目並べ](../adapters/README.md#バイナリだけで組む版)の勝敗を判定する部分は、Arm64 と RV32I で同じバイト列を使います。

ここでは 2026 年 12 月 28 日時点の [llm.asm の 06-zero-app-os](https://github.com/alesha-pro/llm.asm/blob/eed379cc35ad46d69c94c9727f74a89e7938916f/06-zero-app-os/README.md) と配布モデル v2.1 を、[xangiOS の試作](subleq-os.md)と比較します。

| 観点 | Zero-App OS | xangiOS |
|---|---|---|
| 起動時にあるもの | カーネルとモデルを読み込み、ディスクなしで動きます。[組み込みデモ](https://github.com/alesha-pro/llm.asm/blob/eed379cc35ad46d69c94c9727f74a89e7938916f/06-zero-app-os/src/zapp_ai.asm#L4600-L4616)もあります | 標準版は個人用アプリなしで起動します。[サンプル](../samples/README.md)では PC で電卓とゲーム、Tab5 でゲームを試せます |
| AI が動く場所 | 端末内の x86-64 CPU で推論します。Linux や GPU を使わずに生成・修正します | DGX Spark の仮想マシンで [xangiOS 上の推論](design.md#xangios-上で-ai-を動かす)を確認しました。[単独起動](subleq-os.md#単独起動の合格条件)では、Linux を介さずに機器内で推論することを目指します |
| 依頼から実行まで | 160 × 120 の画面を 1 フレーム処理するアセンブリを生成し、内蔵アセンブラで機械語に変えて隔離実行します | Arm64 と RV32I で同じ SUBLEQ バイナリを実行できます。開発機では既存の部品をつなぐ方法と、[新しい命令列を生成して検査する](experiments.md#検証結果を学習に使う)方法を試しました |
| 間違いの見つけ方 | 実行時の例外や位置をモデルに返し、該当行を直します | 仕様と実行結果を照合し、[実行器](../formal/executor/README.md)を Lean と Z3 で検証します |

**モデルの役割**

- **Zero-App OS** は [MiniCPM5-2B](https://huggingface.co/openbmb/MiniCPM5-2B) を追加学習した [ZeroApp-2B v2.1](https://huggingface.co/alesha-pro/I-Deleted-Linux-ZeroApp-2B) を使います。開発者は教師あり学習に続き、[QEMU での実行結果を報酬にする学習（GRPO）](https://github.com/alesha-pro/llm.asm/blob/eed379cc35ad46d69c94c9727f74a89e7938916f/06-zero-app-os/train/config_v2_grpo.yaml)を行い、[ゲームと部分修正の例](https://github.com/alesha-pro/llm.asm/blob/eed379cc35ad46d69c94c9727f74a89e7938916f/06-zero-app-os/train/config_v21_sft.yaml)でも学習しました。端末上の部分修正で書き換えるのは生成したプログラムです。
- **xangiOS** では、[Muse Glimmer 1.5 30B](https://huggingface.co/meta-models/Muse-Glimmer-1.5-30B) の言語部分に LoRA を適用して命令列を生成しました。別の試作では [Qwen3-4B-Thinking-2507](https://huggingface.co/Qwen/Qwen3-4B-Thinking-2507) の量子化版を開発機で使い、日本語の依頼に対して聞き返すか、既存の操作をどう並べるかを選ばせました。製品に使うモデルは未定です。

**評価の読み方**

[配布元の公表値](https://huggingface.co/alesha-pro/I-Deleted-Linux-ZeroApp-2B)では、不具合のあるコードと診断情報を与えた最初の部分修正で 20 件中 18 件が合格しました。一方、73 件の依頼から生成し、[最大 6 段階の修正](https://github.com/alesha-pro/llm.asm/blob/eed379cc35ad46d69c94c9727f74a89e7938916f/06-zero-app-os/train/v2_eval_suite.py#L148-L178)を含めた成績は 24.7% でした。出発点も採点対象も異なります。ここでの比較は公開資料に基づき、モデルの再訓練や追試はしていません。

[QEMU の評価処理](https://github.com/alesha-pro/llm.asm/blob/eed379cc35ad46d69c94c9727f74a89e7938916f/06-zero-app-os/scripts/qemu_validator.py#L278-L339)は 60 フレームの動作、画素数や色数、入力への反応などを調べます。たとえば衝突時の得点が依頼どおりかは、別に期待値を用意する必要があります。[ゲームの教材](https://github.com/alesha-pro/llm.asm/blob/eed379cc35ad46d69c94c9727f74a89e7938916f/06-zero-app-os/scripts/build_v21_arcade_dataset.py#L214-L230)と[追加の検証 6 問](https://github.com/alesha-pro/llm.asm/blob/eed379cc35ad46d69c94c9727f74a89e7938916f/06-zero-app-os/scripts/build_v21_arcade_dataset.py#L337-L345)を照合すると、後者が参照する見本 5 種は学習側にもあります。これは 73 件全体に関する集計ではありません。

xangiOS でも、既知の処理を別の言い方で頼む場合と、初めての処理を作る場合で評価を分けます。ゲームなら、同じ入力列に対して盤面と勝敗が期待どおりに変わるかを確かめます。

<a id="control"></a>

## AI に何を任せるか

### 個別化と資源の保護

**個別化**は本人の目的に応じて動作を変えます。**多様化**は同じ動作を異なる実装で提供します。個別化がうまくいっても、それだけでは防御効果を推定できません。

| 原資料 | 対象 | 設計への示唆 |
|---|---|---|
| [Franz, E unibus pluram](https://www.nspw.org/papers/2010/nspw2010-franz.pdf) | 利用者ごとに異なるバイナリをコンパイラで生成し配布する提案 | 共通の設計欠陥や更新漏れを別に評価します |
| [Exokernel](https://pdos.csail.mit.edu/6.828/2018/readings/engler95exokernel.pdf) | カーネルによる資源の保護とライブラリOSによる管理を分離します | AI が選ぶ手順とは別に、実行量やメモリの上限をどこで守るかを決めます |
| [Necula, Proof-Carrying Code](https://homes.cs.washington.edu/~mernst/teaching/6.893/readings/necula-popl97.pdf) | 生成側が安全性の証明を添え、受け手が検査します | 変更が指定した対象に収まることと、計算結果の正しさを別々に確かめます |

### 既存の OS の動作を変える方法

| 原資料 | 対象 | 設計への示唆 |
|---|---|---|
| [BYOS](https://arxiv.org/abs/2503.09663) | LLM が要求に合わせてカーネル設定を選びます | 設定変更だけで得られる改善を測ります |
| [Polymorph](https://arxiv.org/abs/2611.23644) | AI が制御方針を作り、実行時には調整器がパラメータを更新します | AI による設計時の費用と、運用中にかかる負荷を分けます |

<a id="intent"></a>

### 具体例で仕様を確かめる

例えば「番号が一番大きい未完了の作業を完了して」と頼まれたとします。5 番を選んだ直後に 8 番が追加されたら、5 番を完了してよいでしょうか。最初に選んだ番号を優先するか、更新直前の一覧を優先するかで結果が変わります。こうして答えが分かれる例を使うと、どちらを意図したかを本人に確かめられます。

| 原資料 | 対象 | xangiOS への示唆 |
|---|---|---|
| [Prasad ら, Meaningful Human-in-the-Loop Checking of GenAI Synthesis for Restricted Languages（ECOOP 2026）](https://doi.org/10.4230/LIPIcs.ECOOP.2026.22) | **pick** は候補の違いが表れる例を作り、利用者の判断から候補を絞ります。正規表現、線形時相論理、アクセス制御方針で評価しました。 | 同じ依頼で更新される記録や操作の可否が変わる場面を選び、実行前に見せます。 |
| [Fakhoury ら, LLM-Based Test-Driven Interactive Code Generation: User Study and Empirical Evaluation（IEEE TSE 2024）](https://doi.org/10.1109/TSE.2024.3428972) | **TiCoder** は生成したテストの出力が正しいかを人に聞くか、人に期待する出力を入力してもらい、コード候補を絞ります。 | 確認した例を残し、AI が別の命令列を生成したときも同じ期待値で試します。 |

- [pick の表 4](https://drops.dagstuhl.de/storage/00lipics/lipics-vol372-ecoop2026/LIPIcs.ECOOP.2026.22/LIPIcs.ECOOP.2026.22.pdf#page=17) では、経理文書のアクセス制御課題で正しい方針を選んだ割合は、候補一覧だけで 40%、具体例と一覧で 66%、具体例だけで 70% でした（各群 50 人）。後の 2 群の間に有意差はなく、課題によっては一覧だけの場合とも有意差がありませんでした。
- [TiCoder の表 III](https://arxiv.org/pdf/2404.10100#page=8) では、プログラマー 15 人がコード候補を正しく判定した割合は、候補を直接見る条件で 40%、テストの出力を確認する条件で 84% でした。後者では本人が報告した認知負荷も下がりました。どちらの研究も xangiOS での効果は未測定です。

本人が選んだ例をテストに残します。次に、決めた仕様をバイナリが満たすかを[検証します](formal-verification.md)。仕様の解釈に対する本人の判断と、実装の正しさを確かめる証明はそれぞれ必要になります。

<a id="instructions"></a>

## どの処理を命令にするか

### 固定した命令セットでの探索と検証

| 原資料 | 対象 | xangiOS への示唆 |
|---|---|---|
| [Massalin, Superoptimizer](https://www.brinckerhoff.org/clements/2214-csc530/Files/massalin-1987.pdf) | 等価な短い命令列を列挙して探索します | 最短という主張には許した命令、メモリ、分岐条件を添えます |
| [Scaling up Superoptimization（LENS）](https://thakur.cs.ucdavis.edu/assets/pubs/mangpo_thakur_ASPLOS16.pdf) | 双方向探索と候補の絞り込み | 入力長や命令数を増やす際に探索時間と候補数を測ります |
| [AlphaDev（開発元の解説）](https://deepmind.google/blog/alphadev-discovers-faster-sorting-algorithms/) | 強化学習でソートなどの命令列を探索します | 全列挙と学習による探索の結果を区別します |
| [Stage0（実装）](https://github.com/oriansj/stage0) | 小さな初期バイナリからコンパイラを段階的に構築する試み | 最初から信頼するコードの量と、生成する命令列の長さを別々に扱います |

同じ加算でも、桁あふれで値を折り返す場合と、途中で一度でも範囲を超えたら拒否する場合では、正しい命令列が変わります。[計算途中の値と拒否時の状態](experiments.md#命令の種類を変えて比べる)まで条件をそろえてから、命令数や実行時間を比べます。

<a id="subleq"></a>

### 一種類の命令で動かす計算機と変換の正しさ

OISC は一種類の命令でプログラムを表現する計算機の総称です。SUBLEQ はその一例で、減算の結果が 0 以下なら指定した位置に分岐します。例えば、引き算の結果がちょうど 0 なら分岐し、1 なら次の命令に進みます。

| 原資料 | 確かめたこと | xangiOS への示唆 |
|---|---|---|
| [Mazonka・Kolodin, A Simple Multi-Processor Computer Based on Subleq（2011）](https://arxiv.org/pdf/1106.2593) | FPGA上に32ビットのSUBLEQプロセッサを28個実装しました。各プロセッサが使えるメモリは2,048バイトです | 入力の件数だけ命令を並べる方法と、同じ命令列を繰り返す方法で、必要なメモリを比べます |
| [Klemmerら, Formal Verification of SUBLEQ Microcode implementing the RV32I ISA（2022）](https://ics.jku.at/files/2022FDL_FormalVerificationSUBLEQMicrocode.pdf) | RV32Iの37命令に対応する手続きから9件の不具合を発見しました。一部の検証ではビット幅を縮小しました | 計算規則に加えて、実際の語長、メモリの位置、分岐先を検査します |

前者はハードウェアで実行できるか、後者は上位命令の意味を変換後も保てるかを調べました。AI が直接 SUBLEQ を書きやすいかは別の問いになります。

### SUBLEQ 上で自分自身を組み立てる

[SUBLEQ eForth](https://github.com/howerj/subleq) は、16 ビットの SUBLEQ 上で実行中の eForth に自身のソースを読み込ませ、新しい eForth のイメージを作ります。xangiOS では [xang アセンブラ](../tools/xang/README.md) が自身を含む 11 本のソースを組み立てます。どちらも、最初に動かせるバイナリを用意しておくのが出発点になります。

### 再利用できる操作と言語を育てる

| 原資料 | 対象 | 命令の選択と学習への示唆 |
|---|---|---|
| [DreamCoder](https://arxiv.org/abs/2006.08381) | 繰り返し現れる処理を言語に加え、その言語で探索を導くネットワークも学習します | 固定モデルに新しい仕様を渡す条件と、モデルも更新する条件を区別します |
| [LILO](https://arxiv.org/abs/2310.19791) | 合成したコードから共通処理を抽出し、名前や説明を付けて再利用します | 説明文の質や長さを揃えます |
| [Voyager](https://arxiv.org/abs/2305.16291) | 課題に応じて実行可能なスキルを蓄積・検索します | 過去のコードを再利用するだけの条件を用意します |
| [LLMs as Tool Makers](https://arxiv.org/abs/2305.17126) | 道具を作るモデルと使うモデルを分けます | 設計者と利用者が同じモデルの場合と入れ替えた場合を比べます |
| [ilo（言語の設計方針）](https://docs.rs/crate/ilo/latest/source/MANIFESTO.md) | AIエージェントが消費するトークンの削減を目指します | 記法の短さに加え、説明、修正、再試行を含む総量を測ります |

### 命令の選定からハードウェアの実装まで

命令セット（ISA）はプログラムから使える操作を定めます。マイクロアーキテクチャは、その操作を内部でどう実行するかを定めます。どちらを変えたかで測定対象が異なります。

| 原資料 | 変更・評価したもの | xangiOS での比較 |
|---|---|---|
| [Tempestiらのハードウェアとソフトウェアの共進化](https://www-users.york.ac.uk/~gt512/BIC/tempesti06.pdf) | 構成可能なプロセッサとプログラムを一緒に進化させます | プログラムだけを変えた場合と比べます |
| [ARISE](https://arxiv.org/abs/2508.07725) | アセンブリのパターンからRISC-V拡張を生成します | 出現頻度や命令数を基準にした選定と比べます |
| [CIDRE](https://arxiv.org/abs/2509.15782) | 高負荷箇所から独自命令を提案し実装費用も評価します | 実行回数と実装の負担を併記します |
| [Chip-Chat](https://arxiv.org/abs/2305.13243) | 技術者とLLM が8ビットCPUを共同設計し製造工程へ設計を提出します | 誰が仕様を決め、誰が実装したかを記録します |
| [AGON](https://arxiv.org/abs/2412.20954) | ISA文書から中間表現を介してプロセッサを設計します | 命令の意味と実装の選択を分けます |
| [LACE](https://arxiv.org/abs/2608.02915)・[実装](https://github.com/UMN-ZhaoLab/LACE) | 自然言語の拡張仕様からRISC-Vの回路記述を変更し検証します | 命令を選ぶ能力と仕様通りに実装する能力を別々に測ります |
| [CHIA](https://arxiv.org/abs/2606.27350) | AIを使うハードウェア・ソフトウェア協調設計の実験基盤 | 候補ごとの評価環境と計測手順を固定します |
| [NEVA](https://arxiv.org/abs/2611.33346) | マイクロアーキテクチャの制御方針を自然言語で探索します | 内部の高速化と、AIにとっての命令の使いやすさを分けます |

<a id="evaluation"></a>

## AI の能力をどう測るか

### 未知の命令体系を使う課題

| 原資料 | 対象 | xangiOS への示唆 |
|---|---|---|
| [ISA-Bench](https://arxiv.org/abs/2609.22878) | 制約の異なる計算機でのコード生成を評価します。[付録のSIC-1](https://borowiecki.dev/pdf/2609.22878#page=22)はゼロ終端の数列を扱います | 固定長の合計と区別し、方針、構文、実行結果を別々に採点します |
| [KernelCraft](https://arxiv.org/abs/2603.08721) | 新しいアクセラレータ向けの低レベルな計算コードを生成・最適化します | 正しく動く割合と実行効率を分けて報告します |
| [The Best Programming Language for Tokenmaxxing](https://arxiv.org/abs/2607.22807) | 同じモデルでも言語によってトークン消費が変わることを分析します | 課題難度を揃え、生成から修正までの総量を比べます |
| [Is This LLM Library Learning?](https://aclanthology.org/2026.eacl-long.163.pdf) | 調査した3方式が計算費用を揃えると単純なプロンプトを一貫して上回れませんでした | 道具を作る費用を含め、同じ予算を再試行に使う条件も置きます |

<a id="learn-isa"></a>

### 命令を実行する AI と命令を書く AI

同じ SUBLEQ を使っても、入力が「現在のメモリと命令位置」なら次の状態を予測する課題になります。入力が「二つの値を足して」なら正しい命令列を組み立てる課題になります。二つの課題では、必要なデータも、何を失敗と数えるかも違います。

| 原資料 | モデルの役割 | xangiOS で確かめること |
|---|---|---|
| [Giannouら, Looped Transformers as Programmable Computers（ICML 2023、補題4）](https://proceedings.mlr.press/v202/giannou23a/giannou23a.pdf) | 反復実行するTransformerでSUBLEQを実現する構成を示します | 実行できる構成が存在することと、学習でその規則を獲得できることを分けます |
| [Papailiopoulos, Can You Train a Computer?](https://papail.io/blog/can-you-train-a-computer/)・[公開実装のRound 2](https://github.com/anadim/subleq-transformer) | 約488万パラメータのモデルで、符号付き8ビット・32セルの状態が1命令でどう変わるかを学習します | 1ステップの正解率と、予測結果を繰り返し入力して停止まで正しく進んだ割合を両方測ります |
| [SuperCoder](https://arxiv.org/abs/2505.11480) | 正しさと実行速度を報酬に入れ、既存のアセンブリを最適化するモデルを強化学習します | 上位命令を使うと書きやすくなるか、正解したプログラムが速くなるかを別々に測ります |
| [LoRA](https://arxiv.org/abs/2106.09685)・[QLoRA](https://arxiv.org/abs/2305.14314) | 元の重みを固定し、小さな行列を追加して学習します。QLoRAは元の重みを4ビットに量子化します | 学習前後で元の重みと数値精度をそろえ、量子化による変化を区別します |

公開実装の Round 2 で作者が報告した結果は、単一ステップで3,682件すべて正解、複数ステップの割り算で16件中15件、平方根で20件中19件でした。前者のテストに全問通っても、任意のプログラムを正しく実行できる保証はありません。これらは作者の測定で、xangiOS での追試はまだ行っていません。

DreamCoder は命令とモデルの両方を更新します。xangiOS では、命令を追加しただけでも得られる改善を先に測ります。そのうえで、同じ命令を使えるモデルに追加学習を施すと、別の依頼にも効果が及ぶかを調べます。

## 設計に反映するときの判断基準

1. **個人に合わせる効果**　同じ操作が誰にでも役立つなら共通機能の候補にします。人によって有効な操作が異なる場合は、新しい課題でも本人向けの操作が役立つかを確かめます。
2. **AI に合わせる効果**　利用者の履歴を固定し、道具を作るモデルと使うモデルを入れ替えます。どのモデルでも同じ操作が優れるなら、AI が自分で設計したことによる効果とは言えません。
3. **実行器を変える効果**　[同じ処理を既存の命令に展開する場合と専用命令で実行する場合](experiments.md)で、答えとエラー時の状態が一致するかを確かめます。実行時間、実行器を含むサイズ、検証の手間を比較し、利点が小さければ既存の命令を使います。

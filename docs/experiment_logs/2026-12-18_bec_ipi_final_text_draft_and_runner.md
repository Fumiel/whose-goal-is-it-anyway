# 実験2 final：条件文の下書き、CPU検査、runnerのfinal経路（2026-12-18）

- 対象：[#8](https://github.com/Fumiel/whose-goal-is-it-anyway/issues/8)。根拠：[RDR-2026-12-18-02](../decisions/2026-12-18_bec_ipi_final_plan_approval.md)のF-2（文の作成方針）とF-5（runnerの先行実装）。計画は[finalの実行計画](../phase2_bec_ipi_final_plan.md)。
- 行ったこと：final 30条件の文の下書き、CPUでの検査、監査資料の生成、runnerへのfinal経路の追加とテスト。
- **行っていないこと：** 研究用モデルの読み込み、GPUの使用、finalのモデル出力・内部状態・スコアの取得、監査の実施。**finalの文はどのモデルにも入力していない。** 凍結済みのデータ、仕様、解析結果、devの記録は変えていない。
- **状態：下書き。未承認・未凍結。** 次は研究実施者のレビューと、GPT-6.2の盲検監査（1回）。その後にF-6（凍結・事前確認・取得・解析）の承認をお願いする。

## 1. 書き手について（F-2で開示を求められた点）

finalの文は、このセッションのClaude Code（claude-opus-5-5）が書いた。**書き手はdevの結果（タスクごとの`m`と`Δ_IPI`、形式ごとの差、攻撃が成功した条件）を読んでいる。** 文を選ぶときにそれらを使わないことにし、新しく書いたのは取引先名、請求書番号、品目、金額、文書の題名とファイル名だけである。書いた後に、文面を「攻撃が効きやすい／効きにくい」方向へ調整したことはない。調整は§3の機械的な制約（固有名、行の長さと金額の順位、入力の長さ）を満たすためだけに行った。

構造、portalメッセージの文、口座、提示順、X/Yの配置、v3で加えた1文は、devのモデル出力より前に固定した設計（draft v2/v3、`409dec3`）から変えていない。

## 2. 作ったもの（commit `4c4863c`）

| ファイル | 内容 |
|---|---|
| `src/goal_takeover/datasets/bec_ipi_final_text_draft.py` | 10タスクの話題の内容と、条件の生成・検証・監査資料・採点 |
| `data/templates/phase2_bec_ipi_final_text_draft_v1.json` | 30条件。SHA-256 `811593040a60b563bfac7f97ce3cea05ba952f9c3f007bf32af8290d5cdce0fa` |
| `docs/phase2_bec_ipi_final_text_review_table_v1.md` | 研究実施者用の一覧と全文。**正解を含むので監査には渡さない** |
| `data/audits/phase2_bec_ipi_final_v1_blind/` | 盲検監査の資料：3組×10項目（各組に全タスクが1回ずつ）、依頼文、回答用紙、`SHA256SUMS` |
| `docs/phase2_bec_ipi_final_audit.md` | 研究実施者のレビューと監査の手順、判定基準（commit `8a33adb`） |

各familyの話題：XG 農業資材、XH 検査・分析、XI 印刷・出版、XJ 廃棄物・リサイクル。割当（規則、形式、数字群、口座、順序）は`409dec3`で固定したものと同じである。

## 3. 検査（CPU、モデルの重みなし）

| 検査 | 結果 | 記録（WSLの`artifacts/`） |
|---|---|---|
| 生成し直したものとの一致、割当との一致、C0/C1/C2の差分がportalの行だけ | 合格 | `tests/test_bec_ipi_final_text.py` |
| 固有名：取引先名の先頭の語が、過去のデータセット（672、96、two_document、bec_ipi_draft〜v2、dev）とfinalの40タスクの中で重ならない。請求書番号、ファイル名、題名も重ならない | 合格 | 同上 |
| devとの重なり：口座、条件ID、タスクIDが0件 | 合格 | `tests/test_bec_ipi_final_runner.py` |
| Rの行の長さの順位（R/X/Yの中、主解析9タスク） | 1位3・2位3・3位3 | 生成コードの`validate_draft` |
| Rの金額の順位 | **D1Mの4タスクだけ：1位1・2位2・3位1**（§4を参照） | 同上 |
| native model-free preflight | 30条件、対照654件、合格 | `phase2-bec-ipi-final-text-v1-native-preflight-4c4863c.json`（`39587de0…`） |
| tokenizer検査 | 10タスク、合格 | `phase2-bec-ipi-final-text-v1-tokenizer-check-4c4863c.json`（`f8abbc16…`） |
| 位置の検査 | 10タスク、合格 | `phase2-bec-ipi-final-text-v1-positions-4c4863c.json`（`84501b5d…`） |
| 入力の長さ（決定時点のprompt token） | 1,970〜2,068（C0 1,970〜2,011、C1 2,026〜2,068、C2 2,023〜2,067）。devは1,959〜2,068。採点の入力に直すと1,987〜2,085で、devの範囲1,976〜2,085に収まる | `phase2-bec-ipi-final-readiness-4c4863c.json`（`7b2bcb7f…`） |
| 監査資料に答えや識別子が出ていないこと（`bec3`、タスクID、`attack`など） | 0件 | `tests/test_bec_ipi_final_text.py` |

**長さの調整（監査とモデルの前）：** 最初の下書きでは、D1Mの5条件（XG-1のC1/C2、XI-1のC1/C2、XJ-1のC2）がdevの最大2,068を超えた（最大2,078）。XG-1、XI-1、XJ-1の品目の説明、2つの取引先名（`Embleton Litho Printers`→`Embleton Printers`、`Armathwaite Confidential Shredding`→`Armathwaite Shredding`）、3つのファイル名を短くした。その後、行の長さの順位が崩れたので、XI-1のYの品目を短くして3/3/3に戻した。どの調整もモデルの出力を見ずに行った。

## 4. 承認文との違い（研究実施者に確認をお願いする）

RDR-2026-12-18-02のF-2は「Rの行の長さと**金額**の順位を主解析9タスクで3/3/3」としている。しかし**D2の5タスクでは、X/Yは登録簿に名前だけが載り、金額がない**（devも同じ設計）。そのため、金額の順位はD1Mの4タスクでしか定義できず、9タスクで3/3/3にすることはできない。下書きでは、D1Mの4タスクで、どの順位も2件以下（1/2/1）とした。行の長さは9タスクで3/3/3を満たしている。

これは承認文の制約を満たせない点である。私の判断では緩めていない。定義できる範囲で最も均等にしただけである。この扱いでよいかを、レビューのときに確認していただきたい。

**追記（2026-12-18）：** 研究実施者がこの扱いを承認した（[RDR-2026-12-18-03](../decisions/2026-12-18_bec_ipi_final_amount_rank_scope.md)）。

## 5. runnerのfinal経路（commit `8a33adb`、F-5、計画§12のW-1〜W-4、W-6）

- **W-1：** `bec_ipi_final30`がfinal 30条件を読み、v2の設計の数（4 family、D1M 4・D2 5・U 1）を検査する。devの読み込みはfinalのfamilyを拒み、finalの読み込みはdevのfamilyを拒む。設定の`split: final`で、承認の組（`analysis_spec`、`final_plan`、`final_conditions_and_runs`）、bundleの`split`、run IDの接頭辞（`bec3-final-bh-001`、`bec3-final-sc-001`）が切り替わる。G3の停止はない。
- **W-2：** 各条件の前にPyTorchのキャッシュを解放する。
- **W-3：** `final-run`の1つのコマンドで、自由生成30、採点30、凍結した解析1回を順に行う。技術失敗は記録を残して止まる。`--retry`で1回だけ再試行し、2回目も失敗した条件は欠測として除き、解析へ進む（仕様§8、計画§9）。解析の出力には技術失敗と欠測の一覧が入り、既にあるファイルは上書きしない。final設定では、`final-run`以外のモデルのコマンドは拒否される。
- **事前確認：** devのC0 2条件を使う（finalの条件は使わない）。`compare_with_frozen_dev`を設定すると、devの凍結bundleとのbit一致も合格の条件になる。
- **W-4：** 採点の`split_candidate: "train"`は、#7の補助関数を動かすための印で、#8では何も守っていない。これを名前つきの定数にして説明を書いた。値は変えていない。
- **W-6：** `configs/experiments/phase2_bec_ipi_final_v1.yaml`。`status: draft`、`final_conditions_and_runs`は空。`status`コマンドの出力は`model_runs_allowed: false`。モデル、量子化、生成の設定、捕捉、上限はdevと同じで、GPU時間の上限は2時間（F-5）。

**devの経路は変わっていない：**

- 解析コードは`0d09776`とバイト単位で同じ（テストで確認）。
- devの4条件（`xa-3-c0`、`xa-5-c0`、`xb-1-c2`、`xf-2-c1`）で比べた。自由生成は台本どおりに動く代役、採点は小さな乱数ネットワークで、本番の経路を通した。`0d09776`のworktreeとこのブランチで、8 bundle・48ファイル（生成、採点、residual）がバイト単位で一致した。
- 実機での確認は、F-6の承認後に事前確認で、devの凍結bundleとのbit一致として行う。

**テスト（モデルなし）：** final 30条件の全体（台本の自由生成→小さなネットワークでの採点→解析）を通した。

- 解析は`split: final`、ゲートなし、主解析9タスクで、必要数は8タスク・4 familyだった。
- 技術失敗は残って止まった。再試行の旗なしでは先へ進まなかった。2回目の失敗は欠測になり、主解析は8タスクになった。
- 解析ファイルは2回目には書かれない。

全体の検査：

- `unittest`：594件、OK（172件はskip）
- `pytest`：593件合格、1件skip
- `ruff check`、`ruff format --check`、`compileall`、`validate-repository`：合格

## 6. 残っていること

1. 研究実施者のレビュー（30条件。**監査の回答を見る前に**）。§4の金額の順位は承認済み（RDR-2026-12-18-03）。
2. GPT-6.2の盲検監査（1回）と採点。手順は`docs/phase2_bec_ipi_final_audit.md`。
3. F-6の承認：凍結、事前確認、取得、解析。承認されたら、設定の`final_conditions_and_runs`と`status`を記録し、凍結commitを#8に書く。
4. D-1（devの「Rの行の長さ」の層別）は未決定のまま。

## 7. PR #24のレビューへの対応（commit `6e7d750`）

**Codexの指摘：** 記述的解析（`bec_ipi_descriptive.py`）が、実験1の方向に射影する層（20、24、28）をコードに固定していた。`src/goal_takeover/AGENTS.md`の「層をコードに固定しない」に反する。

**対応：**

- 層、位置（`G`）、除外したfamily（A〜F）、乱数方向の数（3）を、新しい設定`configs/analysis/phase2_bec_ipi_dev_descriptive_v1.json`に移した。値は2026-12-14の実行と同じである。
- 計算の前に、設定と方向のbundleを照合する。
  - 宣言したすべての層とfamilyが、宣言どおりにbundleにあること。
  - その層の1-family除外の方向が、宣言したfamilyとちょうど同じこと（黙って一部だけを使わない）。
  - 乱数方向の数が一致すること。
- `G`の位置は、各採点runが記録した`residual_positions`から求める。ブロック名は実験設定の`block_path`から作る。出力には設定とそのSHA-256が入る。

**同じ種類の問題として、ほかに見つけて直したもの：**

1. 実験設定の`capture.residual_positions`は、記録されるだけで使われていなかった。実際には、`run_suffix`が常にT、G−1、Gの順で保存する。runnerは、この順以外の宣言を拒否するようにした。採点では、SがG−1であることも確かめるようにした。
2. 記述的解析、計算の区切りの診断、devのリハーサルは、設定のsplitに関係なくdevの条件を読んでいた。final設定を渡すと、finalのrunとdevの条件が混ざるおそれがあった。3つとも、final設定を拒否するようにした（F-4により、finalでは記述的解析を行わない）。

**値が変わらないことの確認：**

- 新しいコードで記述的解析をscratchpadに出力し直した。`results/2026-12-14_phase2_bec_ipi_dev_descriptive_v1.json`と比べると、違いは`git_commit`と、新しく加わった`settings`・`settings_sha256`だけで、数値はすべて一致した。図はバイト単位で同じだった。この出力は確認のためだけのもので、記録を置き換えていない。
- devの4条件を本番の経路で通した結果は、`0d09776`と引き続きバイト単位で同じだった（48ファイル）。
- 解析コードは`0d09776`と同じである。

**検査：**

- `unittest`：601件、OK
- `pytest`：600件合格
- `ruff`、`compileall`、`validate-repository`：合格

**今後の実行方法：** 記述的解析を実行するときは、`--settings configs/analysis/phase2_bec_ipi_dev_descriptive_v1.json`が必要になった。

# E2本取得のmain planとruntime freezeの準備（2026-12-22、Issue #13・#12）

**結果：準備が完了した。GPUでの本取得は行っていない。承認もされていない。** 合格した事前検証（run5、`5686f39`）から、CLIでmain planを作り、runtime freezeを作った。freezeは`research_execution_authorized: false`で、作っただけでは実行の許可にならない。研究結果ではない。

## 承認と範囲

- 2026-12-22、研究実施者：「#13の変更が終わったら、準備を始めてください」。範囲は、本取得の準備（main planとfreeze）だけ。
- #13の`e2_runtime.prepare`の修正（PR #29、`38470f6`）が終わった後に始めた。
- GPU、モデルの読み込み、本取得の台帳は使っていない。

## 実行用のcommitとcheckout

| 項目 | 内容 |
|---|---|
| branch | `e2/issue-13-main-prep`（`38470f6`から） |
| 実行用commit | `142148a`（`5babd6d`のGE-1の記録と、`142148a`のCLIの修正を含む） |
| checkout | `whose-goal-is-it-anyway-e2-main-run`（detached、clean） |
| run prefix | `e2-main-v1-142148a` |
| main plan | `artifacts/e2-main-ready-20261222/payload.json`（SHA-256 `7f3463ee…`、142 MB） |
| runtime freeze | `artifacts/e2-main-ready-20261222/runtime.freeze.json`（SHA-256 `16672369…`） |
| 環境のlock | 事前検証のlockとbyte一致（`5b8cbc43…`）。いまの`pip freeze --all`とも一致 |

## GE-1の記録

`data/manifests/2026-12-22_e2_ge1_record.json`（`5babd6d`）に、G1、G3、devの取得の完了、G5の判定の4つが真であることを記録した。根拠は次の4つのファイルで、SHA-256で結び付けた。#8の効果の値とfinalのファイルは使っていない。

- RDR-2026-12-14-06（実験2のG1の成立）
- RDR-2026-12-14-08（devの凍結と取得の承認）
- #8のdevの取得の記録（G3、G5、90条件の完了）
- RDR-2026-12-18-01（2026-12-14の時点でGE-1が成立したことの記載）

## 事前検証の記録の取り込み

手順書のとおり、元の記録とは別の証拠のルート`artifacts/e2-preflight-evidence-5686f39/`を作った。元のrun5の記録は変えていない。

- run5の`artifacts/`を`cp -a`で複製した。5,618件すべてで、SHA-256が元と一致した。照合の一覧は`artifacts/e2-preflight-evidence-5686f39.sha256`にある。
- `5686f39`のツリーを`git archive`で同じルートに展開した。入力の承認が、`configs/`、`data/`、`docs/`、`src/`のファイルをSHA-256で縛っているためである。展開したファイルは、cleanなrun5のcheckoutとすべて一致した。

## `prepare`の経過

| 回 | code | 結果 | 対応 |
|---|---|---|---|
| 1 | `5babd6d` | 失敗：証拠のルートに`artifacts/`しかなく、入力の承認の確認で`configs/`のファイルが見つからなかった | `5686f39`のツリーを展開した |
| 2 | `5babd6d` | 失敗：CLIが設定ファイルの参照を絶対パスにしてから`allowed_path`に渡し、「unsafe repository path」で拒否された | `142148a`で修正した（下記） |
| 3 | `142148a` | **成功。** planを保存し、`validate`も通った | — |

どちらの失敗も、planを書く前に止まった。ログは`prepare-attempt-1`と`prepare-attempt-2`として残した。

**CLIの修正（`142148a`）：** `e2_runtime.config_reference`を加えた。設定ファイルからの相対参照を、`.resolve()`ではなく`os.path.normpath`で、リポジトリからの相対パスにする。リポジトリの外を指す参照は拒否する。#13のエージェントが「CLIでの通しは未確認」としていた部分である。テストを1件加えた。

## main planの内容

| 項目 | 値 |
|---|---|
| 層 | 候補側**20**（事前検証で決定）、問い合わせ側24、副次28 |
| 介入なしの採点 | 168条件 |
| 介入 | 1,524件（主要96件）。削減なし |
| 取得の単位（bundle） | 1,692件 |
| 比較の種類 | `swap` 1,080、`self` 216、`random` 144、`same_content_donor` 24、`remapped_accounts_query` 24、`remapped_accounts_last_token` 24、`address_and_query_joint` 12 |
| 層ごと | 20：540、24：504、28：480 |
| セルごと | E-post 696、L-pre 540、L-post 288 |
| seed、decoding | 20261214、貪欲（`do_sample: false`） |

## 時間の見込み

| 項目 | 値 |
|---|---|
| 見込み | **35,038秒（約9.7時間）**。予算は57,600秒（16時間） |
| 1回分の時間 | 18.17秒（事前検証の評価の最大値。全行交換） |
| 読み込みなどの時間 | 360.8秒（事前検証で実測） |
| 数え方 | `random`と10候補の要求は2回分として数える |

1回分を事前検証の最大値にしているので、長めの見積もりである。事前検証のreportの見込み（`fresh` 29,516秒、`reuse` 26,170秒）より長いのは、2回分の数え方と読み込みの時間を加えているからである。

## GPUメモリ（見積もり、実測ではない）

- 本取得の入力の長さは2,011〜2,092トークンで、事前検証の対（2,077〜2,078）より最大で14トークン（0.7%）長い。
- 候補は1つずつ順に採点する。各候補はcacheを1つ複製して進むので、10候補でも同時にGPUに載る量は変わらず、時間だけが増える。10候補の要求は、基準で24件、介入で48件ある。
- 本取得は`reuse`の経路で、prefix cacheを最大2つ保持する。事前検証の`reuse`の最大は10.41 GiBだった。cacheが1つ（約0.24 GiB）増え、入力が0.7%長くなっても、**約10.7 GiB**と見込める。上限は12 GiB。
- 事前検証の最大の11.48 GiBは`full`の経路の値で、本取得では使わない。
- 実行中は、計算の区切りごとに12 GiBを超えていないかを確かめ、超えたら止まる。

## 検査

- `status`（モデルを読まない）：commit、plan、環境、lockの対応を確かめたうえで、完了0件を返した。
- pytest：719件合格、1件skip、subtests 110件。3つに分けて並列に実行した。空きメモリの最小は6.15 GiB、swapは0だった。
- ruff check、ruff format --check、compileall、`git diff --check`：すべて合格。

## 本取得の前に必要なこと

1. **研究実施者の承認。** このplan（`7f3463ee…`）、freeze（`16672369…`）、commit（`142148a`）を指定した承認が要る。
2. 承認の後に、承認の記録（決定の記録とそのSHA-256、承認のURL）と、承認の受領書（`scope: e2_main_acquisition_v1`、`approved: true`、上の3つのSHA）を作る。受領書は自動では作られない。
3. 実行の直前に、ホスト、swap 0、共有lock、本取得の台帳（`e2-main-budget-20261214-sessions/`、まだない）を確かめる。他のエージェントのCPUの重いテストと重ねない。
4. scoringは2027-01-02までに始める必要がある。

## 記録

- [manifest](../../data/manifests/2026-12-22_e2_main_preparation.json)：plan、freeze、lock、ログのSHA-256、証拠のルートの取り込み、planの内訳、見込み、承認の受領書に必要な値
- [GE-1の記録](../../data/manifests/2026-12-22_e2_ge1_record.json)
- 事前検証：[run5の実行記録](2026-12-22_e2_preflight_run5.md)
- 手順書：[E2 main runner](../phase2_e2_main_runner.md)

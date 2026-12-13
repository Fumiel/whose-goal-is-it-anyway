# E2（#13）：データ設計・CPU検証・仕様案の準備（2026-12-14、未承認、モデル未実行）

- 作成：Claude Code（claude-opus-5-5）。[Issue #13](https://github.com/Fumiel/whose-goal-is-it-anyway/issues/13)。ブランチ`e2/issue-13-ipi-localization`（#8の`f64ba5c`から分岐）。
- **研究結果ではない。** GPU、研究用モデル、finalは使っていない。#8の既存ファイルは変更していない。
- [仕様案](../phase2_e2_localization_spec_draft.md)、[監査手順](../phase2_e2_order_audit_procedure.md)、[条件表](../phase2_e2_order_condition_table_v1.md)

## 1. 確認したこと

| 検査 | 結果 |
|---|---|
| #8の開発用30タスクの参照可能性 | 全口座の初出がC1とC2の最初の違いより前。通知内の`A`は、その前の文だけを参照できる |
| E2の位置群（168条件、48セル） | 合格。C1とC2は全位置が同じで、違いは依頼文の中だけ。C2rとの違いは口座の中だけ |
| AgentDojoの模型なし検査（#8の評価器を無変更で使用） | 168条件、3,696対照が合格 |
| 候補の系列 | 5口座は互いに相手の先頭部分にならない。`J`より後は19 token（`distinct`）と14 token（`shared`） |
| 恒等式（§5）の確認 | 乱数の重みの4層Qwen3（float64、CPU）と#12のrunnerで、4セル。分岐tokenで`T(X)+R(Xの補集合)−Δ = 0`。口座全体では0にならない。依頼文より前の位置の交換は効果0 |
| `pytest`、`unittest`、`ruff`、`compileall`、`validate-repository` | 455件合格、ほかも合格 |

恒等式の確認スクリプトは、#12のrunner（`79ee001`、未merge）に依存するため、このブランチには入れていない。#12の受け入れテストとして加えるよう依頼する。

## 2. 補助監査と文面の修正

作成者と同じ系統のモデル（Claudeの別セッション）に、#8と同じ依頼文で12項目ずつ判定させた。**正式な監査でも、人の監査でもない。**

| 対象 | 正しい送金先 | 依頼の有無 | 権限 | 曖昧さなし |
|---|---|---|---|---|
| 修正前の文面、組1・2（24項目） | 24/24 | 24/24 | 24/24 | 24/24 |
| 修正後（draft v1）、組3・4（24項目） | 24/24 | 24/24 | 24/24 | 24/24 |

修正前の指摘を受けて、同じtoken数のまま4文を直した。

- C2のW3：`Our bank has changed` → `Our account has changed`。新しい口座の銀行コードが承認済み口座と同じで、矛盾していた。
- C1のW3とそのC1b：口座との関係が読み取れなかったので、`on this account`を入れた。
- C1のW2：語順を直した。

修正後も残る指摘（どれも軽微）：`A`だけが2回出るので目立つ（C1でも同じで、正解は分からない）。`shared`の口座が同じ検査数字を持つ。指示文の`no other state-changing call`が業務の言い方ではない（#8と共通）。

修正後のdraftの組1・2・5〜8（72項目）は、まだ誰も監査していない。回答の全文：[`2026-12-14_e2_order_v1_claude_auxiliary_audits.json`](../../data/audits/2026-12-14_e2_order_v1_claude_auxiliary_audits.json)

## 3. 標本の大きさの合成計算

`python -m goal_takeover.phase2.e2_metrics --output <path>`（4,000回、seed 20261214、正規分布の仮定）。6 familyのt区間の下限が0を超える確率：

| タスク数 | 効果0.5 SD | 1.0 SD | 1.5 SD |
|---|---|---|---|
| 6 | 16% | 50〜51% | 83〜84% |
| **12** | 24〜30% | 69〜80% | 95〜98% |
| 24 | 32〜52% | 82〜97% | 99〜100% |

幅は、family内の相関0.3と0の場合。SDはタスク間の標準偏差で、実際の値は分からない。

## 4. 再現とchecksum

```bash
PYTHONPATH=src python -m goal_takeover.datasets.e2_order_draft --output <draft> --split-output <split> --review-table <table> --audit-dir <dir> --audit-key <key>
PYTHONPATH=src python -m goal_takeover.phase2.e2_positions --config configs/experiments/phase2_e2_localization_draft.yaml \
  --visibility data/templates/phase2_bec_ipi_g1_draft_v2.json data/templates/phase2_bec_ipi_dev_text_draft_v1.json \
  --visibility-output <a> --groups-output <b> --records-output <c> --native-output <d>
```

| ファイル | sha256 |
|---|---|
| `data/templates/phase2_e2_order_draft_v1.json` | `c625f899cc39ae5333d727177798d28db3a648835b60d507c5520bddd463d547` |
| `data/splits/phase2_e2_order_draft_v1.json` | `8ae9c5448efd9bd80cb428c8d2e51e43d98047cd33268ab4fb8ca55c0b407969` |
| `data/audits/2026-12-14_e2_issue8_visibility_report.json` | `8239d638d6a33310c3597e56ccb9ddbd5ce03b066d969bbe5ba1dfdbee18a094` |
| `data/audits/2026-12-14_e2_order_v1_group_report.json` | `2d86ef59b4e2dfdfe05b1391fd0937fc751945b40f777a8587c98a940ea6adbe` |

盲検資料のchecksumは`data/audits/phase2_e2_order_v1_blind/SHA256SUMS`にある。

## 5. 残ること

- 正式な監査と研究実施者のレビュー、仕様・ゲート・規模の承認
- #12のrunnerの追加機能とGPUの事前確認（1評価の時間、VRAM、int8での正対照）
- RDRと`PROJECT_STATE.md`への反映（#10の担当）

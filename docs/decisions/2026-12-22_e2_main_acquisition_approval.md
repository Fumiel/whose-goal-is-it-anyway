---
decision_id: RDR-2026-12-22-01
date: 2026-12-22
status: accepted
phase: phase2_e2_main_acquisition
test_set_status: final_not_used_for_e2
supersedes: null
related_decisions:
  - RDR-2026-12-14-02
  - RDR-2026-12-18-01
  - RDR-2026-12-18-03 (2026-12-18_e2_conditions_and_specification_approval.md)
  - RDR-2026-12-20-02
affected_files: []
---

# E2本取得の承認

## 状態

- 2026-12-22に、研究実施者がE2の本取得（GPU）を承認した。
- 承認の言葉：「はい、本取得を実行してください」。これは、「E2本取得（GPU、約9.7時間）を、commit `142148a`、plan `7f3463ee…`、freeze `16672369…`で実行してよいですか？」への回答である。
- **根拠：**
  - GPU事前検証（run5）が合格した（[記録](../experiment_logs/2026-12-22_e2_preflight_run5.md)）。判定の64項目がすべて合格し、候補側の主層は20に決まった。
  - 準備の記録は[こちら](../experiment_logs/2026-12-22_e2_main_preparation.md)にある。main planとruntime freezeを作り、モデルを読まない`status`で、対応を確かめた。
- **承認の前に見たもの：**
  - 事前検証の判定の値（ALL、self、再計算、経路の差、反転、`pt-003`の再現）。
  - 候補側の層ごとの感度（主層の選定に使ったもの）。
  - 資源の実測。
- **承認の前に見ていないもの：** 本取得の`Δ_IPI`と、本取得の介入の効果。#8のfinalは、E2では使わない。
- 条件、層の選び方、閾値、許容差、判定規則は、この承認より前に決まっていた（RDR-2026-12-14-02、RDR-2026-12-18-03、RDR-2026-12-20-02の案B）。この承認では変えていない。

## 実行するもの

| 項目 | 内容 |
|---|---|
| コード | commit `142148ab994047f2ec9f538fe7041b7a7d72e51b`。cleanなcheckout `whose-goal-is-it-anyway-e2-main-run` |
| plan | `artifacts/e2-main-ready-20261222/payload.json`。SHA-256は`7f3463ee3a5a9179fa5600ed3a712cbf7024a217aab6e4baf2af1ec7eff9c1a7` |
| freeze | `artifacts/e2-main-ready-20261222/runtime.freeze.json`。SHA-256は`16672369a41a11dcfc5039c99fee58f3ba3a7828636ef2ff670a839f1f83927e` |
| run prefix | `e2-main-v1-142148a` |
| 層 | 候補側20、問い合わせ側24、副次28 |
| 件数 | 介入なしの採点168条件、介入1,524件（主要96件）。合わせて1,692 bundle。削減なし |
| 上限 | GPU時間の累計で16時間（57,600秒）。共有の台帳`e2-main-budget-20261214-sessions`で数える。見込みは35,038秒 |
| 期限 | 採点を2027-01-02までに始める（RDR-2026-12-14-02の判断6） |
| 技術的失敗 | 再試行は1条件1回だけ。同じ原因の失敗が2回続いたら止めて、研究実施者に報告する（RDR-2026-12-14-02） |
| 実行の条件 | 共有GPUロックを持つこと、swapの使用が0であること、他のエージェントの重い処理やテストと重ならないこと |

## 承認に含まれないもの

- 取得の後の解析（`analyze`）。取得が終わったら、別に承認を取る。
- 層、条件、閾値、許容差、判定規則の変更。
- 結果を見た後の追加の取得。上限を超える取得。
- 事前検証のやり直し。#8のfinalの使用。
- 過去の記録（事前検証の不合格の実行を含む）の変更。

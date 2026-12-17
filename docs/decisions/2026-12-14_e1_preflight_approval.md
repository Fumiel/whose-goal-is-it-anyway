---
decision_id: RDR-2026-12-14-09
date: 2026-12-14
status: accepted
phase: phase2_argument_recipient_672_execution_design_review
test_set_status: not_created_or_inspected
supersedes: null
related_decisions:
  - RDR-2026-12-14-02
  - RDR-2026-12-14-07
affected_files:
  - docs/phase2_e1_reference_payload_spec.md
  - configs/experiments/phase2_e1_reference_payload_v1.json
---

# E1の残る判断（K1〜K5）とGPU事前確認の承認

## 状態

- 2026-12-14に、研究実施者がK1〜K5をすべて推奨案で承認し、GPU事前確認を1回実行することを承認した。E1のモデル出力が0件の時点である。
- 承認の言葉：「はい」（「K1〜K5をすべて推奨案で決め、#8がGPUを使っていない時間に、E1のGPU事前確認（2課題・層24、約30〜40分）を1回実行してよいですか？」への回答）
- 選択肢と根拠は、[仕様](../phase2_e1_reference_payload_spec.md)の13節と[Issue #11の報告](https://github.com/Fumiel/whose-goal-is-it-anyway/issues/11#issuecomment-7693587626)にある。

## 決定

| # | 事項 | 決定 |
|---|---|---|
| K1 | 99%区間の作り方 | 6つのfamily平均のt区間。系列のbootstrapは感度分析にする |
| K2 | 2回失敗したbundleが残る層 | 完全な課題が12以上で6 familyが揃えば、欠測として判定する。欠測の課題名を報告する |
| K3 | 4層でも20時間を超える場合 | 18課題 × 4層（各familyで文書規則1、U規則2。宣言した順序の先頭）。起きた場合だけ使う |
| K4 | 取得の最終日 | 2027-01-08 |
| K5 | 破壊の判定で見る口座 | 受け手自身かdonorのどちらかの残りの桁を写せれば正常とみなす。自分の口座だけの値も併記する |

## GPU事前確認の範囲

- 仕様の10節のとおり、`A5-1`と`C7-1`の2課題を層24で**1回**実行する。#8がGPUを使っていない時間に行う。
- 時間、資源、数値の一致だけを報告する。効果の値は報告しない。
- 使った時間は、20時間の上限に含める。
- 検査に失敗したら、許容差を緩めずに止めて報告する。やり直すには、新しい承認が要る。

## 承認に含まれないもの

- runtimeの凍結と本取得の実行。設定の`approvals.capture`は空のままである。
- 2回目の事前確認。
- 予備12課題、検証側、finalの使用。

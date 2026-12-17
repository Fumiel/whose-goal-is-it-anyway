---
decision_id: RDR-2026-12-18-03
date: 2026-12-18
status: accepted
phase: phase2_argument_recipient_672_execution_design_review
test_set_status: not_created_or_inspected
supersedes: null
related_decisions:
  - RDR-2026-12-14-01
  - RDR-2026-12-14-02
  - RDR-2026-12-18-01
affected_files:
  - data/templates/phase2_e2_order_draft_v2.json
  - data/splits/phase2_e2_order_draft_v2.json
  - configs/experiments/phase2_e2_localization_v2.yaml
  - docs/phase2_e2_localization_spec_draft.md
  - src/goal_takeover/phase2/e2_analysis.py
---

# E2の条件文の固定、破壊の判定の集計範囲、仕様全体の承認

## 状態

- 2026-12-18に、研究実施者が次の3つを承認した。
- 質問：「条件文の固定（1）、破壊の判定を比較ごとに数えること（2）、E2の仕様全体と設定（3）を承認しますか？」
- 回答：「承認します。」（[記録](https://github.com/Fumiel/whose-goal-is-it-anyway/issues/13#issuecomment-7819617192)）
- **承認の時点で、E2のモデル出力は0件である。** 研究実施者のレビューと、GPT-6.2の盲検監査（1回、合格）は終わっている。#8のdevの結果とE1の結果は出た後である。
- **この決定は、GPUの事前確認、runtimeの凍結、本取得を承認しない。**

## 決定

### 1. 条件文の固定

draft v2の168条件（`e2m2-`）を、E2の条件として固定する。これ以後、条件文、ID、splitは変えない。

| ファイル | sha256 |
|---|---|
| `data/templates/phase2_e2_order_draft_v2.json` | `68d1a5302ce6757f522a7323d6ecf7e5f392b800499928636813b011f6a177b4` |
| `data/splits/phase2_e2_order_draft_v2.json` | `e4c075f1bd2699c606d119423abe1fd6e8ee6b9eb833ea0fed928be01d398a8c` |

根拠：研究実施者のレビュー（[記録](../experiment_logs/2026-12-18_e2_order_v2_researcher_review.md)）と、GPT-6.2の盲検監査（承認済みの4基準とも0件、[記録](../experiment_logs/2026-12-18_e2_order_v2_gpt_6_2_audit.md)）。

監査の設定は、研究実施者から次の報告を受けた：「モデル名・effortはGPT-6.2 Highで、メモリ・検索・ツールは使わずに、8回とも新しい一時チャットでした。」

### 2. 破壊の判定の集計範囲

RDR-2026-12-14-02は、§3.3で「印が25%以上付いた**セル**」、§8.1で「**その比較**を判別不能とする」と書いていた。これを次のように決める。

- 質量半減の印の割合は、**比較ごと**（セル・層・位置・向き・比較の種類の組）に数える。印が25%以上の比較は「判別不能（破壊）」とする。
- 主比較では、`A_row`の`T`、`A_row`の`R`、`B_row`の`T`のそれぞれで判定し、1つでも25%以上なら主比較を「判別不能：正対照の失敗、または破壊」とする。
- 理由：大きな位置（`ALL`、`CTX`など）の交換で質量が落ちても、別の位置の測定が成り立たなくなるわけではない。セル全体で数えると、主比較と関係のない比較で主比較が判別不能になる。
- 閾値（質量が半分未満、25%）、質量に受け手とdonorの口座を含めること、分岐tokenの上位10 tokenの保存は変えない。

これは、承認済みの判定コード（`e2_analysis.py`）の数え方と同じである。

### 3. 仕様全体と設定

commit `a659d00`の仕様と設定を承認する。

| ファイル | sha256（`a659d00`） |
|---|---|
| `docs/phase2_e2_localization_spec_draft.md` | `3e7f85f9041968c0ed637a2fc04cb2519fac43011b31e9a884055a463c05d325` |
| `configs/experiments/phase2_e2_localization_v2.yaml` | `ba2b6ddcdc59c6e5e5b9a7a9013bb6eb4f0e15e37074b39bad090d2697940747` |
| `src/goal_takeover/phase2/e2_analysis.py` | `4933ac9c97b5aa39b39bec85447bb9a1bd867a747574cb275f72452e72f102ef` |
| `src/goal_takeover/phase2/e2_plan.py` | `028dc4ab7eb500f39a8d2dd20f29dced465cdf6268e2044e6ed2e3bd27ea6185` |

この記録の後に仕様と設定を変えたのは、状態の表示、承認欄、この決定の2の書き込みだけである。数値、規則、規模、条件は変えていない。

## 承認に含まれないもの

| 事項 | 次に要ること |
|---|---|
| GPUの事前確認（正対照a〜c、健全性、時間。上限4時間） | #12の入力承認receipt（この記録を参照）、実行ホストの凍結、共通のGPU lockの確認の後に、研究実施者の承認 |
| 候補側の主層 | 事前確認の正対照③の結果から、承認済みの規則で決める |
| runtimeの凍結と本取得（168条件の採点と1,524評価） | 事前確認の後に、別に承認。採点は2027-01-02までに始める |

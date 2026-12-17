---
decision_id: RDR-2026-12-18-03
date: 2026-12-18
status: accepted
phase: phase2_bec_ipi_final_preparation
test_set_status: not_created_or_inspected
supersedes: null
partially_revises: RDR-2026-12-18-02
related_decisions:
  - RDR-2026-12-12-01
  - RDR-2026-12-12-03
  - RDR-2026-12-18-02
affected_files:
  - docs/decisions/2026-12-18_bec_ipi_final_amount_rank_scope.md
  - docs/decisions/README.md
  - docs/phase2_bec_ipi_final_plan.md
  - docs/experiment_logs/2026-12-18_bec_ipi_final_text_draft_and_runner.md
  - PROJECT_STATE.md
---

# 実験2 final：Rの金額の順位はD1Mの4タスクで均等にする（F-2の一部修正）

## 決定

RDR-2026-12-18-02のF-2のうち、「Rの行の長さと**金額**の順位を主解析9タスクで3/3/3」の**金額の部分だけ**を、次のように改める。

- **金額の順位：D1Mの4タスクで、R/X/Yの中でのRの順位がどれも2件以下になるようにする。** 下書き（`4c4863c`）ではD1Mの4タスクで1位1・2位2・3位1。
- 行の長さの順位（主解析9タスクで3/3/3）、固有名の非重複、入力の長さの範囲など、F-2のほかの制約は変えない。F-1、F-3〜F-5も変えない。

研究実施者が2026-12-18に承認した。承認の言葉：「承認します」（Claude Codeへの指示。判断の材料は[#8のコメント](https://github.com/Fumiel/whose-goal-is-it-anyway/issues/8#issuecomment-7817925697)と[実験記録](../experiment_logs/2026-12-18_bec_ipi_final_text_draft_and_runner.md)§4）

## 理由

- D2のタスクでは、X/Yは登録簿に名前だけが載り、金額がない（devも同じ設計で、`409dec3`で固定）。そのため、金額の順位はD1Mの4タスクでしか定義できず、9タスクで3/3/3は作れない。承認時の文が、この設計を見落としていた。
- 4タスクでは3/3/3にならないので、偏りを最も小さくする条件として「どの順位も2件以下」とした。

## 含まれないもの

- finalの条件文の承認と凍結（研究実施者のレビューとGPT-6.2の監査の後）、F-6、D-1
- 設計、口座、割当、評価器、解析仕様の変更

## 時点

finalの条件文は下書きで、どのモデルにも入力していない。finalのモデル出力・内部状態・スコアは存在しない。監査はまだ行っていない。

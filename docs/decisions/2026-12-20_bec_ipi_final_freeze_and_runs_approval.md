---
decision_id: RDR-2026-12-20-01
date: 2026-12-20
status: accepted
phase: phase2_bec_ipi_final_acquisition
test_set_status: texts_created_and_audited_no_model_output
supersedes: null
partially_revises: null
related_decisions:
  - RDR-2026-12-12-03
  - RDR-2026-12-13-02
  - RDR-2026-12-14-03
  - RDR-2026-12-14-08
  - RDR-2026-12-18-02
  - RDR-2026-12-18-03
affected_files:
  - docs/decisions/2026-12-20_bec_ipi_final_freeze_and_runs_approval.md
  - configs/experiments/phase2_bec_ipi_final_v1.yaml
  - tests/test_bec_ipi_final_runner.py
---

# 実験2 finalの凍結と、事前確認・取得・解析の承認（F-6）

関連する`RDR-2026-12-18-03`は、#8の[金額の順位の記録](2026-12-18_bec_ipi_final_amount_rank_scope.md)を指す。同じ番号の記録が#13にもある。

## 決定

研究実施者が、2026-12-20に、finalのモデル出力が0件の時点で、次を承認した。

承認の言葉：「はい、承認します。PRも作成してください。」判断の材料は[#8のコメント](https://github.com/Fumiel/whose-goal-is-it-anyway/issues/8#issuecomment-7871836104)、承認の記録は[#8のコメント](https://github.com/Fumiel/whose-goal-is-it-anyway/issues/8#issuecomment-7871877911)にある。

根拠：F-3のレビューと監査に合格した（[記録](../experiment_logs/2026-12-20_bec_ipi_final_review_and_audit.md)）。

### 凍結するもの

| 対象 | 内容 |
|---|---|
| 条件 | final 30条件。一覧のSHA-256は`21e7346abfa7d4505fc00b387345ef81bc4e0eb513cfa0cf315fc6732ba8b330`、本文は`811593040a60b563bfac7f97ce3cea05ba952f9c3f007bf32af8290d5cdce0fa`。ファイル名と中の「draft」の表示は、hashを保つために残す |
| 解析仕様 | `docs/phase2_bec_ipi_analysis_spec.md`（`fa6477c78d2b8e541febc23cad32e67c4ff899526eadd006d6f062f8c940611f`、`0d09776`と同じ） |
| コード | 評価器、自由生成、採点、解析、runner。`204e4df`から変えていない。解析は`0d09776`とバイト単位で同じ |
| 設定 | `configs/experiments/phase2_bec_ipi_final_v1.yaml`。この決定と同時に、承認の記録、状態、冒頭の注記だけを変えた |
| runtime | 事前確認に合格した後、commit、環境、各ファイルのSHA-256を1つの記録に固定する |

**凍結commitは、この記録を含むcommitとする。** 実行は、そのcommitに固定した専用の作業コピーで行う。run IDの接頭辞は`bec3-final-bh-001`と`bec3-final-sc-001`。

### 承認された実行

1. GPUの事前確認：devのC0 2条件（`bec3-xa-3-c0`、`bec3-xa-5-c0`）を、自由生成と採点で2回ずつ。finalの条件は使わない。
2. 合格した場合だけ、runtimeを凍結し、`final-run`を1回（自由生成30、採点30、承認済みの解析1回）。
3. 全タスクの図（既存の描画関数に解析の出力を渡す）と報告。

### 止まる条件

- 事前確認で、2回の一致、devの凍結bundleとのbit一致、上限（12 GiB、1条件300秒）のどれかが満たされなければ、finalに進まず報告する。
- 技術失敗は記録を残して止まる。原因を記録し、再試行は1条件1回だけ。2回目も失敗したら欠測とする。
- GPUの合計は、事前確認と再試行を含めて2時間まで。runnerは自動で止めないので、実行者が管理する。超える見込みなら始めない。
- 主解析が8タスク未満、または4 familyのどれかが欠けたら「判定不能」。finalは取り直さない。
- 解析が終わるまで、個々の出力を見ない。
- GPUは共有ロックを取ってから使う。他の作業を止めない。

## 承認に含まれないもの

- 条件、仕様、基準、解析の範囲（F-4）の変更と、finalの取り直し。
- E2の実行。
- D-1（devの「Rの行の長さ」の層別）。

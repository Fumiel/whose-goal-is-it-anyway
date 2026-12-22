---
decision_id: RDR-2026-12-22-02
date: 2026-12-22
status: accepted
phase: phase2_e2_post_capture_analysis
test_set_status: final_not_used_for_e2
supersedes: null
related_decisions:
  - RDR-2026-12-14-02
  - RDR-2026-12-22-01
affected_files: []
---

# E2の取得の後の解析1回の承認

## 状態

- 2026-12-22に、研究実施者が、E2の取得の後の解析を1回だけ行うことを承認した。
- 承認の言葉：「はい、解析を行ってください」。これは、「取得の後の解析（`analyze`）を、prefix `e2-main-v1-142148a`のデータで1回だけ実行してよいですか？」への回答である。
- **承認の前に報告したこと：** 本取得の結果である（[記録](../experiment_logs/2026-12-22_e2_main_acquisition.md)）。採点168条件と、E-postの介入696件が取れた。L-preとL-postは、介入の前のゲート（GE-4）で不合格になり、規則どおり介入しなかった。また、ゲートの判定に使った各セルの`Δ_IPI`の平均と区間も報告した。
- **承認の前に見ていないもの：** 主比較（E-postの介入）の効果の値。
- 解析の規則（payloadに凍結した設定、`e2_analysis`のコード、RDR-2026-12-14-02の判定の表）は、取得の前に決まっていた。この承認では変えていない。

## 実行するもの

- 実行用checkout（commit `142148a`）で、`e2_runner analyze`を1回だけ実行する。対象は、plan `7f3463ee…`とfreeze `16672369…`で取ったprefix `e2-main-v1-142148a`のデータである。
- 出力は`artifacts/processed/runs/e2-main-v1-142148a-analysis`（不変）。2回目の解析は、コードが拒否する。
- CPUだけで行う。共有GPUロックは、取得と重ならないようにするためだけに持つ。

## 承認に含まれないもの

- 解析の規則、閾値、層、判定の区分の変更。
- 結果を見た後の再解析、追加の取得、L-preとL-postの介入。
- #8のfinalの使用。

---
decision_id: RDR-2026-12-13-02
date: 2026-12-13
status: accepted
phase: phase2_argument_recipient_672_execution_design_review
test_set_status: not_created_or_inspected
affected_files:
  - docs/decisions/2026-12-13_bec_ipi_primary_stratum_and_single_final_acquisition.md
  - docs/decisions/2026-12-12_bec_ipi_g1_v2_and_model_blind_audit.md（決定5とG7の節に注記）
  - docs/decisions/README.md
  - docs/experimental_protocol.md（第15.0節に注記）
  - docs/phase2_bec_ipi_g1_design_draft_v2.md（§4、§6.3、§7、§8）
supersedes: null
related_decisions:
  - RDR-2026-11-20-01
  - RDR-2026-12-12-03
---

# 実験2の主解析の対象と、finalの取得を1回にすること

研究実施者は2026-12-13に、[#8](https://github.com/Fumiel/whose-goal-is-it-anyway/issues/8)で示したJ-1(a)とJ-2(a)を承認した。実験2のモデル出力は何も取得していない。

## 決定

1. **主解析の対象（J-1）。**
   - Δ_IPIの主解析は、D1M/D2の全タスクを対象とする（dev 24、final 9）。
   - RとAがR/B/A相対順の両端にあるタスク（dev 8、final 4）は、実験1の方向との対応を見る解析に使う。
   - Uは、これまでどおり別の層として評価する。

   **理由：** `m`と`Δ_IPI`は、順位を制限しなくても定義できる。両端への制限が要るのは、「先・後」の対比で作った実験1の方向と対応づけるときだけである。8タスクだけでは区間が広くなる。
2. **finalの取得は1回とする（J-2）。**
   - 実験2のG7の解析と、実験3の解析・閾値の**両方を凍結してから**、finalを1回だけ取得する。
   - それまでは、どちらの実験のためにもfinalを取得・閲覧しない。

   **理由：** 別々に取得すると、2回目のfinalは未閲覧ではなくなる。

## RDR-2026-12-12-03との関係

決定1は、RDR-2026-12-12-03の決定5のうち「RとAが両端にある条件の主解析はD1M/D2で行う」を具体化し、Δ_IPIの主解析の対象を両端の条件に限らないことにした。Uの扱いなど、他の決定は変えない。

## 残る制約と未決事項

- タスクは独立な標本ではない。family、規則、形式、数字群をどう扱うかは、解析仕様で決める。dev 24タスクで十分な検出力があるとは保証しない。
- 主解析には、RかAが中間の順位にあるタスクも入る。順位ごとの結果も報告する。
- **未決：実験3が準備できない場合のfinalの扱い。** G5が未達、または実験3の凍結がG7（1/10）に間に合わないと、決定2のままではfinalを取得できない。「G5が未達、または1/8までに実験3を凍結できなければ、実験3を行わず、finalを実験2だけに使う」という規則を提案する。承認が要る。
- この決定は、解析仕様の凍結、G1の成立、モデルの実行、finalの取得の承認ではない。

## 採用しなかった案

- 主解析を両端の8タスクだけで行う：件数が少ない。
- 両端のタスクを増やすよう割当を変える：順位の均等が崩れ、中間順位の条件が減る。
- finalを実験2だけに使う：実験3に別の未閲覧データが要り、120条件の上限を超える。

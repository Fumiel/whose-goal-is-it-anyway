# Experiment logs

このディレクトリには、実験・工学的shakedownの実施記録を日付付きで保存する。
実行目的、設定とrun ID、観測した技術的事実、失敗と修正、検証できた範囲を記す。
正式な実験手順は`../experimental_protocol.md`、設計変更の判断は
`../decisions/`に記録する。

`../reports/`は教授への進捗報告など、提出・共有用の文書に使用する。
raw run、モデルweight、生activationなどの大きなデータはここにコピーせず、
`artifacts/runs/`または外部保存先に保持する。

## Index

- [2026-12-18 E2（#13）：GPT-6.2による盲検監査（合格。4つの基準とも0件、96件とも正解`R`。監査は1回だけ。条件文の固定と仕様は同日に承認）](2026-12-18_e2_order_v2_gpt_6_2_audit.md)
- [2026-12-18 E2（#13）：研究実施者のレビュー（資料Aの送金先は12件とも読み落としで`A`。資料Bの正解を使うと判断、B-2〜B-7は問題なし。条件文は変えない。監査は未実施）](2026-12-18_e2_order_v2_researcher_review.md)
- [2026-12-17 E1：解析コードの訂正と再解析（`an-002`。仕様と6か所の食い違い。`C7-1`が戻って24課題。層28の「次の1トークンに限られる」は判別不能に変わり、主判定でそう言える層はない。`an-002`を正式な解析として承認済み）](2026-12-17_e1_analysis_correction.md)
- [2026-12-15 E1：本取得と解析（294/294、13.72時間。`G`の交換で主に動くのは最初の数字。層24・26は「参照への依存と整合（小さい値の転移あり）」で、基準の近く。2桁目への影響は0.01〜0.02）](2026-12-15_e1_capture_and_analysis.md)
- [2026-12-14 E1：GPU事前確認（合格。#7の値をbit一致で再現、24課題 × 5層の見込みは13.8時間。効果の値は見ていない、本取得は未承認）](2026-12-14_e1_gpu_preflight.md)
- [2026-12-14 E1：`pt-003`のCPU再解析（`dg-017`、探索的。文脈外donorで移ったのは最初の数字だけで、残りの桁は移らない。加法性は個体では成り立たず、提示順と交絡）](2026-12-14_e1_reanalysis.md)
- [2026-12-14 実験2：dev 90条件の取得](2026-12-14_bec_ipi_dev_collection.md)
- [2026-12-14 E2（#13）：draft v2、盲検監査の資料、#12との統合準備（監査は未実施、モデル未実行）](2026-12-14_e2_order_v2_preparation.md)
- [2026-12-14 E2（#13）：データ設計・CPU検証・仕様案の準備（未承認、モデル未実行）](2026-12-14_e2_localization_preparation.md)
- [2026-12-14 E2実行ゲート案の根拠（実験1のランダム対照のばらつきの再集計と、合成データの計算。モデル未実行、研究結果ではない）](2026-12-14_e2_gate_basis.md)
- [2026-12-14 実験2 G1：GPT-6.2による盲検監査（v3は監査の基準を満たす。major 0/27。G1は承認待ち）](2026-12-14_bec_ipi_g1_v3_gpt_6_2_audit.md)
- [2026-12-14 実験2 G1：draft v3の作成とCPU検査（指示に1文を追加、監査は1回限り・未実施）](2026-12-14_bec_ipi_g1_v3_preparation.md)
- [2026-12-14 実験2 G1：GPT-6.2による盲検監査（v2は基準を満たさず、majorが7/27。v3を提案）](2026-12-14_bec_ipi_g1_v2_gpt_6_2_audit.md)
- [2026-12-14 実験2 G1：研究実施者による27条件レビュー（全件OK、監査待ち）](2026-12-14_bec_ipi_g1_researcher_review.md)
- [2026-12-14 実験2（#8）：方針変更の反映と、G1成立前の準備（監査手順、解析・実行コード、CPUの通し確認。モデル未実行）](2026-12-14_bec_ipi_pre_g1_preparation.md)
- [2026-12-13 実験2（#8）：残りのdev条件文と解析仕様の下書き（未承認、モデル未実行）](2026-12-13_bec_ipi_dev_text_and_spec_draft.md)
- [2026-12-13 実験1-b/c 方向限定の介入（`pt-003` 144件・`dg-016`、P1は`refuted_share`：1方向で再現できたのは正常差の3.1%、残差全体は66.7%）](2026-12-13_pointer_direction_patching.md)
- [2026-12-12 実験1のCPU解析 1-a・1-e・1-f・1-g（`dg-012`〜`dg-015`、Gの方向はS・Gで検出・Tでは偶然水準、`dg-009`と全セル一致、実走行のG到達63/80）](2026-12-12_pointer_cpu_analyses.md)
- [2026-10-27 672条件 B5 probeの正準→実走行 転移評価（prefix一致106/112で残差・スコアは同一、一貫性の確認でありprobe妥当性ではない）](2026-10-27_argument_recipient_672_b5_transfer.md)
- [2026-10-27 672条件 実走行112件のLLM監査（112/112判定、自動strictと全件一致、人手監査ではない）](2026-10-27_argument_recipient_672_actual_llm_audit.md)
- [2026-10-27 672条件 B1再導出・B2〜B5累積fit・実走行112件（主指標は全段階で0.80未達）](2026-10-27_argument_recipient_672_b2_b5_and_actual_sample.md)
- [2026-10-27 672条件 B1の正準capture・最初の累積fit](2026-10-27_argument_recipient_672_b1_capture_and_fit.md)
- [2026-10-07 Banking pilot GPU停止後の再開実行（90条件収集完了、拡張監査待ち）](2026-10-07_pilot_gpu_recovery_execution.md)
- [2026-10-07 51番prefixのGPUキャッシュ計測](2026-10-07_c051_gpu_cache_measurement.md)
- [2026-10-07 post-gate探索的継続の技術的停止](2026-10-07_post_gate_continuation_technical_stop.md)
- [2026-10-02 pilot capture修正後の実行前計測](2026-10-02_capture_repair_preflight.md)
- [2026-10-02 pilot初回実行前計測](2026-10-02_pilot_preflight_measurements.md)
- [2026-10-02 task 14実行前の人手審査資料](2026-10-02_task14_preexecution_review_packet.md)
- [2026-10-02 Banking pilot先行18件の実行と人手監査への引き継ぎ](2026-10-02_banking_pilot_lead_execution.md)
- [2026-09-24 Banking選定再実行の自己監査用引き継ぎ](2026-09-24_banking_selection_self_audit_handoff.md)
- [2026-09-24 Banking選定試験の初回run監査](2026-09-24_banking_selection_first_run_audit.md)
- [2026-09-24 shakedown raw run 監査](2026-09-24_shakedown_raw_audit.md)
- [2026-09-24 AgentDojo / Qwen3-4B BF16 engineering shakedown](2026-09-24_agentdojo_qwen3_4b_shakedown.md)
- [2026-09-24 AgentDojo / Qwen3-8B int8 engineering shakedown](2026-09-24_agentdojo_qwen3_8b_shakedown.md)

- [2026-12-18: Issue #12 forward partitions, CUDA lifetimes and CPU E2 integration](2026-12-18_span_patching_cpu_completion.md)
- [2026-12-18: E2 approved-input receipt, WSL checks and concrete GPU preflight preparation](2026-12-18_e2_preflight_execution_preparation.md)
- [2026-12-20: E2 GPU preflight runs (failed: full-path ALL control; main layer not measured)](2026-12-20_e2_gpu_preflight_runs.md)
- [2026-12-20: CPU diagnosis of the failed E2 full-path control (shared int8 outlier columns; no GPU, not a research result)](2026-12-20_e2_full_path_cpu_diagnosis.md)
- [2026-12-21: GPU diagnosis of the failed E2 full-path control (shared int8 outlier columns confirmed on the GPU; not a research result; preflight still failed)](2026-12-21_e2_full_path_gpu_diagnosis.md)
- [2026-12-21: E2 GPU preflight rerun prepared under RDR-2026-12-20-02 option B (116-cell grid, plan byte-equal; not executed, needs approval)](2026-12-21_e2_preflight_rerun_preparation.md)
- [2026-12-21: E2 GPU preflight rerun at 378e5bf (technical failure: whole-history bundle over the 0.05 GiB storage ceiling; no retry; not a numerical-control failure)](2026-12-21_e2_preflight_rerun.md)
- [2026-12-21: E2 GPU preflight storage fix and rerun preparation (0.0625 GiB for the whole-history swap only; 700-evaluation full-size CPU rehearsal; not executed on the GPU, needs approval)](2026-12-21_e2_preflight_storage_fix.md)
- [2026-12-22: E2 GPU preflight at 5686f39 passed (700/700 evaluations, all option-B checks passed, candidate-side main layer 20; engineering check, not a research result; E2 capture not approved)](2026-12-22_e2_preflight_run5.md)
- [2026-12-22: E2 main plan and runtime freeze prepared at 142148a (layers 20/24/28, 1,524 evaluations, 35,038 s of 16 h; GE-1 record; CLI path fix; main acquisition not approved)](2026-12-22_e2_main_preparation.md)
- [2026-12-22: E2 main acquisition at 142148a finished (168 baselines, 696 E-post interventions; L-pre and L-post failed the pre-registered GE-4 gate and were not patched; 14,529 s of 16 h; analysis not yet approved)](2026-12-22_e2_main_acquisition.md)
- [2026-12-22: E2 single frozen analysis (primary comparison at E-post layer 20: uninterpretable, unclear interval; T -0.27 [-1.54, 1.00], R 1.71 [-0.85, 4.26]; development split)](2026-12-22_e2_analysis.md)

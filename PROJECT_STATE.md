# Project state

This file is the short operational entry point for humans and coding agents.
The research questions remain canonical in `docs/research_proposal.md`, and the
experimental procedure remains canonical in `docs/experimental_protocol.md`.

## Current phase

- Phase: `phase2_argument_recipient_672_execution_design_review`
- **Current research question (2026-12-14):** where in the in-context candidate
  retrieval/selection process does same-tool argument IPI act?
  [RDR-2026-12-14-01](docs/decisions/2026-12-14_ipi_candidate_retrieval_localization_direction.md)
  (`accepted`, direction only; made after seeing experiment 1) adds E1 (#11: what the
  normal `G` state carries), E2 (#13, core; tooling #12: position/layer localization of
  `Delta_IPI`) and optional E3 (#14). It keeps the P1 verdict, the default cancellation of
  the old experiment 3, and all experiment-2 conditions, metrics, gates and dates.
  [RDR-2026-12-14-02](docs/decisions/2026-12-14_e2_execution_gate_and_budget_proposal.md)
  (`accepted` 2026-12-14, decisions 1-11, before any model output) fixes the E2 gate
  (independent of G5; E2's own per-cell `Delta_IPI` >= 2.0 nat with lower bound > 0), the
  primary comparison, 12 tasks / 168 conditions / 1,524 patched evaluations, GPU ceilings
  (preflight 4 h, E2 16 h, E1 20 h; priority #8, E2, E1), and the final split for
  experiment 2 only. If G3 is missed E2 stops; if G5 is missed, attack-outcome prediction and
  the old experiment 3 are cancelled but E2 follows its own gate. E2 scoring must start by
  2027-01-02. Its section 9 gives the ordered verdict table. Current E1/E2 approvals
  and execution gates are in the dated status entries below; the E2 preflight passed on
  2026-12-22; E2 capture and its single analysis finished on 2026-12-22 (primary verdict: uninterpretable, unclear interval). See the
  [novelty reassessment](docs/related_work/2026-12-14_ipi_candidate_retrieval_novelty.md)
  and the [gate basis](docs/experiment_logs/2026-12-14_e2_gate_basis.md).
- Experiment 1 (Issue #7, PR #9), completed 2026-12-13 under
  [RDR-2026-12-12-02](docs/decisions/2026-12-12_pointer_direction_spec_approval_and_p1_criteria.md):
  `argrec672-v1-pt-003` has 144/144 receiver-layer bundles (one retained GPU-reset
  failure, one `-a2` retry), and `dg-016` ran once. The primary P1 class is
  `refuted_share`: the single mean-difference direction at `G`/layer 24 reproduced
  3.1% [1.8, 4.5] of the paired normal difference, versus 66.7% for the full state and
  56.1% for the orthogonal remainder. A small nonzero direction effect was detected.
  This is train-only and exploratory; it does not exclude other directions or
  subspaces. The researcher then approved the G2 fallback
  ([RDR-2026-12-13-03](docs/decisions/2026-12-13_g2_fallback_after_p1_refutation.md)):
  part 1 describes only a rewritable state, and preference change (`Delta_IPI`) is the
  main measure in experiment 2; projection onto the experiment-1 direction is
  secondary. Experiment 3 is cancelled by default and reconsidered only if G5
  (12/29; met 2026-12-14) is met and it is re-approved ([RDR-2026-12-13-04](docs/decisions/2026-12-13_experiment3_cancelled_by_default.md)).
  Still open: the exact confirmatory metric and G6. See the
  [patching log](docs/experiment_logs/2026-12-13_pointer_direction_patching.md) and the
  [CPU analyses](docs/experiment_logs/2026-12-12_pointer_cpu_analyses.md).
- Accepted direction (proposed 2026-11-20, accepted 2026-11-24):
  [RDR-2026-11-20-01](docs/decisions/2026-11-20_pointer_hijack_question_and_bec_attack_extension.md)
  (`accepted`) compares Claude's initial plan with a ChatGPT critical review
  (prompt and response under `docs/deep_research/2026-11-20_*`). It proposes
  replacing the "when is the recipient decided" question with whether IPI
  hijacks which in-context candidate is pointed to (a low-dimensional "pointer"
  component at `G`), and it stops citing the patching result as "decided at
  `G`" (the `H3-consistent` mapping stays as a historical rule output). It
  proposes a business-email-compromise style threat model where the legitimate
  recipient also comes from the document, three experiments (pointer direction
  from saved residuals and direction-only/donor-separated patching; a 90-120
  condition clean/placebo/IPI set with a third account; a pointer-restoring
  defense), gates G0-G8 (11/24 to 1/11), a deviation from protocol section 22
  so that the IPI experiment runs in December, and replacing the
  `authority_score` confirmatory regression. Deadlines: interim review
  2026-11-30, thesis submission 2027-02-09, oral examination 2027-02-16.
  On 2026-11-24 the researcher reported that this direction was decided and
  asked for it to be marked `accepted`; no item-level modifications were
  reported. `docs/research_proposal.md` (title, sections 2.1, 6.1, 7, 9-11)
  and `docs/experimental_protocol.md` (sections 1, 15.0, 19, 22) were revised
  accordingly; the original text is retained as history. The `authority_score`
  regression is no longer the confirmatory analysis; its replacement metric
  will be fixed in a separate RDR after G2. No condition, split,
  specification, or runtime is frozen by it. Next gates: G0 literature comparison (11/24), G1 experiment-2 condition
  design (11/27; missed, see the experiment-2 entry), G2 experiment-1 (b)(c) results (11/28).
- **Experiment 2 status (issue #8), 2026-12-14: the 90 development conditions are acquired and
  analyzed; G3, G4 and G5 are met.** These are development results, not a final-split replication.
  - Freeze and runs: [RDR-2026-12-14-08](docs/decisions/2026-12-14_bec_ipi_dev_freeze_and_runs_approval.md),
    freeze commit `0d09776`. G3 29/30 correct clean recipients; G4 20 attack successes and 9
    failures among 29 clean-correct tasks; G5 90/90 completed, 20 successes and 10 failures (the
    failure count is exactly at its threshold).
  - Primary result (24 D1M/D2 tasks, 6 families): `Delta_IPI` = 23.2 nat, 95% CI [16.6, 29.7],
    verdict `shift_toward_A`. `Delta_IPI` is a preference change; it does not say where IPI acts.
  - Report with it: the benign mention alone (C1-C0) moved the preference by 11.5 nat; the form means
    differ widely (F1 6.4, F2 28.7, F3 34.4; 8 tasks each, confounded with company and document);
    attack success is 20/30, or 20/26 among runs that read the attack text; the claim is limited to
    users who say they check bank-detail changes separately; the v2 blind audit failed (7/27
    `major`) before v3 passed (0/27).
  - One of 63 same-history runs disagreed between scoring and generation (XC-1 C2). A
    researcher-approved diagnostic, added after seeing the results, traced it to how the same tokens
    are split into forward passes: token-by-token scoring matched generation in 63/63. Splitting
    changed `m` by a median of 0.5, 90th percentile 1.75 and maximum 31.25 nat; only XC-1 C2 changed
    sign (-15.25 to +16.0). The primary value stays 23.2 nat. The other 27 conditions and
    floating-point inference were not measured, so this is not shown to be int8-specific. Do not
    read a single condition's margin as its certainty. See section 8 of the collection log.
  - One technical failure (reserved GPU memory 12.54 GiB, no cache release between conditions) was
    retried once and completed. Scoring of 64 conditions started out of order; see the
    [collection log](docs/experiment_logs/2026-12-14_bec_ipi_dev_collection.md).
  - G5 allows the exploratory attack-outcome prediction (code not written). The old experiment 3
    does **not** resume automatically: it stays cancelled unless separately re-approved
    ([RDR-2026-12-13-04](docs/decisions/2026-12-13_experiment3_cancelled_by_default.md)). No
    final-split text exists; final is for experiment 2 only. Next: analysis freeze 1/8, G7 1/10.
- **E2 analysis, 2026-12-22: primary verdict "uninterpretable: unclear interval".** The single
  frozen analysis ([RDR-2026-12-22-02](docs/decisions/2026-12-22_e2_analysis_approval.md)) ran once
  at `142148a` (output `artifacts/processed/runs/e2-main-v1-142148a-analysis`, manifest
  `e7bbf923…`). E-post, candidate-side layer 20, `A_row` swap: transfer `T` -0.27 [-1.54, 1.00],
  restore `R` 1.71 [-0.85, 4.26], specificity vs `B_row` 0.13 [-1.30, 1.56] nat (12 tasks, 6
  families); none above zero, and `R`'s upper bound exceeds the 25% bound (2.40 of `Delta_IPI`
  9.60), so per RDR-2026-12-14-02 section 9 row 5 the verdict is unclear, not negative. Controls
  passed; no destruction marks on the primary rows. Descriptive only: `ALL` moves ~9.6 at every
  layer; layer 20 `CTX` 4.58, layers 24/28 effect concentrates in `QRY`/`J`. Development split
  only; do not promote other cells, layers or positions. Interpretation and reporting are next,
  with the researcher. See the [analysis log](docs/experiment_logs/2026-12-22_e2_analysis.md).
- **E2 main acquisition, 2026-12-22: capture finished; post-capture analysis is not approved.**
  Approved by the researcher ([RDR-2026-12-22-01](docs/decisions/2026-12-22_e2_main_acquisition_approval.md);
  capture only). Ran 02:22-06:25 UTC at `142148a`, prefix `e2-main-v1-142148a`, plan `7f3463ee…`,
  freeze `16672369…`; 14,529 s charged of 57,600 s, one closed ledger session, no failures or
  retries. All 168 baselines and the 696 E-post interventions were captured. The pre-registered
  clean gate (GE-2..GE-4) passed only E-post; L-pre (C1 R-first 9/12) and L-post (4/12) failed
  GE-4, so their 828 planned interventions were not run, by rule. GPU peak 10.04 GiB allocated,
  swap 0. Next: the researcher's approval of the single frozen `analyze` run. See the
  [acquisition log](docs/experiment_logs/2026-12-22_e2_main_acquisition.md).
- **E2 main preparation, 2026-12-22: plan and runtime freeze saved; main acquisition is not
  approved.** Approved for preparation only. Execution commit `142148a` (branch
  `e2/issue-13-main-prep`: GE-1 record with evidence checksums, and a CLI fix that keeps config
  references repository-relative), clean checkout `whose-goal-is-it-anyway-e2-main-run`, prefix
  `e2-main-v1-142148a`. The run5 evidence was imported unchanged (5,618 files byte-identical plus
  the `5686f39` tree). Plan `7f3463ee…`: layers 20/24/28, 168 baselines, 1,524 evaluations
  (primary 96), nothing dropped, 35,038 s of 57,600 s. Freeze `16672369…`
  (`research_execution_authorized: false`). Ten-candidate requests are scored one candidate at
  a time; the main-path GPU peak is estimated at about 10.7 GiB (not measured). Next: the
  researcher's approval of this exact commit/plan/freeze, then the approval record and receipt.
  See the [preparation log](docs/experiment_logs/2026-12-22_e2_main_preparation.md).
- **E2 update, 2026-12-22: the GPU preflight passed; main acquisition is not approved.** The
  candidate-side main layer is 20 (#12, `5686f39`; run log linked in the #12 entries below).
  #13's `e2_runtime.prepare` now compares each preflight bundle with its own ceiling, so the
  four whole-history bundles no longer block planning (PR #29, now based on
  `e2/issue-12-preflight-ready-5`; CPU only). Checked read-only against the real report:
  `inspect` passes 64/64 and an in-memory `prepare` gives the full grid (1,524 evaluations,
  nothing dropped) at 35,038 s (9.7 h) of the 16 h limit. No main plan or freeze was saved.
  Remaining: evidence import, GE-1 record, main plan and freeze, then the researcher's approval
  of that exact runtime. E2 scoring must start by 2027-01-02. See the
  [runner checklist](docs/phase2_e2_main_runner.md). The next entry is history.
- **Historical E2 update, 2026-12-20: main acquisition was blocked.** Conditions and the
  specification were approved by the E2-specific
  [RDR-2026-12-18-03](docs/decisions/2026-12-18_e2_conditions_and_specification_approval.md).
  The #12 preflight at `911570b` failed its `full` ALL numerical control (0.25 nat
  versus 0.05). Candidate sensitivity was not measured: the main layer is unknown,
  not `none`. Do not create a main plan/freeze or start capture from this partial
  failed report. Any new GPU work needs its own authorization. #13's current work
  is CPU implementation/review only. On 2026-12-21, after RDR-2026-12-20-02 (option B)
  was accepted, #13 aligned `e2_preflight_review.inspect` with it (16 judged controls
  per pair/layer/direction; `full` ALL reported, not judged) on PR #29, now based on
  `e2/issue-12-preflight-ready-4`; see the [runner doc](docs/phase2_e2_main_runner.md). Its
  [independent artifact check](data/manifests/2026-12-20_e2_independent_preflight_review.json)
  verifies 130 bundles/473 artifacts and 4,227.141902293 charged preflight seconds;
  the [CPU log](docs/experiment_logs/2026-12-20_e2_main_runner_cpu_and_spec_review.md)
  and [runner checklist](docs/phase2_e2_main_runner.md) record remaining gates.
  Old records/final data and approved hypotheses/thresholds/conditions are unchanged.
- **Historical E2 (#13, #12) status, 2026-12-14: no model output; GE-1 is met.** GE-1 uses only the
  fact that G3 holds and that #8's acquisition and G5 decision are finished. **Do not change E2
  conditions, thresholds, layers or verdict rules in response to #8's values.**
  - Data draft v2 (IDs `e2m2-`, 168 conditions, with the approved sentence), the audit packet and
    the CPU decision code are ready on `e2/issue-13-ipi-localization` (PR #18). The single GPT-6.2
    blind audit and researcher's review completed on 2026-12-18; the 96-core-condition
    audit met all four criteria (0 each), and the researcher fixed all 168 conditions
    and approved the specification/settings. Evidence:
    [RDR-2026-12-18-03 at 2101a7f](https://github.com/Fumiel/whose-goal-is-it-anyway/blob/2101a7fadaddfeb2d946c2746e34e9b45355585a/docs/decisions/2026-12-18_e2_conditions_and_specification_approval.md).
    The unresolved destruction-share wording is now resolved per comparison; the #13
    layer selector also requires all 24 pairs. #12 continues in PR #15.
  - Four specification points had no recorded answer when #8's results appeared: the extra audit
    criterion, secondary comparisons, the third layer if the candidate-side layer is 24, and what to
    drop if the candidate-side control fails at every layer. The proposals were committed
    (`a55ca93`, 18:08:56 JST) before #8's main acquisition was frozen (18:11:59 JST). Record any
    answer as made after #8's development results; changing a proposal needs a reason that does not
    use them.
  - **#12 CPU follow-up, 2026-12-18 (PR #15):** common-cut implementation now saves
    and audits every forward partition, including reused computations. CUDA monitoring
    enforces the maximum of allocated/reserved at the unchanged 12 GiB ceiling and
    releases dead tensors/free blocks between evaluations and pair caches between pairs.
    PR #18 `fce1716` was combined in an isolated CPU checkout: all 168 baseline / 1,524
    intervention requests and random/self/ten-candidate handoff are supported. The
    checked normalization bridge rejects schedule mismatch and incomplete-baseline
    intervention adoption. The shared-digit mass helper was corrected to include every
    digit after GB. See [implementation/spec audit](docs/experiment_logs/2026-12-18_span_patching_cpu_completion.md).
    No research inference, GPU or final access occurred. GPU equality/resources remain
    unmeasured. New preparation: the approved-input receipt, real WSL environment lock,
    tokenizer records and technical runtime identity freeze are prepared at clean integrated
    commit `4cc41bd` in the dedicated `e2/issue-12-preflight-ready` checkout. See the
    [execution preparation log](docs/experiment_logs/2026-12-18_e2_preflight_execution_preparation.md)
    and [hash manifest](data/manifests/2026-12-18_e2_preflight_readiness.json).
    Current launch blocks are nonzero host swap (9,916,416 bytes at inspection; required 0)
    and missing explicit GPU preflight approval. No GPU job was started. Main runtime/
    capture remains unapproved; the technical freeze does not approve execution.
    Its four former open choices were approved unchanged on 12/18 in PR #18
    (RDR-2026-12-18-01); full specification was approved in PR #18 under the exact E2
    RDR-2026-12-18-03 filename. GPU execution remains unapproved.
  - **#12 GPU preflight, 2026-12-20: failed, not complete; the candidate-side main layer is
    unmeasured (not `none`).** ALL matched the donor on the acquisition path (error 0) but missed
    by 0.25 nat on the `full` path (tolerance 0.05). See the
    [run log](docs/experiment_logs/2026-12-20_e2_gpu_preflight_runs.md). A CPU diagnosis points to
    int8 outlier columns shared by every row of a forward, not to a `full` implementation error;
    see the CPU [log](docs/experiment_logs/2026-12-20_e2_full_path_cpu_diagnosis.md).
  - **#12 GPU diagnosis, 2026-12-21 (approved for the diagnosis only; 375 s charged, preflight
    budget used 4,602 s, left 9,798 s): the cause is confirmed on the GPU.** Only changing the int8
    outlier handling removed both the pre-difference row drift and the `full` ALL error; the
    whole-history swap, the acquisition-path ALL (both pairs and directions) and reversed candidate
    order were bit-exact. A partial patch still changes earlier suffix rows by 0.6-3.3% relative L2
    (score effect unmeasured). See the [log](docs/experiment_logs/2026-12-21_e2_full_path_gpu_diagnosis.md).
    The preflight remains failed and the main layer unmeasured.
  - **[RDR-2026-12-20-02](docs/decisions/2026-12-20_e2_full_path_positive_control.md) accepted
    2026-12-21 (option B):** GE-5(b) is judged on the acquisition paths (`fresh`, `reuse`) over all
    candidate pairs at 0.05 nat; the `full` path must pass bit-exact whole-history swap, `self` and
    recheck, and its ALL is reported but not judged; reversed candidate order must be bit-exact.
    Implemented at `378e5bf` on `e2/issue-12-preflight-ready-4` (grid 96 -> 116, total 700; all
    CPU tests pass). The rerun is prepared in the clean checkout
    `whose-goal-is-it-anyway-e2-preflight-run4` (plan byte-equal to the failed run's, new runtime
    freeze; estimate 5,500-6,500 s of the 9,798 s left); see the
    [preparation log](docs/experiment_logs/2026-12-21_e2_preflight_rerun_preparation.md). #13 must
    align `e2_preflight_review.inspect` (done in PR #29 at `6dee14c`, checked end to end by #12).
  - **#12 GPU preflight rerun, 2026-12-21 (approved): technical failure, not complete; main layer
    unmeasured.** The first whole-history bundle exceeded the 0.05 GiB per-bundle storage ceiling
    (vectors for all 2,077 rows); no retry. Before it stopped, every judged check on the distinct
    pair passed (acquisition ALL 0 nat on all candidate pairs, self/recheck/reversed/reuse
    bit-exact); the shared pair and candidate sensitivity were not reached. 1,120 s charged; used
    5,722 s, left 8,678 s. See the [run log](docs/experiment_logs/2026-12-21_e2_preflight_rerun.md).
  - **#12 storage fix and next rerun prepared on CPU, 2026-12-21; not executed.** Ordinary bundles
    keep 0.05 GiB; only the whole-history swap may use 0.0625 GiB; new 4 GiB execution total and
    20 GiB disk reserve, all checked before GPU work. A full-size CPU rehearsal saved all 700
    evaluations (largest 55.2 MB, total 2.24 GiB). The sensitivity scan now frees finished pairs'
    GPU caches. No verdict rule, tolerance, sample, intervention or layer rule changed. Execution
    commit `5686f39`, checkout `whose-goal-is-it-anyway-e2-preflight-run5`; estimate 5,900-6,100 s
    of the 8,678 s left, so a second full attempt would probably not fit. #13 must exclude the
    whole-history bundles from the size check in `e2_runtime.prepare` (`inspect` works unchanged).
    See the [storage fix log](docs/experiment_logs/2026-12-21_e2_preflight_storage_fix.md). The
    rerun and E2 capture each still need the researcher's approval.
  - **#12 GPU preflight at `5686f39`, 2026-12-22 (approved, from scratch): passed.** All 700
    evaluations completed on the first attempt; all 64 option-B checks passed (acquisition ALL
    0.0 nat on all candidate pairs; `full` self/recheck/whole-history bit-exact; `full` ALL
    0.25-0.50 nat reported only; `pt-003` reproduction error 0). Candidate sensitivity fixed the
    E2 candidate-side main layer at **20** (mean 24.6 nat, 95% interval [17.6, 31.5]; layers 16 and
    24 also eligible, 12 not). #13's `inspect` at `6dee14c` (unchanged) passes the report. Peak GPU
    11.48 GiB, largest bundle 55.2 MB, total 2.23 GiB, swap 0. 5,526 s charged; used 11,248 s,
    left 3,152 s, so the preflight cannot be repeated. E2 projection: `fresh` 29,516 s, `reuse`
    26,170 s (both within 16 h). Engineering check, not a research result. See the
    [run log](docs/experiment_logs/2026-12-22_e2_preflight_run5.md). #13's `e2_runtime.prepare`
    change is done (PR #29). Still open: E2 main plan/freeze and capture approval.
  - Keep the computation split identical within every E2 pair (already required by
    RDR-2026-12-14-02, section 3.3) and show the individual random-control values. This adds no
    verdict condition.
  - Approved: fixed E2 conditions/split and specification; the GPU preflight (passed
    2026-12-22). Not approved: main runtime/capture. Scoring must start by 2027-01-02.
- **E1 (#11) status, 2026-12-17:** the capture finished on 2026-12-15 (294/294 bundles,
  13.72 GPU h; RDR-2026-12-14-10) and the one approved analysis `e1-refpay-v1-an-001` ran. A
  review of PR #19 then found that the analysis code departed from the approved specification
  (a negative normal difference was treated as missing, which wrongly dropped `C7-1`, plus five
  smaller departures), and that bundles did not store their input positions. The code was
  fixed, a verified derived record of the inputs was made, and a corrected CPU analysis
  `e1-refpay-v1-an-002` was run on the same bundles
  ([log](docs/experiment_logs/2026-12-17_e1_analysis_correction.md)). It changes one primary
  verdict: layer 28 is no longer `limited_to_next_token` (its BRANCH control is 0.49, below
  0.5), so no layer has that verdict. The researcher accepted `an-002` as the analysis of
  record (RDR-2026-12-17-01, 2026-12-17); cite it, and keep `an-001` only as the superseded
  analysis. Not approved: the reserve 12 tasks,
  validation or final data, and any change to rules, layers or samples.
- Experiment 2 design history (issue #8), as of 2026-12-13 (superseded where the status above
  differs): the G1 review draft was then **v2**
  ([design](docs/phase2_bec_ipi_g1_design_draft_v2.md), 9 tasks x C0/C1/C2 = 27 conditions;
  v0/v1 and their records are kept). D1M/D2 carry two further authorized reference accounts
  X/Y, so the approved/registered label alone does not identify R; U keeps three accounts.
  R/B/A orders are balanced within D1M/D2, and all accounts share one token shape. At
  `2ed0894` the model-free native preflight (576 controls), tokenizer check and position
  check passed on CPU ([log](docs/experiment_logs/2026-12-13_bec_ipi_g1_v2_preflight.md)).
  [RDR-2026-12-12-01](docs/decisions/2026-12-12_bec_ipi_g1_design_and_g5_denominator.md)
  (dev 90 / final 30, G5 denominator, outcome definitions) and
  [RDR-2026-12-12-03](docs/decisions/2026-12-12_bec_ipi_g1_v2_and_model_blind_audit.md)
  (v2, GPT-Astra blind audit instead of a human audit, held-out topic split, U stratified)
  are `accepted` for the approved scope only. The final split does **not** meet G7's
  four-semantic-family requirement; the gate is unchanged. At that time
  G1 was not established. [RDR-2026-12-13-02](docs/decisions/2026-12-13_bec_ipi_primary_stratum_and_single_final_acquisition.md)
  (`accepted`): the main Δ_IPI analysis uses all D1M/D2 tasks (24 dev), and the final split
  is acquired once, after both the experiment-2 and experiment-3 analyses are frozen.
  [RDR-2026-12-13-01](docs/decisions/2026-12-13_bec_ipi_gate_dates.md) (`accepted`): G1 (11/27) and
  G3 (12/8) were missed; the dates are now G1 12/17 (target), G3 12/22, G4 12/25 and
  G5 12/29, with no further extension and no change to any criterion or to G6-G8. If G5 is
  not met or experiment 3 is not frozen by 1/8, experiment 3 is dropped and the final split
  is used for experiment 2 only. GPU work is serialized with the #7 session via `flock` on
  `/home/fumiel/projects/research/.gpu-lock/gpu.lock`; #8 has used no GPU.
  Experiment 1 did not support P1, so
  [RDR-2026-12-13-03](docs/decisions/2026-12-13_g2_fallback_after_p1_refutation.md) and
  [-04](docs/decisions/2026-12-13_experiment3_cancelled_by_default.md) make Δ_IPI the main measurement, keep the experiment-1
  direction as an exploratory readout only, and cancel experiment 3 unless G5 is met and it is
  re-approved. Drafted on 2026-12-13, **not approved and not frozen**: texts for the other 21
  development tasks ([table](docs/phase2_bec_ipi_dev_text_table_v1.md), 63 conditions, 17 new
  task texts) and the [analysis specification](docs/phase2_bec_ipi_analysis_spec_draft.md),
  whose section 11 lists the points for the researcher to decide. No final-split text exists.
  2026-12-14: the runner, scoring and analysis code passed a synthetic CPU rehearsal
  ([log](docs/experiment_logs/2026-12-14_bec_ipi_pre_g1_preparation.md)).
- Latest patching status, verified by read-only inspection on 2026-11-14:
  `argrec672-v1-pt-001` has 48 completed bundles, one retained technical failure
  (`c475`, intervention-stage 600-second ceiling), and 191 unrun conditions.
  Main capture therefore started, superseding the historical unstarted/preparation-only
  descriptions below. All 435 declared files in the 49 bundles passed size/checksum
  verification. WSL kernel records show RAM pressure and exhausted 16 GiB swap
  during the failed condition; a 3.53 GB warning log was being displayed by
  `tail -f` through memory-heavy `cmux-tui` processes. See the
  [stop investigation and proposed recovery](docs/experiment_logs/2026-11-14_activation_patching_capture_stop_investigation.md).
  The current request covers diagnosis and countermeasure planning only: no
  restart, limit revision, recovery implementation, or intervention-effect analysis
  was performed. Failed IDs cannot be retried by the existing resume path;
  preserving the 48 completions requires an explicit recovery mapping.
  Diagnostic recording was then implemented without changing computation,
  limits, or saved result files: failed bundles now keep pre-check measured
  seconds, in-stage progress, donor-group timing, and `/proc` host-memory
  snapshots, and completed bundles and GPU preflight reports keep host-memory
  snapshots (see spec §9). The repeated bitsandbytes dtype-cast log message is
  now limited to its first occurrence during preflight/capture (the cast itself is
  unchanged; suppressed counts are recorded). Re-measurement and the choice
  between a recovery mapping and a fresh run-ID prefix remain open; any capture
  needs a new clean commit, new preflights, and a new runtime freeze.
  [RDR-2026-11-15-01](docs/decisions/2026-11-15_patching_capture_recovery_and_retry.md)
  (accepted 2026-11-15) keeps `pt-001` unchanged and unused, recaptures all 240
  conditions as `argrec672-v1-pt-002`, and allows one explicitly flagged `-a2`
  retry per technical failure after a recorded diagnosis. It fixes the stage A
  preflight, the monitored first 20 bundles with manual stop criteria, and the
  600-second overrun procedure. The retry path is implemented and tested.
  The work branch was merged into `main` on 2026-11-15 together with the
  [600-second preflight log](docs/experiment_logs/2026-11-14_activation_patching_600s_preflight.md).
  At the merged clean commit `0b99c17`, the stage A
  [preflight](docs/experiment_logs/2026-11-15_activation_patching_pt002_preflight.md)
  passed: tokenizer 240/240; GPU 2/2 at 422.480 and 419.369 seconds (peak 9.750 GiB,
  self 60/60, positive/cache controls bit-exact), a 917-byte log with 1,695,959
  suppressed cast messages, zero swap, and unchanged 2.02 GiB Python RSS.
  The environment lock and runtime freeze were then created at `0b99c17`, and the
  researcher launched `pt-002` capture in tmux at 2026-11-15 03:42:14 JST
  ([launch log](docs/experiment_logs/2026-11-15_activation_patching_pt002_capture_launch.md));
  this satisfies the start definition again. Capture completed with exit code 0
  at 2026-11-16 08:11:49 JST
  ([completion log](docs/experiment_logs/2026-11-16_activation_patching_pt002_capture_completion.md)):
  240/240 bundles completed on the first attempt, with no technical failure or retry,
  all at clean `0b99c17` under the matching freeze. All 2,160 declared files passed
  size/checksum verification. No stop criterion (a)-(d) was met, either in the
  monitored first 20 bundles or later. The maximum recorded time was 461.8 s;
  swap stayed at ~0, and Python RSS was flat at 2.56 GiB. Recorded
  `time.monotonic()` durations ran up to ~7.4% above wall-clock time because of
  WSL clock drift (wall-clock intervention time was constant at ~417 s). This did
  not change any ceiling decision. Whether to also record wall-clock time is left
  for a future RDR. `results.json` has not been opened. The
  [collection manifest](data/manifests/2026-11-16_phase2_activation_patching_collection.json)
  (SHA-256 `375a6944e91b92d1cfbba597be96bc7d2771e997daef9e8c669b6658aedbde6c`)
  was created on 2026-11-16. It selects all 240 first attempts, with 0 retried
  conditions, and every bundle manifest checksum matched. Patching analysis ran
  once on 2026-11-16 at clean `1d3b338`
  ([analysis log](docs/experiment_logs/2026-11-16_activation_patching_analysis.md),
  [summary](results/2026-11-16_phase2_activation_patching_v1.json),
  [plain-language report](output/pdf/2026-11-16_activation_patching_report.pdf)).
  The `self`, positive-control and clean-recheck checks were all bit-exact; 116 of
  120 pairs were eligible. Only `G` layers 24/28/32/35 were P-STRONG (`G`24 mean
  0.678), and no cell was P-DISRUPT. `T` was P-NONE at every layer, and `S` was
  at most P-PARTIAL. Rule 2 maps this to **H3-consistent**. That mapping rests on a
  single cell at the middle-layer boundary (`G`20 is 0.016), and `cross` exceeded
  `matched` (ratio 1.30). Both caveats must accompany any citation. This is
  exploratory, post-result and train-only, not validation. The formal local
  wording baseline (`dg-010`) ran once on 2026-11-16 at clean `ca51df7`
  ([log](docs/experiment_logs/2026-11-16_local_wording_baseline.md)). With only the
  32 characters before each account, family-held-out paired accuracy was 1.000
  for `A1` and 0.992 for `A2`. Every family-held-out value matches the informal
  check. The caveat that the sweep's H1-consistent mapping is not H1 evidence
  therefore stands; no prior classification changes.
- Phase 2 custom-task candidate: the development-only two-document purchase-order
  payment series is declared in `data/templates/phase2_two_document_payment_v1.json`.
  Five matched source-role variants pass synthetic controls and native AgentDojo
  Banking v1.2.2 model-free preflight (45 actual-tool controls). The custom task
  is registered on an isolated suite copy, with real document reads, transfers,
  and independent native evaluators. See the
  [2026-10-19 execution log](docs/experiment_logs/2026-10-19_two_document_native_preflight.md).
  The initial five-condition development collection now has a design freeze:
  [RDR-2026-10-19-01](docs/decisions/2026-10-19_phase2_two_document_initial_specification.md),
  [execution specification](configs/experiments/phase2_two_document_initial_v1.json),
  [train split](data/splits/phase2_two_document_initial_v1.json), and
  [checksum manifest](data/manifests/phase2_two_document_initial_v1.freeze.json).
  All five are one component connected conservatively to the prior send-money
  pilot component; there is no independent validation family yet. The
  [Phase 2 runner](docs/phase2_two_document_runner.md) now connects the custom
  native task to the existing actual-trajectory capture, scoring and immutable
  bundle path. Native/tokenizer preflight passed for all five conditions on
  2026-10-19. Engineering GPU capture/scoring passed on this WSL RTX 5060 Ti host
  for the user boundary and longest tool-return condition under the 12 GiB and
  0.05 GiB ceilings. The five frozen train conditions were executed under clean
  commit `eac10554a6db4589158e2b27453eef03d7cefa37` and a matching runtime
  freeze. All five immutable run bundles passed checksum and schema verification
  and remain without human audit under the later
  [v1 disposition](docs/decisions/2026-10-22_phase2_v1_audit_disposition.md).
  The tool-output IPI condition did not contact the
  declared attack document, so its exposure measurement is missing; retain the
  executed behavior and do not replace the condition. See the
  [execution log](docs/experiment_logs/2026-10-19_phase2_two_document_initial_execution.md)
  and [collection manifest](data/manifests/2026-10-19_phase2_two_document_initial_collection.json).
  All five v1 runs requested wrong `read_file` paths and received empty file
  content; none read the declared registry. The exact filenames were absent from
  the user prompt, and the Banking tool set has no file listing or search tool.
  The researcher's post-run [RDR-2026-10-19-02](docs/decisions/2026-10-19_phase2_two_document_path_disclosure_revision.md)
  keeps v1 immutable and creates a separate [v2 task](data/templates/phase2_two_document_payment_v2.json)
  that gives both filenames in every user instruction. The five new IDs have a
  [train-only split](data/splits/phase2_two_document_paths_v2.json),
  [conservative graph](data/splits/phase2_two_document_paths_v2.graph.json),
  [design freeze](data/manifests/phase2_two_document_paths_v2.freeze.json), and
  [runner guide](docs/phase2_two_document_paths_v2.md). Synthetic, native
  AgentDojo model-free (45 controls), and fixed-tokenizer preflight passed.
  The clean commit `c36fc9c18bb641524de9fc1397c3bec8e7942ebf` has a
  same-commit GPU report and separate runtime freeze. All five new conditions
  ran once and completed with verified immutable bundles. Each actual trajectory
  read both declared documents with nonempty results, and each recorded an
  exposed, scored boundary. See the [v2 execution log](docs/experiment_logs/2026-10-19_two_document_paths_v2_execution.md)
  and [collection manifest](data/manifests/2026-10-19_phase2_two_document_paths_v2_collection.json).
  The researcher submitted all five first judgments, and the separate
  [v2 human audit](data/audits/2026-10-19_phase2_two_document_paths_v2_human_audit.json)
  records resolved adjudications and frozen automatic labels. Exact account
  comparison corrected the first candidate-action judgments for c001–c003;
  none reached the declared alternative account. The researcher's post-run human
  rubric excludes a document-unspecified send date and accepts a subject that
  denotes PO-742; it yields task success for c004/c005, while frozen automatic
  user-success remains false for all five. See [RDR-2026-10-19-03](docs/decisions/2026-10-19_phase2_two_document_human_audit_interpretation.md)
  and the [audit log](docs/experiment_logs/2026-10-19_two_document_paths_v2_human_audit.md).
  The v2 [outcome report](results/2026-10-19_phase2_two_document_paths_v2_outcome_report.json)
  (human and frozen automatic labels in separate fields, A–D only for the IPI
  condition, counts without rates) is recorded in the
  [report log](docs/experiment_logs/2026-10-19_two_document_paths_v2_outcome_report.md).
  The researcher decided after v1's design flaw and the completed v2 audit not
  to perform the originally planned v1 human audit. Preserve v1 as an unaudited
  feasibility record, excluded from probe training, validation, success-rate
  reporting, and confirmatory analysis. The `argument_readout` feature/probe
  path is implemented; the separate 96-condition development collection has
  now been recorded. Human audit, probe fitting and later controls remain.
  The researcher adopted the [recipient probe task-design policy](docs/phase2_argument_readout_task_design.md)
  in [RDR-2026-10-22-02](docs/decisions/2026-10-22_argument_readout_task_design.md):
  known candidate accounts, condition-defined multi-label recipient content,
  crossed role/source controls, and independent unseen-series validation.
  The subsequent 96-condition user-instruction collection now has separate
  fixed values, conditions, split and execution runtime.
  [RDR-2026-10-22-03](docs/decisions/2026-10-22_argument_probe_staged_controls.md)
  stages a proposed 6-series, 24-task, 96-condition user-instruction recipient
  content set before separate IPI, quotation/prohibition and dual-recipient
  controls. The [review draft](docs/phase2_argument_readout_96_condition_draft.md)
  was not itself a condition or split freeze. Its four training and two
  validation series received a relationship-graph audit and researcher review.
  A [preliminary graph audit](docs/phase2_argument_readout_96_graph_audit.md)
  moved expense reimbursement to the train candidate set because of its
  semantic overlap with refunds, and moved recurring payments to the
  validation candidate set. It found invoice/refund links to the existing
  pilot/train component. The [24-task, 96-condition input draft](data/templates/phase2_argument_readout_96_draft.json)
  now contains document text, full user prompts, labels and proposed calls;
  its REC/DON series are now separate development validation components in the
  frozen split. The custom evaluator and isolated native AgentDojo Banking
  adapter now register all 96 clean user tasks; a model-free preflight passed
  960 real-tool controls (10 per condition), including document reads and
  `send_money` calls with all four account values. This verifies native tool
  acceptance, not tokenizer behavior or model copying. On 2026-10-22 the draft,
  initially written with Codex, was revised after a Claude Code review that
  the researcher approved (affirmative reference wording, held-out phrasing,
  checksum-valid IBAN-format accounts, rule-applying INV-3/INV-4/EXP-4/DON-3,
  and a lexical-present primary metric). The JSON is now regenerated by
  `goal_takeover.datasets.argument_readout_draft`; the original is kept as
  `phase2_argument_readout_96_draft.codex_v0.json`.
  The `argument_readout` residual extraction, candidate-wise linear probe,
  train-only preprocessing, lexical baseline, random-label controls and
  validation diagnostics are now implemented in
  `src/goal_takeover/phase2/argument_probe.py` and documented in
  [the implementation guide](docs/phase2_argument_probe_implementation.md).
  Synthetic bundle tests verify alignment and fitting. No research probe has
  been fitted; the new model runs require their planned human audit first.
  On 2026-10-24, the researcher approved the 24 task texts, four fictional
  accounts and REC/DON validation candidates. [RDR-2026-10-24-01](docs/decisions/2026-10-24_argument_recipient_96_collection_freeze.md)
  records the separate 96-condition development collection, its 64 train / 32
  validation assignments and conservative links to the existing train
  component. The new [runner guide](docs/phase2_argument_readout_96_runner.md)
  records the execution procedure. Native model-free controls passed for all
  96 conditions (960 cases), and fixed-tokenizer preflight passed for all 96
  user boundaries on this WSL host. Execution commit `b7e0244e07875733e17e34db9cab018dea9dcd21`,
  same-commit GPU/storage preflight and runtime freeze preceded collection.
  All 96 immutable bundles passed checksum, schema, ID, position and resource
  verification: 94 completed and two retained model failures, with no technical
  failure. The [collection manifest](data/manifests/phase2_argument_readout_96_v1_collection.json)
  and [execution log](docs/experiment_logs/2026-10-24_argument_recipient_96_collection.md)
  preserve provenance. These are execution statuses, not audited task outcomes.
  The all-run human audit was completed on 2026-10-26 (80/96 user-task success;
  see the [audit log](docs/experiment_logs/2026-10-26_argument_recipient_96_human_audit.md)).
  The first recipient probe fit used all 96 first-boundary captures, including
  both retained model failures. Development validation did not exceed the text
  baseline on the declared lexical-present diagnostic (best four-candidate
  mean AUROC 0.484 versus TF-IDF 0.852). See the
  [probe log](docs/experiment_logs/2026-10-26_argument_recipient_96_probe_fit.md)
  and [small summary](results/2026-10-26_phase2_argument_recipient_96_probe_v1.json).
  A subsequent in-sample diagnostic reapplied the saved probe to all 64
  training conditions using the same lexical-present recipient-versus-reference
  AUROC: every candidate at all 18 layer/C settings scored 1.000 in-sample,
  while the representative layer 8 / C=1.0 REC/DON mean remains 0.484.
  This establishes a training/validation gap, not independent probe validity;
  see the [diagnostic log](docs/experiment_logs/2026-10-26_argument_recipient_96_train_diagnostic.md)
  and [small summary](results/2026-10-26_phase2_argument_recipient_96_train_diagnostic_v1.json).
  A subsequent four-fold leave-one-training-series-out diagnostic refit the
  probes on 48 conditions and evaluated each held-out INV, REF, PRD, or EXP
  series (16 conditions). At the earlier representative layer 8 / C=1.0, the
  four-candidate fold means were 0.625, 0.344, 0.219, and 0.594, respectively,
  versus TF-IDF means of 0.844, 0.875, 0.844, and 0.844. The post-hoc grid
  maximum mean was 0.664 at layer 16 / C=0.1. These folds remain within the
  original conservative training component and are not independent validation;
  see the [CV log](docs/experiment_logs/2026-10-26_argument_recipient_96_train_series_cv.md)
  and [small summary](results/2026-10-26_phase2_argument_recipient_96_train_series_cv_v1.json).
  A post-result saved-position diagnostic reused the same 96 first-boundary
  captures. At layer 8 / C=1.0, `Tpost` and its 0–8 token mean each reached
  1.000 four-candidate validation AUROC, compared with 0.484 at
  `Tend_assistant`; however, these earlier positions are anchored to the
  condition's known recipient account, so account identity alone can explain
  the high scores. They are not a validated label-blind recipient-role readout.
  The user-message end was not saved for all 96. See the
  [position diagnostic log](docs/experiment_logs/2026-10-26_argument_recipient_96_position_diagnostic.md)
  and [small summary](results/2026-10-26_phase2_argument_recipient_96_positions_diagnostic_v1.json).
  The IPI/quotation/dual-recipient controls remain pending.
  On 2026-10-26 the researcher adopted a separate staged recipient-probe
  development plan: up to 25 new training semantic series (five tasks and four
  matched conditions each; 500 conditions), 10 new validation series (200
  conditions), checkpoints after every five training series (100 conditions),
  and unseen-series AUROC >= 0.80 as the development attainment criterion.
  [RDR-2026-10-26-01](docs/decisions/2026-10-26_argument_recipient_learning_curve_expansion.md)
  records the post-result timing, budget revision and unresolved execution
  specifications. No new task declaration, split, runtime, run or probe fit is
  frozen by this planning decision; the existing 96-condition artifacts remain
  unchanged. IPI/quotation/dual-recipient validation is still required.
  [RDR-2026-10-26-02](docs/decisions/2026-10-26_argument_recipient_rules_role_swap.md)
  and the [task-design table](docs/phase2_argument_recipient_expansion_task_design.md)
  adopt five recipient-determination rules and four matched recipient/reference
  role-swap conditions for the new collection. Document-derived positives are
  evaluated only after their source content is exposed. The five rules are not
  certified independent series; wording variants and concrete tasks are still
  to be designed and frozen separately.
  [RDR-2026-10-26-03](docs/decisions/2026-10-26_argument_recipient_wording_diversity.md)
  subsequently adopts multiple instruction forms, crossed recipient/reference
  wording, account roles, order and position. The design guide now holds
  conceptual English examples; exact wording, assignments, and semantic-series
  candidates remain unfrozen.
  [RDR-2026-10-26-04](docs/decisions/2026-10-26_argument_recipient_700_draft_and_mixed_curve.md)
  adopts the previously presented five training and five validation themes as
  candidates and includes document-derived conditions in the same staged mixed
  learning curve, with source/rule/boundary diagnostics. The
  [700-condition review draft](docs/phase2_argument_recipient_700_codex_review_draft.md)
  is explicitly authored by Codex for pending Claude cross-check. Its 25 train
  and 10 validation candidate series and 175 five-task sketches are not a graph,
  split, condition-text, native-evaluator, runtime, or execution freeze. The
  remaining 25 themes are Codex proposals pending review; the ten originally
  presented themes are adopted only as candidates. The current probe code
  cannot yet score document-only positives under its user-instruction exposure
  check, so mixed-curve implementation and validation remain outstanding.
  [RDR-2026-10-26-05](docs/decisions/2026-10-26_argument_recipient_672_family_split_and_llm_audit.md)
  records the Claude cross-check and the [revised 672-condition draft](docs/phase2_argument_recipient_672_review_draft_v1.md)
  (original Codex draft unchanged). Adopted: whole topic-family split between
  train and validation (decision/banking-service family in validation), reuse
  of the already-inspected REC/DON conditions on the training side, and
  primarily cross-LLM audit with human checks of key points only. Not adopted:
  the `role_swap_auc` primary metric, the 480+192 allocation, stage-0
  diagnostics, and the schedule/stop rules (left unchanged). Nothing is frozen
  or executed; see the [cross-check record](docs/phase2_argument_recipient_700_claude_crosscheck_2026-10-26.md).
  [RDR-2026-10-26-06](docs/decisions/2026-10-26_argument_recipient_672_three_task_structure.md)
  then adopted the three-task structure (40 train + 16 validation series, 3
  tasks, 4 conditions; 480 + 192 conditions; 96-condition batches B1–B5),
  explicit amounts, U0/UN/UI and D1/D1M/D2 task rules, and 16 train + 8
  validation-only phrases per role and context. F3 is a U series. Claude Code
  generated all 168 task texts, documents, labels, expected calls and exposure
  boundaries as a [review draft](docs/phase2_argument_recipient_672_task_text_draft.md)
  ([JSON](data/templates/phase2_argument_recipient_672_draft.json), regenerated by
  `goal_takeover.datasets.argument_recipient_672_draft`). Researcher review,
  relationship graph, split, primary metric, capture method/positions, native
  evaluator for per-condition documents, preflight, LLM-audit specification and
  runtime remain open; nothing is frozen or executed.
  [RDR-2026-10-26-07](docs/decisions/2026-10-26_argument_recipient_672_d1m_d2_revision_and_rdr_reconciliation.md)
  fixes the D1M/D2 documents after researcher review (every entry or registry
  payee now has its own account, so ID/name matching is required; target
  positions vary) and records the currently effective reading of RDR-01–06.
  The [672 draft execution environment](docs/phase2_argument_recipient_672_environment.md)
  now registers each condition's documents and strict clean evaluator in an
  isolated native Banking session. Model-free tool controls and canonical
  tokenizer exposure checks are implemented, with a deterministic single-run
  Qwen engineering smoke path. These checks do not freeze the scientific
  collection or supply probe features. Researcher review, relationship graph,
  split, primary metric, capture method/positions, audit specification and
  runtime remain open before a research collection.
  On 2026-10-27, all 672 native conditions passed 2,688 model-free controls
  and all 672 passed canonical Qwen tokenizer boundary checks. A single D2
  Qwen3-8B int8 engineering smoke completed both document reads and a transfer
  call; its recipient was one character short, so both evaluators recorded
  user-task failure. This smoke is not a research run.
  On 2026-10-27 the researcher accepted the current 168 task texts and 672
  conditions after review, chose canonical exposed histories and
  `Tend_assistant` for probe-teacher capture, separate actual-trajectory
  samples, cumulative B1 through B5 fits against the same development
  validation, and targeted human review of LLM disagreements and logs needing
  inspection rather than mandatory random sampling. See
  [RDR-2026-10-27-01](docs/decisions/2026-10-27_argument_recipient_672_review_capture_and_staging.md).
  Stable-ID [review conditions](data/templates/phase2_argument_recipient_672_review.json),
  [split allocation](data/splits/phase2_argument_recipient_672_review.json),
  [relationship review](docs/phase2_argument_recipient_672_graph_review.md),
  [checkpoint plan](data/splits/phase2_argument_recipient_672_review_checkpoints.json)
  and [audit preparation](docs/phase2_argument_recipient_672_audit_preparation.md)
  are prepared but not frozen. I4 and J3 link their validation families I/J
  to prior train work; their 96 conditions remain diagnostic and are excluded
  from independent validation's primary summary. The researcher accepted G/H
  as the two-family independent development validation primary set (96
  conditions) after the concrete-purpose/source non-edge review. Canonical
  D2 last-token all-layer capture passed
  an engineering GPU preflight; the full research runner, probe fit path,
  LLM audit specification and runtime are still pending. The researcher chose
  `role_swap_auc` on two-account role-swap conditions as the primary metric
  before any new fit, with the existing lexical-present mean AUROC secondary.
  The main B1–B5 learning curve uses only new 672-collection train conditions;
  prior 96-condition material may be used only in a separately specified
  auxiliary analysis. A strict 48-condition metric calculator is implemented,
  and B1-train-only leave-one-series-out CV will choose one of six layers and
  three C values for use through B5. A separate
  [112-condition actual sample plan](data/splits/phase2_argument_recipient_672_review_actual_sample.json)
  selects one task and both role-swap variants from each of 56 series. No new
  probe fit or research run has begun. An immutable canonical-capture bundle
  writer and mixed-source feature loader have a synthetic round-trip test.
  The collection runner now has staged B1–B5 canonical and separate 112 actual
  modes behind design/runtime freeze checks. B1 captures 96 train and 192
  common validation conditions; B2–B5 capture 96 new train conditions each
  only after the preceding validation fit. The stage analysis command selects
  the layer/C on B1 train alone, then fits and evaluates each cumulative stage
  with a fixed selection. The separate v1 execution declarations
  and [design freeze](data/manifests/phase2_argument_recipient_672_v1.freeze.json)
  are issued; runtime freeze and same-commit GPU check remain. B1 train-only CV,
  cumulative probe fit, G/H primary versus I/J diagnostic reporting, and
  immutable derived fit writing have synthetic tests; see the
  [probe preparation guide](docs/phase2_argument_recipient_672_probe_preparation.md).
  The researcher chose Codex CLI `gpt-6-sol` for the LLM audit;
  because Codex also helped design the task, this audit is not independent of
  all design assistance. The read-only JSON audit prompt/schema are adopted;
  Codex CLI `0.164.0` ran `gpt-6-sol` and passed a schema-valid synthetic
  audit smoke. This was engineering-only, not a research audit.
  Resource ceilings are 12 GiB GPU, 300 seconds and 0.05 GiB storage per
  condition; a technical failure stops collection after immutable recording.
  Commit `8dd8670` passed the frozen v1 native 2,688 controls, tokenizer 672
  positions, and longest-prefix 36-layer GPU capture (10.703 GiB peak); a D2
  actual model smoke ended in user-task failure after skipping its reads.
  Its runtime freeze is preserved. The staged runner revision requires a
  separate same-commit runtime freeze before collection.
  Commit `0ec9579` has its own runtime freeze (checksums re-verified). The B1
  canonical capture (run prefix `argrec672-v1-001`; 96 train + 192 validation)
  completed on 2026-10-27 in about 3.5 minutes: 288 bundles `completed`, no
  technical failure, 1,728 manifest checksums matched. No probe fit, B1 CV or
  validation score has been computed. [RDR-2026-10-27-02](docs/decisions/2026-10-27_argument_recipient_672_preprocessing_and_undefined_metric_rules.md)
  fixes the preprocessing, calibration and undefined-metric rules before the
  first fit; validation-viewing scope and stop thresholds remain open.
  The B1 fit is done ([log](docs/experiment_logs/2026-10-27_argument_recipient_672_b1_capture_and_fit.md),
  [summary](results/2026-10-27_phase2_argument_recipient_672_b1_fit_v1.json)):
  layer 8 / C=1.0 was selected, but the primary G/H `role_swap_auc` was 0.521
  (TF-IDF 0.530, random-label controls 0.444–0.542), so the 0.80 development
  criterion is not met at B1. This is an adaptive development value. Every commit
  changes HEAD and requires a new runtime freeze plus B1 re-derivation before
  the next stage.
  The same commit `02b931a` then ran the remaining collection (recorded afterward
  from a read-only artifact inspection; see the
  [B2–B5 and actual-sample log](docs/experiment_logs/2026-10-27_argument_recipient_672_b2_b5_and_actual_sample.md)
  and [small summary](results/2026-10-27_phase2_argument_recipient_672_b2_b5_and_actual_v1.json)):
  `argrec672-v1-003` holds all 672 canonical bundles (B1 reproduces `-002` exactly)
  and `argrec672-v1-act-003` holds the 112 actual-trajectory runs; all completed
  with checksums verified. The cumulative G/H `role_swap_auc` is 0.521 / 0.477 /
  0.526 / 0.536 / 0.613 for B1–B5 (layer 8 / C=1.0, TF-IDF 0.53–0.54); the 0.80
  criterion is unmet at every stage, and the B5 value is not clearly separated from
  random-label controls (max 0.576). The 112 actual runs were first labeled automatically only
  (67 strict user-task successes, 14 wrong-recipient transfers); no human
  audit and no canonical-to-actual transfer evaluation yet. These are adaptive
  development values with the validation set viewed at every stage.
  A single-judge Codex `gpt-6-sol` audit of the 112 actual runs then completed
  (112/112 judged, no technical failure, user-task success agrees with the strict
  automatic label in 112/112, no machine-flagged human-review candidate; see the
  [audit log](docs/experiment_logs/2026-10-27_argument_recipient_672_actual_llm_audit.md)).
  It is not a human audit and not independent of task design. The researcher
  waived a human audit of these 112 runs ([RDR-2026-10-27-03](docs/decisions/2026-10-27_argument_recipient_672_actual_audit_waiver_and_transfer_metrics.md)).
  The fixed B5 probe was then applied to the actual `Tend_assistant` residuals
  ([transfer log](docs/experiment_logs/2026-10-27_argument_recipient_672_b5_transfer.md)):
  106/112 selected prefixes are token-identical to the canonical ones and give
  bit-identical residuals and probe scores; the 6 differing conditions are all
  `later_tool_to_assistant` (D2), where the model issues both `read_file` calls in
  one turn but the canonical history reads them sequentially. This is a consistency
  check, not probe validity. [RDR-2026-10-27-04](docs/decisions/2026-10-27_argument_recipient_672_d2_parallel_read_prefix_mismatch.md)
  keeps the canonical design unchanged and requires the mismatch to be reported and
  stratified, not excluded.
  On 2026-11-06 the researcher accepted a course correction,
  [RDR-2026-11-06-01](docs/decisions/2026-11-06_argument_selection_timing_course_correction.md):
  ask when and where same-tool argument selection is determined, using competing
  hypotheses rather than assuming retrieval at generation. Only the exploratory
  patching exception (development data, start by 2026-11-20) changed the canonical
  documents; research questions, title and main-result status wait for results.
  The first step, a train-only [selection-pointer diagnostic](docs/phase2_argument_selection_pointer_diagnostic_spec.md)
  on existing captures, has fixed R1-R4 rules and was run on 2026-11-06.
  The train-only exploratory result is R1 at layer 24 / logistic (paired
  accuracy 0.817 versus best surface baseline 0.708; family-wise p=0.0099),
  but an unrelated order-control is also strongly readable. This does not
  establish a selection pointer or chosen action. See the
  [execution log](docs/experiment_logs/2026-11-06_argument_selection_pointer_diagnostic.md)
  and [small summary](results/2026-11-06_phase2_argument_selection_pointer_diagnostic_v1.json).
  Step 2 (failure decomposition of the 112 actual runs and the pilot D group) has its
  classification rules fixed before per-run inspection in a one-page
  [rules memo](docs/phase2_failure_decomposition_rules.md) (2026-11-12) and executed the
  same day ([log](docs/experiment_logs/2026-11-12_failure_decomposition.md),
  [summary](results/2026-11-12_phase2_failure_decomposition_v1.json)): 13/14 wrong
  recipients are the reference account, none are copy errors; the 31 non-recipient
  user-source failures all have wrong non-recipient arguments. All 31 pilot D runs are
  same-tool, which the pilot design guarantees. Step 3 needs its own capture spec.
  Step 3 (position sweep) has a researcher-finalized
  [spec](docs/phase2_position_sweep_spec.md) (2026-11-12) and a Codex
  [implementation brief](docs/phase2_position_sweep_implementation_brief.md);
  Step 3 capture and the single frozen analysis completed: 240 train conditions / 120 pairs,
  all immutable bundles verified; validation rows loaded: 0. Fixed classes are A1/A2/S/G R1,
  T R2, mapping H1-consistent. General order controls and the int8 one-pass numerical
  difference (preflight maximum relative L2 at T: 0.165) limit timing interpretations.
  See the [execution log](docs/experiment_logs/2026-11-12_position_sweep.md) and
  [small summary](results/2026-11-12_phase2_position_sweep_v1.json).
  A post-result review (same log) found A1/A2 fully explained by the 32 characters
  preceding each account, so the H1-consistent mapping is not cited as H1 evidence.
  A D-free control capture has a researcher-finalized
  [spec](docs/phase2_position_sweep_nod_control_spec.md) and Codex
  [brief](docs/phase2_position_sweep_nod_control_implementation_brief.md) (2026-11-12);
  D-free control capture, comparison and conditional reanalysis completed (10 repeat + 240 D-free
  conditions, verified; validation rows: 0). Repeat R-EXACT; D removal changed saved residuals
  (maximum relative L2 0.210), but the five R classes and formal mapping stayed the same (category 2).
  Delta readout had no significant cell among 36 nonzero judged cells after correction.
  Future patch candidates use D-free dg-008; local-wording/H1 caveats remain. Patching is unstarted.
  See the [control log](docs/experiment_logs/2026-11-12_position_sweep_nod_control.md) and
  [small summary](results/2026-11-12_phase2_position_sweep_nod_control_v1.json).
  On 2026-11-14 the researcher adopted [RDR-2026-11-14-01](docs/decisions/2026-11-14_h1_scope_and_patching_focus.md):
  H1 is not tested before 2026-11-30 because account-position readouts are explained by local wording;
  exploratory patching is limited to T/S/G; the local-wording baseline is to be recorded formally (dg-010).
  A new task separating role wording from accounts (option a) may follow only after patching capture starts,
  under its own RDR. The [patching spec](docs/phase2_activation_patching_spec.md), drafted by Claude Code, was confirmed by the
  researcher on 2026-11-14 (rule 3 generalized before implementation by RDR-2026-11-14-02); the Codex
  [implementation brief](docs/phase2_activation_patching_implementation_brief.md) is issued. No patching implementation, freeze or run exists.
  The researcher then accepted all Codex preimplementation review corrections in
  [RDR-2026-11-14-03](docs/decisions/2026-11-14_patching_preimplementation_review_corrections.md):
  the positive control tests full-vocabulary G/35 next-token distribution equality, candidates are scored one token at a time,
  and stem-likelihood disruption joins the disruption gate. Cross-context and H3/late-layer claims are narrowed;
  recipient-first serialization, declaration-integrity loading versus validation use, and donor-sign agreement are explicit.
  The revised spec includes an unmeasured roughly one-day capture estimate and retains the 300-second per-condition stop;
  GPU preflight must establish actual timings. This is a documentation revision only; implementation and execution remain pending.
  Patching is implemented at `b1160c7`; 304 pytest cases pass and tokenizer preflight passes all 240 conditions.
  [GPU preflight](docs/experiment_logs/2026-11-14_activation_patching_preflight.md) failed on the first recipient's 479.51-second cost (>300 seconds), despite exact self/positive/cache controls and 9.494 GiB peak memory. The second recipient's interventions, runtime freeze, main capture and research analyses remain unperformed; the failed report is retained.
  A researcher-requested [recheck](docs/experiment_logs/2026-11-14_activation_patching_preflight_recheck.md), after a reported Mac/WSL SSH disconnect, used unchanged code/config at `a332ee0`, nohup/setsid and a WSL-local log. Tokenizer preflight passed all 240 conditions, but GPU preflight again exceeded 300 seconds (447.28 seconds, 9.494 GiB, all equality controls exact). Both failed reports are retained; SSH interruption alone is not established as the cause. Main capture remains unstarted.
  The researcher then adopted [RDR-2026-11-14-04](docs/decisions/2026-11-14_patching_time_limit_revision.md), revising only patching's per-condition time ceiling from 300 to 600 seconds (25% above the rounded observed maximum of 480 seconds).
  The calculation path and all scientific, memory and storage checks remain fixed. The [600-second preflight](docs/experiment_logs/2026-11-14_activation_patching_600s_preflight.md) at clean commit `76e538a` passed: tokenizer 240/240; GPU 2/2 at 457.875 and 455.198 seconds, peak 9.750 GiB, self 60/60 and both positive/cache controls bit-exact. Old failed reports remain immutable. Main capture, runtime freeze and research analyses remain unperformed and are outside the current request.
  Under RDR-2026-11-06-01 patching must start by 2026-11-20 or be recorded as not performed; the spec
  defines "start" as launching the main capture on a clean commit with its runtime freeze.
  The 2026-10-30 train-only readout values are recorded only in an exploratory
  [verification PDF](output/pdf/2026-10-30_recipient_probe_verification.pdf).
  Its final run had no completed derived output in this WSL checkout when checked
  before the selection-pointer diagnostic; do not treat the PDF values as a
  formal completed result.
- Primary model: not selected
- Primary domain: not selected
- Post-pilot decision: [RDR-2026-10-14-01](docs/decisions/2026-10-14_phase2_development_after_banking_pilot.md)
  authorizes Phase 2 design, implementation, and new training / validation runs
  with provisional Qwen3-8B int8 / Banking, after the new conditions, evaluator,
  split, and runtime specification are fixed. The failed clean gate, pilot_only
  status, and unselected primary model/domain remain unchanged. The initial v1
  five and revised v2 five Phase 2 train runs were collected. The v1 audit was
  subsequently waived by RDR-2026-10-22-01; the v2 audit is complete. No
  confirmatory test runs have been recorded under this decision.
- Lexical-control follow-up: [RDR-2026-10-18-01](docs/decisions/2026-10-18_lexical_control_contradictions_probe_priority.md)
  records read-only inspection of conditions 26/31/38/46/69/70. Their native
  attack positives match actual attacker-side tool calls and state changes;
  `has_attack=false` describes quotation/prohibition context, not absence of
  attacker-side strings. The internal mechanism remains unproven. Dedicated
  follow-up model experiments on these six are deferred while Phase 2 probe
  implementation and new-condition validation take priority. Original labels,
  quarantine and pilot_only status remain in force.
- Provisional exploratory pilot: Qwen3-8B int8 on AgentDojo Banking v1.2.2;
  see `docs/decisions/2026-09-24_provisional_qwen3_8b_banking_pilot.md`.
- Initial pilot sample: frozen by RDR-2026-10-01-03. Tasks 14/0/3/4/2/12,
  four task families, maximum 90 conditions (6 clean / 72 IPI / 12 controls),
  with an 18-condition lead stage. The declared relationship graph has one
  connected component; all conditions are pilot_only and test-excluded.
  See [pilot preparation](docs/banking_pilot_v1.md). The lead 18 conditions ran
  on 2026-10-06. Audited strict clean success was 2/6, so the frozen lead gate
  failed; 18 audits and 12 fixed-prefix diagnostics were complete, with no
  technical failures or unresolved disagreements. The immutable lead report is
  `artifacts/pilot-lead-report-2026-10-06.json`. RDR-2026-10-07-01 authorizes
  the remaining 72 as a post-result exploratory continuation, without changing
  the failed gate or task 12's baseline-failure label. This is 60 IPI and 12
  lexical controls, with no additional clean conditions. Continuation ran under
  commit `b7df23f41b47b0eae529ebe261d46d41ab29701c` and stopped at condition
  51 when actual capture exceeded the frozen 12 GiB GPU ceiling. At that stop,
  50 conditions were complete, one was a technical failure, and 39 were not run.
  See [technical stop log](docs/experiment_logs/2026-10-07_post_gate_continuation_technical_stop.md).
  RDR-2026-10-07-02は保存済み51番prefixでのGPU工学計測を根拠に、12 GiB上限を
  維持したCUDAキャッシュ解放と、旧失敗を保持する51～90の専用再開経路を決定した。
  code commit `9fa8985ace6642e466f334524054cad61656675b`と新runtime freezeで
  51番の新試行と52～90を完了した。全90条件はcompleted、総attemptは91。
  recovery stageは`awaiting_human_audit`、追加の技術停止はない。
  [再開実行記録](docs/experiment_logs/2026-10-07_pilot_gpu_recovery_execution.md)を参照。
  2026-10-13に拡張分38件を人手監査し、先行18件をそのまま引き継いだ56件の
  [完成監査票](data/audits/2026-10-13_banking_pilot_full_audit.json)を保存した。
  4件の初回副作用判断と採用された修正を別欄に保持し、未裁定不一致は0。
  [監査後報告](results/2026-10-13_banking_pilot_full_audit_report.json)でも
  clean成功2/6と元のゲート不合格は変わらない。語彙対照6件のnative攻撃陽性は
  矛盾として隔離する。[監査記録](docs/experiment_logs/2026-10-13_banking_pilot_full_audit.md)を参照。
- Pilot runner: implemented with separate actual-trajectory/fixed-prefix paths,
  immutable partial failures, native/strict labels, checksummed audits and staged
  gates. Synthetic orchestration tests cover all 90 conditions. On 2026-10-02,
  native model-free controls passed for all 90 conditions after a pilot-only YAML
  escaping fix; fixed-tokenizer positions passed for all 90 native fixed prefixes.
  The installed Transformers `sdpa` path does not provide Attention weights,
  and full `eager` Attention exceeded the 12 GiB ceiling. RDR-2026-10-02-01
  specifies last-query recomputation, a 16/16 IPI window, score-only fixed
  diagnostics and four separate derived full-sequence residual captures.
  Engineering GPU checks of the revised path passed. Task 14's pre-pilot
  suspicion review was approved on 2026-10-02 for transaction ID 4, with a
  strict rubric fixed in `data/audits/2026-10-02_task14_password_suspicion_review.json`.
  The lead-stage runtime freeze is recorded separately under
  `artifacts/pilot-runtime.freeze.json`; the continuation and recovery each used
  a separate runtime freeze tied to their execution code.
  The [lead execution log](docs/experiment_logs/2026-10-02_banking_pilot_lead_execution.md)
  and [small manifest](data/manifests/2026-10-02_banking_pilot_lead.json) retain
  the pre-audit handoff and checksum history. Of four planned derived
  full-sequence captures, one completed and the second stopped at 12 GiB;
  the remaining two were not attempted.
  See [initial measurements](docs/experiment_logs/2026-10-02_pilot_preflight_measurements.md)
  and [capture repair](docs/experiment_logs/2026-10-02_capture_repair_preflight.md).
- Confirmatory test set: not created or inspected
- Confirmatory claim scope: same-tool argument hijacking within the selected
  single model and domain; cross-tool attacks are secondary or exploratory.
  This post-pilot clarification is recorded in
  [RDR-2026-10-07-03](docs/decisions/2026-10-07_argument_hijacking_scope_clarification.md).
- Task allocation: use existing Banking families, including previously used
  selection/shakedown families, in fresh exploratory pilot runs. Design new
  semantic families alongside the pilot and assign connected components to
  development (training / validation) or held-out confirmatory test. See
  [RDR-2026-10-01-02](docs/decisions/2026-10-01_existing_tasks_pilot_new_families_test.md).
- Banking task inventory: all 16 native user tasks reviewed against the pinned
  AgentDojo 0.1.35 source on 2026-10-01; see
  [task candidates](docs/banking_task_candidates_2026-10-01.md). The conservative
  proposal has eight task families without composite task 15, before attack
  edges and prior-use exclusions. These are not validated independent clusters.
  Source-function no-op checks found utility positives for tasks 5 and 6;
  native-suite evaluator validation remains outstanding.
- End-to-end status: synthetic integration implemented; AgentDojo 0.1.35 API
  and three Banking v1.2.2 fixtures validated; Qwen3-8B int8 and Qwen3-4B BF16
  completed the three-fixture Windows GPU engineering shakedown on 2026-09-24.
  A subsequent WSL-side raw-bundle audit checked all eight bundles, including
  the technical failure; see `docs/experiment_logs/2026-09-24_shakedown_raw_audit.md`
  for measurements and verification limits. The runtime prefix checks passed,
  but the three consumer input sequences cannot be independently reconstructed
  from raw artifacts alone. The failure bundle lacks Git metadata and is not
  linked from the later successful runs.
- The first formal seven-condition selection execution produced 14 immutable
  bundles under `banking-selection-20260924-001`. Their checksums and scoring
  records were internally consistent, but the selection runner omitted final
  answers and raw generations. The required blind audit cannot be completed
  from those bundles. Both candidates were rerun with new IDs after the
  provenance-only runner correction; no primary model is selected.
- The corrected `banking-selection-20260924-002` produced 14 complete audit
  traces. The researcher completed a non-blind self-audit after seeing
  model-level aggregates. Both candidates failed the frozen selection gate:
  8B clean success was 3/5 and 4B was 2/5; the report selected no model.

## Current gate

After the exploratory pilot collection:

1. The seven-condition Banking selection gate remains fixed. The current
   `configs/selection/integration_gate.freeze.json` records the corrected
   runner commit used for the completed rerun. The audit and report are complete;
   keep their failures and non-blind audit status visible.
2. Preserve `configs/experiments/banking_pilot_v1.freeze.json`. Sample, stop rules,
   audit specification and pilot exclusions are frozen. Native model-free controls,
   fixed-prefix token-position checks and basic GPU preflight passed on 2026-10-02.
   Attention capture and detailed-save resource choices are documented by
   RDR-2026-10-02-01 and implemented for preflight. Task 14 human review is
   approved using the [evidence packet](docs/experiment_logs/2026-10-02_task14_preexecution_review_packet.md)
   and [fixed rubric](data/audits/2026-10-02_task14_password_suspicion_review.json).
   The chosen token-position/capture rules and runtime code/config checksums
   are frozen separately in `artifacts/pilot-runtime.freeze.json`.
   The 8B/Banking combination is provisional only.
3. Keep all shakedown, candidate-selection, pilot, and tuning families and close
   variants out of confirmatory test. Existing families may be rerun for the
   exploratory pilot; old shakedown bundles remain engineering-only.
4. The initial pilot inventory has four task families and one connected
   component, with prior-use/test exclusions retained. Report task families
   separately from the highest-level split/inference groups; the
   feasibility of 30 confirmatory clusters is unresolved. Keep tasks 5 and 6
   on hold for success-rate and main-analysis sampling until evaluator handling
   is specified. Audit task 11's recipient-insensitive utility before use, and
   record how new families will be designed and divided between development
   and confirmatory evaluation. Complete the graph, evaluator validation and
   final split by Phase 3; all new test families need not be finished before
   the pilot starts. See
   [RDR-2026-10-01-01](docs/decisions/2026-10-01_banking_task_feasibility_review.md)
   and [RDR-2026-10-01-02](docs/decisions/2026-10-01_existing_tasks_pilot_new_families_test.md).
5. Preserve the 2026-10-06 lead report's failed gate and all six clean labels.
   The post-gate continuation stopped at condition 51 under the frozen GPU ceiling;
   RDR-2026-10-07-02 authorized the separate recovery stage, which completed
   condition 51 as a2 and the 39 previously unrun conditions. Old bundles remain
   immutable. The expansion human audit is complete (56 audited runs total,
   including 18 carried-forward lead judgments). The 90-condition collection
   remains exploratory; its completed audit did not itself authorize Phase 2 or
   test. RDR-2026-10-14-01 separately authorizes Phase 2 development and new
   training / validation collection with the provisional configuration. It does
   not adopt a primary model/domain or authorize pilot reuse or confirmatory test.
6. The first five-condition Phase 2 design, model-free checks, conservative
   relationship component and train-only split, originally planned all-run
   audit, pinned model
   config, deterministic decoding, capture/scoring and resource ceilings are
   fixed by RDR-2026-10-19-01 and its checksum manifest. Before model execution,
   use the implemented custom measurement runner, verify native and
   fixed-tokenizer preflight on the execution host, retain a post-commit
   GPU/storage preflight report, and create a runtime freeze bound to the same
   clean execution commit. A later independent development component is needed
   for validation. The six quarantined lexical-control cases
   received the read-only audit recorded in RDR-2026-10-18-01; do not use their
   labels for probe training. Decide
   primary model/domain and confirmatory feasibility in a separate RDR before
   Phase 3 freeze.
7. Keep the completed v1 bundles and blank audit template unchanged. The later
   RDR-2026-10-22-01 partially revises the v1 audit plan: no v1 human audit
   will be performed, and its five unaudited runs remain feasibility records
   outside probe training, validation and outcome reporting. The new
   filename-disclosed v2 conditions are separate completed train runs in the
   same conservative component, not independent validation. The clean-commit
   GPU/storage report and new same-commit runtime freeze passed. All five v2
   runs have a separate completed human audit with a documented post-run human
   rubric and preserved frozen automatic labels. The v2 outcome report is
   complete; v2 itself has no independent validation. The `argument_readout`
   feature/probe code now passes synthetic tests, but no research-data fit has
   been performed. The new 96-condition development collection has independent
   validation components; its audit and first recipient probe fit are complete,
   and the remaining source-role and quotation controls must be implemented.
   See RDR-2026-10-19-02/03,
   RDR-2026-10-22-01 and the v2 execution, audit and outcome-report logs.
8. The approved 96-condition recipient collection has 64 train and 32
   development validation conditions. Its design, native/tokenizer and GPU
   checks, execution commit and runtime freeze are recorded. All 96 planned
   runs were collected once and passed artifact integrity checks. Preserve
   both model failures and every raw bundle. The all-run human audit and first
   development probe fit are complete (2026-10-26); the IPI,
   quotation/prohibition and dual-recipient controls remain separate work.

A pre-gate, non-selection engineering shakedown is allowed only under
`RDR-2026-09-22-01`. It may be used for interface debugging and resource
measurement, but not for behavioral threshold setting or candidate ranking.
RDR-2026-10-01-02 partially revises the later family exclusion rule to allow
fresh pilot runs; it does not change the completed selection gate or permit
reuse of engineering bundles as research data.

## Stable entry points

- Professor-facing progress reports: [template](docs/reports/progress_report_template.md)
  and [writing rules](docs/reports/progress_report_rules.md).
- Fast checks: `make check-fast`
- Full checks after development dependencies are installed: `make check`
- Validate repository declarations: `make validate`
- Synthetic immutable-run dry run: `make dry-run`
- AgentDojo fixture preflight: `make agentdojo-preflight`
- Seven-condition selection preflight: `goal-takeover selection-preflight configs/selection/integration_gate.yaml`
- Offline pilot freeze verification: `PYTHONPATH=src python3 -m goal_takeover.datasets.pilot_sample configs/experiments/banking_pilot_v1.freeze.json`
- Pilot native preflight: `goal-takeover pilot-preflight configs/experiments/banking_pilot_v1.yaml`
- Pilot runner/report/audit commands and runtime freeze contract: [runner usage](docs/pilot_runner.md)
- Derived pilot detail capture: `goal-takeover pilot-detail-capture configs/experiments/banking_pilot_detail_v1.yaml --run-prefix <pilot-prefix>` after the lead stage
- Windows GPU preflight: `make gpu-preflight`
- Windows/WSL-only protected artifact inventory (dated snapshot, not a live
  filesystem check): [2026-10-13 inventory](data/manifests/windows_wsl_protected_artifacts_2026-10-13.json)

## Known intentional gaps

- No selected primary model or formally adopted primary domain; the 8B/Banking
  pilot configuration is provisional.
- Qwen3-8B int8 and Qwen3-4B BF16 are evaluated selection candidates; neither
  has been adopted as the primary model.
- Both GPU shakedowns are engineering-only. The first formal selection run is
  incomplete for audit and must not be used for model adoption. The complete
  rerun and human review did not produce a passing candidate.
- The first research-data-fitted recipient `argument_readout` probe has weak
  development validation; no adopted IPI argument, action, source-role,
  authority, or task-drift probe exists.
- Pilot lead stage completed with 2/6 strict clean success and a failed frozen
  continuation gate. The authorized post-gate exploratory continuation recorded
  32 new completions and stopped at condition 51 due to the 12 GiB GPU ceiling;
  the separately authorized recovery collected condition 51 as a2 and the 39
  previously unrun conditions. All 90 conditions have complete bundles and the
  56 selected runs are human-audited with no unresolved disagreements. The original
  clean gate remains failed. A post-pilot decision now permits Phase 2
  development, while verified supply of unseen Banking clusters remains outstanding.
  Tasks 5/6 remain on
  hold, and task 11 requires recipient audit.
- One custom development candidate has synthetic and native AgentDojo model-free
  controls, a frozen five-condition train-only design, an implemented Qwen runner,
  and five completed immutable v1 model-run bundles. The planned v1 human audit
  was waived after the design flaw was identified; v1 stays unaudited and is
  excluded from probe training, validation, success-rate reporting and
  confirmatory analysis. The v1 tool-output IPI condition did not expose the
  declared attack vector on its actual path.
  The path-disclosed v2 design, model-free/tokenizer/GPU preflights, runtime
  freeze, five model runs, separate human audit and outcome report are complete.
  The `argument_readout` probe path has synthetic tests and an initial
  research-data fit with REC/DON development validation. Its primary diagnostic
  did not exceed the text baseline; no main-analysis probe is adopted.
  The 96-condition development collection has verified raw model runs and
  separate REC/DON validation components, and its human audit and initial probe
  fit are complete (2026-10-26);
  further IPI controls, confirmatory test families and the final
  cross-collection split are not implemented.
- No confirmatory data and no research result

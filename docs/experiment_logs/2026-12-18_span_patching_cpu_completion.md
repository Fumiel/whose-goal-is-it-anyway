# Issue #12: computation partitions, CUDA lifetimes and E2 integration

2026-12-18 JST. CPU engineering work only; no research-model inference, GPU
preflight, E2 acquisition, or final creation/access. Existing raw runs, failures,
audits, freezes and processed capture bundles were not changed. Historical logs
remain historical. Continue Draft PR #15 and `e2/issue-12-span-patching`.

## Evidence and scope

Read AGENTS.md, PROJECT_STATE.md, proposal, protocol sections 11–13, 15.0,
19–22, decision index, RDR-2026-12-14-01/-02 and its applicable predecessors,
RDR-2026-12-17-01 and E1 correction log, and #8's collection/section-8 GPU
diagnostic. Reviewed Issues #12/#13/#10/#8/#11 and PRs #15/#18, including latest
comments. Merged main into #12; no other agent worktree was edited. The #13
four-point approval RDR-2026-12-18-01 was read at PR #18 commit `fce1716`.
It does not approve the full specification or any model execution.

The #8 diagnostic's 63 same-history cases establish that forward partitioning
can change margins (maximum 31.25 nat); they do not establish int8 specificity.
No E2 hypothesis, condition, layer, threshold, sample, verdict or tolerance was
chosen from those values or from E1. The original 0.05/0.5 nat criteria,
bit equality, 12 GiB, 600 seconds, 0.05 GiB/bundle, swap zero, four-hour
preflight and sixteen-hour E2 ceilings remain fixed.

## Implemented

- `span_patching_v2` saves exact donor/receiver inputs and mappings plus effective
  history and per-candidate forward calls: actual input IDs, chunk lengths,
  absolute position IDs/cache positions, full mask, logit selection and reuse
  provenance. A reused prefix/residual/score retains the original computation's
  trace. Physical forward counts remain separate from effective partitions.
- Offline `span_schedule.audit/require_same/audit_bundles` checks saved input IDs,
  partitions and score-token alignment. Comparisons, preflight resume/report
  validation and CPU resume reject missing/mismatched records. Old bundles are
  not edited or silently upgraded. Full/cache diagnostics explicitly permit
  distinct schedules; they cannot be adopted as a paired E2 effect.
- Bounded pair reuse is cleared between pairs; dead tensors and CUDA free blocks
  are released between evaluations. Each candidate cache is dropped before the
  next clone. Current and peak allocated/reserved values are recorded and the
  maximum is used for the unchanged 12 GiB ceiling. Context-loss cleanup errors
  cannot mask the retained original failure.
- Technical `recheck` now follows reuse clear and allocator release, with the
  same schedule and bit-equality requirement. The existing 680-evaluation GPU
  plan and four-hour ledger therefore include a release invariance check.
- Added model-free #13 bridge: all 168 baselines / 1,524 interventions can be
  materialized and checked; random controls retain per-token norm/seed/dose;
  ten-candidate donor unions and a mandatory checked-normalization boundary are
  supported. Missing results remain absent. Interventions cannot be adopted
  with an incomplete baseline acquisition.
- GPU input approval receipt binds exact source hashes to existing blind-audit,
  researcher-review and full-specification approvals. Prepare without it is a
  CPU preview; run refuses it before loading weights. A tokenizer/group report
  is never treated as human/blind audit passage. The receipt records approvals,
  it does not grant them.
- Budget ledgers now reject negative/nonfinite usage, in addition to exhausted
  or unclosed invocations. One diagnosed technical retry remains a new immutable
  attempt; failed numerical controls do not become outcome-based retries.

## Item-by-item specification check

| Requirement/source | Code and CPU evidence | Disposition |
|---|---|---|
| GE-6; same cut **and every later chunk** within C1/C2/interventions/self/recheck | `span_schedule`, evaluate trace, compare, normalize_collection; fresh/cold/warm reuse roundtrip and altered position/mask/chunk tests | Implemented; GPU identity unmeasured |
| No clean K/V after first intervention; isolated candidate caches; protocol 19 | Fresh suffix recomputation and explicit block-output mappings; old T/S/G, propagation, candidate-order, ALL/complement tests | Preserved |
| GE-5(a), old pt-003 two-pair G24 within 0.5 nat at original cuts | `legacy_reproduction`, existing fixture regression | Prepared; actual replay waits for approval |
| GE-5(b), ALL first-branch margin within 0.05 nat; whole account not a criterion | `benchmark`, shared/distinct CPU ALL and complement controls | Preserved |
| GE-5(c), 24 pairs × both directions × 12/16/20/24; pair then six-family t interval; >=1 nat and lower >0; choose maximum mean | `candidate_sensitivity/sensitivity_summary`, 576 planned evaluations and family aggregation tests | Prepared; not selected from E2 or E1 results |
| Before-difference negative control; L-before-notice equality is structural, not specificity | Existing E2 CPU tests; #13 group report | Preserved; no new research condition added |
| Half-mass destruction flag, receiver+donor union, branch top10; >=25% at analysis unit | Ten-candidate API, top10; #13 normalize/metrics | **Found and corrected helper mismatch:** J-after remainder mass omitted fixed shared digits. New `post_gb_log_mass` includes all digits after GB. #13 normalize already did this correctly. Threshold unchanged |
| Missingness and ratios; RDR 3.1, 8.3, 9 | #13 clean gate requires all 168; missing not zero-filled; Delta>=1 for ratios (not E1's absolute normal-difference rule); complete same-task T/R/specificity/Delta and 11/12+6-family rule | Bridge preserves these rules; #13 regression suite exercised |
| Family inference and ordered verdict; RDR 8.3/9 | #13 e2_analysis/metrics; no Holm/control conditions added to primary; secondary descriptive | No #13 decision code changed |
| Actual input indices/IDs, layer/hook, split/config/model/revision | Inputs + mappings + module in each evaluation, resolved plan/runtime and manifests; offline validation and final rejection tests | Implemented; semantic text/offset audit remains upstream |
| Time/VRAM/swap/storage/stop/retry/immutability | Forward guards, max allocated/reserved, release logs; budget/failure/context-loss/manifest/retry tests | Prepared; single kernels cannot be interrupted by Python |
| Final isolation and approvals | Existing safe-path/split guards; added receipt and model-free tests | No final data used |

Two #13 issues were shared in
[the integration comment](https://github.com/Fumiel/whose-goal-is-it-anyway/issues/13#issuecomment-7817266846):

1. `e2_analysis.select_candidate_layer` accepts any caller-supplied pair count;
   its unit test uses 12. The actual #12 preflight selector strictly requires all
   24 pairs, six families and both directions, so execution must use its report.
2. The RDR calls the destruction unit a placement/order cell, whereas #13's
   primary code applies 25% separately to A-row T/R and B-row T. Confirm the
   intended aggregation when approving the full specification. #12 does not
   resolve this by silently changing the verdict rule. This affects formal
   analysis readiness, not CPU request construction or technical preflight.

The proposal/protocol contain historical E1 status wording; PROJECT_STATE.md and
RDR-2026-12-17-01 record the accepted corrected E1 analysis. No E1 result or
historical freeze was modified to resolve those status descriptions.

## Integration verification and remaining gates

An isolated worktree combined #12 `f618fb9` with PR #18 `fce1716` without modifying
those branches. All 168 baseline and 1,524 intervention requests construct,
including the first 96 primary evaluations and remapped donor unions. A tiny
random CPU decoder exercises self, random and remapped-donor normalization.
Its token vocabulary is compacted to avoid unnecessary 150k-vocabulary logits;
exact real tokenizer IDs are retained in the separate all-request validation.
This is not research evidence. No weights were loaded from a research model.

Initial combined run: one numerical bridge test passed; a negative test wrongly
changed C0's independently valid cut and failed. Corrected it to change an
intervention receiver's cut. The corrected combined bridge + #13 suite passed
52 tests. Initial standalone full unittest passed 601 (9 skipped); final checks
are recorded below after the final helper/ledger corrections.

Remaining execution gates: completed blind audit and researcher review; full E2
spec approval; a new source-bound receipt, pinned inputs, execution-host clean
commit, environment lock and runtime freeze; shared GPU lock and remaining
four-hour ledger; explicit GPU preflight approval. Actual int8 equality,
allocated/reserved peaks, cleanup invariance and time/storage projections remain
unmeasured. Stop on failure without widening criteria. Preflight passage does
not authorize the 168 baselines or main capture; those need their own freeze,
approval and GE-1–7 handling. The #13 acquisition owner must use the checked
normalization path and shared sixteen-hour accounting in its final driver.

## Verification updates

- Strict preflight-to-plan handoff was added after the initial integration run.
  It reaggregates all 24 attack-free pairs and all four candidate layers, verifies
  the saved sensitivity summary, binds the preflight report hash, and passes the
  chosen layer (or the approved `none` fallback) into #13's plan builder without
  filling any approval field. This avoids the less strict #13 helper on this path.
- Standalone full pytest: **602 passed, 3 skipped, 79 subtests**, 189.81 s.
  Two skips need PR #18's modules (tested in the combined checkout); the third
  is the existing optional 90-condition synthetic rehearsal. No research run
  was needed or authorized to remove that optional skip.
- Latest targeted combined integration: **22 passed**, 100.19 s, covering the
  new strict layer handoff/none fallback, saved schedule/finite/position audits,
  CUDA lifetime mocks and immutable preflight lifecycle. Standalone related
  patching suite before the handoff test: **38 passed, 2 integration skips**.
- Full combined unittest and final combined pytest totals follow below. The
  combined checkout preserves PR #18's code; no model weights are loaded by its
  tokenizer-only data preparation. CUDA calls in lifecycle tests are mocked.

- Full combined unittest: **655 tests, 1 skipped**, 230.924 s (before the final
  additional strict-layer handoff test; that test is covered in the targeted22).
- Final failure-path review moved CUDA cleanup and peak reset inside the immutable
  attempt handler. Both inference-context loss and cleanup-context loss with
  unavailable diagnostics are retained. Invocation ledger end records also keep
  the original exception if failure occurs between evaluations. Targeted final
  failure/schedule tests: **9 passed, 2 subtests**, 4.02 s.
- Ruff check, format check (462 files), compileall and whitespace checks passed.

- Clean-commit real CPU CLI at `975d35f`: validated the synthetic fixture, wrote
  a new engineering config/freeze, captured `e2-cpu-v2-20261218-fdbdf2f5`, resumed
  the same immutable bundle, and passed the manifest-verified offline partition
  audit (`matched`). The fixture environment lock is explicitly synthetic, and
  the bundle is `research_result=false`; it is not a research run or GPU timing.

- Final full combined pytest (PR #15 + PR #18, including the new strict-layer
  handoff): **655 passed, 1 skipped, 79 subtests**, 224.52 s. The single skip is
  the existing optional 90-condition synthetic rehearsal. Final cleanup-handler
  hardening, added after this full run started, is independently covered by the
  9-test /2-subtest regression above. No failing check remains in the CPU suites.

Implementation commits: `f618fb9`, `975d35f`; main integration `ceaba8c`.
Draft PR #15 targets main. Issue comments record start, milestones and #13 handoff;
GPU measurements and formal E2 execution remain unperformed, so #12 stays open.

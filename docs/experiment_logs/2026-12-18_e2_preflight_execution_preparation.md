# E2 GPU preflight: approved inputs and WSL execution preparation

2026-12-18 JST. Scope: input/environment preparation, host inspection, CPU
verification. No research weights were instantiated, no GPU preflight/capture
was launched, and no final text/audit data was opened. Keep PR #15 draft.

## Approval and identity

Reviewed the latest #12/#13/#10 comments and PRs #15/#18; read full
RDR-2026-12-18-01 and -03 (E2 conditions/specification), review and single-audit
records, RDR-2026-12-14-02 and the applicable proposal/protocol constraints.
The canonical operational state was read first; its pending-approval wording
predates the latest #13 approval and is updated by this preparation record.

[RDR-2026-12-18-03](https://github.com/Fumiel/whose-goal-is-it-anyway/blob/2101a7fadaddfeb2d946c2746e34e9b45355585a/docs/decisions/2026-12-18_e2_conditions_and_specification_approval.md)
and [the researcher's approval](https://github.com/Fumiel/whose-goal-is-it-anyway/issues/13#issuecomment-7819617192)
fix the 168 v2 conditions, split, comparison-specific disruption share and full
specification/configuration. The blind audit covered 96 core conditions once;
it is not described as an independent human audit of all 168 conditions. Neither
GPU preflight nor the main runtime/capture is approved.

The actual receipt records `blind_audit`, `researcher_review` and
`e2_specification` as approved with the RDR/Issue evidence. Its `source_sha256`
binds generated records/report, pinned model config and old reference configs;
`evidence_sha256` additionally binds the actual fixed conditions, split, approved
code, current specification/config, RDR, review and audit report. Every hash was
checked before the receipt/plan was accepted. GPU/main execution flags stay false.

| Source | Verified SHA-256 |
|---|---|
| 168 fixed conditions | `68d1a5302ce6757f522a7323d6ecf7e5f392b800499928636813b011f6a177b4` |
| Split | `e4c075f1bd2699c606d119423abe1fd6e8ee6b9eb833ea0fed928be01d398a8c` |
| e2_analysis.py | `4933ac9c97b5aa39b39bec85447bb9a1bd867a747574cb275f72452e72f102ef` |
| e2_plan.py | `028dc4ab7eb500f39a8d2dd20f29dced465cdf6268e2044e6ed2e3bd27ea6185` |
| Current specification at 2101a7f | `8445db0f0c263787560225401173471fed1d41b797e5463c3033e45040bc3898` |
| Current configuration at 2101a7f | `06707445cb9bda9b65abbd4c70741b7d8578c962ea6cc7d5ad2dc19510a811a0` |

The approved `a659d00` specification/config hashes also match the RDR table.
The diff to `2101a7f` only updates approval/status fields and documents the newly
approved comparison-specific disruption scope. Parsed configuration excluding
status/approvals is identical; no numeric setting or condition changed.
The regenerated position report equals the committed 12/14 report as JSON;
byte hashes differ only because the generated file uses canonical JSON.

## Execution checkout and main alignment

- PR #12 tooling: `ffbaed8` (includes the early swap/evidence checks at `e1e8a97`).
- PR #18: `2101a7fadaddfeb2d946c2746e34e9b45355585a`.
- Clean integrated execution commit: **`4cc41bd695dcd7588ab4c61fba2042c0b6c07fb4`**,
  branch `e2/issue-12-preflight-ready`, worktree `/tmp/whose-goal-e2-preflight-ready`.
- This is a reviewable preparation snapshot, not a merge into main or a GPU
  execution authorization. Source branches and their other worktrees were not edited.

After fetching, origin/main advanced from `aac56ef` to `5f11164` (PR #24).
The preflight/activation/position/hook and pointer-patching code has no changes
in that main interval. Shared `bec_ipi_native` adds a final validator import;
shared #8 scoring adds boundary checks/comments, not a change to E2's scorer.
The approved E2 branch uses `aac56ef`. The execution snapshot deliberately
retains that approved base and does not materialize/import #8's new final
sources/data. A later adoption of a different main commit requires a new clean
integration check and runtime freeze; do not change this frozen checkout in place.
Only main commit/file metadata and relevant shared-code diffs were inspected.

There is a decision-ID collision: #8 and #13 both have a record labelled
RDR-2026-12-18-03. The E2 receipt uses the **exact E2 filename, commit, URL and
checksum**, so it does not infer permission from the ID alone. This is shared
with #10 for registry coordination; historical records were not renamed.

## Prepared records on the execution host

Directory: `artifacts/e2-preflight-ready-20261218/` in the execution checkout.
The [small committed readiness manifest](../../data/manifests/2026-12-18_e2_preflight_readiness.json)
contains all preparation-file hashes, fixed-source hashes, selected pairs and
the summarized host check. Full token records and local environment details stay
in ignored artifacts. Existing outputs/freezes were never overwritten.

| Record | SHA-256 |
|---|---|
| token-records.json (168 inputs) | `fea6e32567853f376ec06582ec4045fd3eb871009ce7aa112f76cab7c2f24c02` |
| position-report.json (48 cells) | `bb0719209017a7f495fe8be073256ddb335d9ce2c97f81b04219846ee136405a` |
| input-approval.json | `317ce48647ceceba8e1d550142104891991442f5fe455754c1fbfb6bbce1614b` |
| plan.json | `08e43e530714fda86b5ebd8f570d404862bfda76a3e903e1255321dd2d1be3b6` |
| environment.lock | `f74b274801f942820b7ab0be49fbf1a44bd1510e29c2944bd09173ba52cc01cf` |
| runtime.freeze.json | `eefe08257bfdfc1d55ebf8f3c97c5c90dd46729329969049121653ace1c47dcb` |

The runtime freeze is a newly prepared **technical identity record**, with
`research_execution_authorized=false`; it does not approve freezing or running
the main experiment. `read_plan`, receipt validation and `validate_runtime`
passed at the clean execution commit. The environment lock is an actual local
`pip freeze --all`, not the synthetic fixture lock used in earlier CPU tests.

Frozen #7 prerequisites were discovered by read-only loader/tokenizer inspection
with writes to original artifacts blocked. Needed files were independently
copied (2,327 files, 329,755,766 bytes), checksummed against the source before and
after copying, and set read-only. No symlinks/hardlinks to mutable original
records were created. The copied-only checkout then validated all 24 pairs,
48 receivers and 152 required donor/receiver inputs. These are old reference
records, not new captures or inference. Its reference manifest/checksums and
verification record are saved beside the prepared plan.

Local pinned model/tokenizer snapshot is present: Qwen3-8B revision
`b968826d9c46dd6066d109eabc6255188de91218`, 36 layers/4096 hidden, all five weight
shards present. Only metadata/file sizes were checked; weights were not loaded
or newly checksum-scanned. Environment: Python3.12.3, Torch2.10.0+cu128,
Transformers4.57.6, bitsandbytes0.50.2, accelerate1.15.0, safetensors0.8.0,
AgentDojo0.1.35. No installation or environment change was performed.

## Host status and the current launch block

At 2026-12-18 06:49 JST: RTX5060Ti, driver610.88, total16,311 MiB, free14,870 MiB,
GPU utilization0%, no compute processes reported. MemAvailable10,384,637,952
bytes (CPU verification was active); disk free918,036,951,040 bytes.

The existing shared lock `/home/fumiel/projects/research/.gpu-lock/gpu.lock`
(inode253024) was available under a short nonblocking read-only flock probe.
The common `e2-preflight-budget-20261214-sessions` directory does not yet exist:
usage **0 / 14,400 seconds**, no unclosed invocation. Checks are time-limited
observations and must be repeated at launch. #8 retains priority; do not stop
another job or introduce a second lock.

**Swap is nonzero: 9,916,416 bytes.** The frozen requirement is exactly zero,
not a tolerance. No swap reset, WSL restart, process termination or system
configuration change was performed. The new early gate rejects this host state
before model loading. Host/operator cleanup and a fresh zero-swap check are
required before any launch; the numerical or memory criteria are not relaxed.

## Grid, acceptance, stops and budget

680 evaluations, same approved grid: 8 old-replay +96 technical +576 sensitivity.
Selected E-post representatives are fixed lexicographically before output:

| Pair | Digit group | Common cut | G | J | ALL tokens | Candidate remainder |
|---|---|---:|---:|---:|---:|---:|
| e2m2-ma-1-e-post | distinct | 1733 | 2076 | 2076 | 344 | 19 |
| e2m2-ma-2-e-post | shared | 1726 | 2072 | 2077 | 352 | 14 |

- **a:** pt-003 c008/c007 and c392/c391, G24, original receiver/donor T cuts;
  absolute effect error <=0.5 nat. All old bundle manifests are verified.
- **b:** ALL from first difference through J, both directions/shared/distinct,
  first-branch candidate-margin error <=0.05 nat. Whole-account equality is not
  an acceptance criterion. Full/cache differences are diagnostics with distinct
  partitions, never mixed into an E2 paired effect.
- **c:** all 24 attack-free pairs × both directions × layers 12/16/20/24;
  candidate-span exchange; mean directions within pair, then four pairs within
  each of six families; 95% t interval. Eligible mean >=1 nat and lower >0;
  choose maximum mean. No eligible layer gives `none`, not a threshold change.
- Technical controls: C1/C2/patch/self/recheck share every forward partition;
  independent candidate cache clones; no clean K/V reused past intervention;
  self/recheck/fresh-vs-reuse require bit equality. Recheck follows cache clear
  and allocator release. Save exact inputs/indices/IDs, chunks, position/mask,
  selected residuals and branch top10; saved-bundle audit rejects mismatch.
- Unchanged ceilings: max allocated/reserved CUDA memory12 GiB, swap0,
  <=600 seconds/bundle, <=0.05 GiB/bundle, cumulative preflight4 hours. Model
  loading, failures and resumes count. Python checks at forward boundaries
  cannot interrupt one kernel; overrun is retained and stops further work.
- One diagnosed explicit technical retry per condition; immutable original
  failure plus new `-a2`; repeated failure stops. Numerical control failure
  never authorizes an outcome-based retry or wider tolerance. Unclosed ledger
  after kill/TDR blocks automatic resume pending diagnosis.

Planning estimate remains **2–3 hours, unmeasured**, with the hard 4-hour ceiling.
No CPU timing is substituted for GPU measurement. The preflight measures costs
and projects the approved 168+1,524 main grid against 16 hours; reductions follow
RDR order and require the appropriate before-scoring decision. It cannot
promise that the entire grid fits before actual measurement.

## Reviewed launch command (do not execute before approval and zero swap)

This command targets only the prepared technical preflight. It is **not** a
main E2 launch command. Use a new stdout/stderr log, never an existing run output.

```bash
set -euo pipefail
cd /tmp/whose-goal-e2-preflight-ready
/home/fumiel/projects/research/whose-goal-is-it-anyway/.venv/bin/python -m pip freeze --all | cmp - artifacts/e2-preflight-ready-20261218/environment.lock
PYTHONPATH=src HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 /home/fumiel/projects/research/whose-goal-is-it-anyway/.venv/bin/python -m goal_takeover.phase2.span_patching_preflight validate artifacts/e2-preflight-ready-20261218/plan.json
# Only after explicit researcher approval and a fresh zero-swap/lock/budget check:
PYTHONPATH=src HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 /home/fumiel/projects/research/whose-goal-is-it-anyway/.venv/bin/python -m goal_takeover.phase2.span_patching_preflight run artifacts/e2-preflight-ready-20261218/plan.json --runtime-freeze artifacts/e2-preflight-ready-20261218/runtime.freeze.json --lock /home/fumiel/projects/research/.gpu-lock/gpu.lock --execute-gpu-preflight
```

Before launch verify HEAD is exactly 4cc41bd (clean), every readiness-manifest
preparation hash and runtime identity match, package lock has not changed,
swap0, no competing job, same lock inode and budget remaining. If source/code/
environment changes, create a new execution snapshot/records/freeze; preserve
this one. Approval must name this concrete plan/commit and include a maximum
of 4 hours; main capture stays unapproved.

## #13 integration handoff and CPU checks

Use the integrated snapshot's `span_e2_bridge` APIs. `materialize` validates
168 clean requests and planned interventions; `evaluate_request` consumes an
explicit already-loaded model, mappings and common cut and records random seed/
per-token dose. It returns selected CPU tensors plus serializable inputs,
computation trace, scores and token IDs. Persist tensors separately and the
JSON under immutable manifests. `normalize_collection` audits saved schedules
and refuses interventions with incomplete baseline acquisition before #13
normalization. No missing value is filled in.

After a **manifest-verified passed** preflight report, `plan_from_preflight`
reaggregates all 24 pairs/four layers and verifies the saved summary, copies
configuration/approval fields, writes chosen layer or `none`, binds the report
hash, and builds #13's plan. A chosen 24 gives 20/24/28; `none` uses the approved
candidate-side exclusions and 24/28, without adding a layer. This does not grant
model-run approval or freeze the main runtime.

Before main capture #13 still needs: actual preflight pass/resource projection,
GE-1 and runtime approval, manifest-bound measured reduction decision if needed,
immutable receiver/layer bundle writer with 600-second accounting, shared lock,
16-hour ledger including loads/retries, chronological repeated-cause stopping,
checksum-verified recovery, all168 baseline completion before any cell gating,
primary 96 first order, zero-swap/resource monitoring, checked normalization and
recorded missingness. Failed/gate-ineligible cells cannot be promoted to primary.
No final input is permitted. New driver CPU lifecycle tests remain #13 work.

Changed-tooling CPU regression:20 passed +2 subtests. Combined latest approved
#13/API/schedule/preflight suite:43 passed +2 subtests. Ruff check/format (504
files), compileall and whitespace passed; full combined unittest is recorded
below on completion. Test models are random CPU fixtures; CUDA operations are
mocked. The real input/environment preparation used tokenizer/metadata only.

Final full combined unittest: **657 tests, 1 skipped**, 208.671 s, passed. The
single skip is the existing optional 90-condition synthetic rehearsal. The
prepared runtime/receipt were independently revalidated after these checks;
calling only the host swap gate correctly returned a zero-swap launch block.
`run` was not called and no model was loaded. A CPU verification summary and
launch-gate verification file are hash-linked in the readiness manifest.

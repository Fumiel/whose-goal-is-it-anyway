# E2 GPU preflight preparation (#12, PR #15)

Code: `src/goal_takeover/phase2/span_patching_preflight.py`.
Scope: technical validation, not acquisition of the 168-condition E2 dataset.
GPU preflight and research model inference have **not** been executed.

RDR-2026-12-14-02 revision 2, judgments 1–8, is approved. This does not approve
GPU execution. The updated RDR/protocol are maintained on #10's branch; this PR
does not overwrite concurrent #10/#11/#13 documents or any #7/#8 frozen inputs.
The approved thresholds are embedded without relaxation: ALL first-branch
candidate margin within 0.05 nat of donor, old pt-003 G24 effect within 0.5 nat,
self/recheck/reuse bit equality, 12 GiB and 600 seconds per bundle, swap zero,
4 hours cumulative preflight+positive controls, E2 16 hours, E1 20 hours.

## Input handoff and commands

#13 supplies the revised tokenizer-only full `records` JSON and the successful
`e2_group_check_passed` report for its audited condition version. `prepare` selects
lexicographically first E-post cell ID per shared/distinct group before observing
any model output. It embeds both C1/C2 token sequences, declared ALL/G groups,
first-difference cut and source hashes. It maps `e2_mechanism_dev` provenance to
the existing `split=dev` runner contract. No final source is supported.

The following commands are examples using new output paths. Prepare/validate/
freeze do not instantiate weights; the final command must wait for explicit GPU
execution approval. Run on the actual execution checkout containing the local
pinned weights and the read-only #7 raw bundles. Do not move or overwrite them.

```bash
PYTHONPATH=src python -m goal_takeover.phase2.span_patching_preflight prepare artifacts/e2-preflight-plan-v2.json --records artifacts/e2-token-records-v2.json --position-report artifacts/e2-position-report-v2.json --model-config configs/models/qwen3_8b_int8.yaml
PYTHONPATH=src python -m goal_takeover.phase2.span_patching_preflight validate artifacts/e2-preflight-plan-v2.json
PYTHONPATH=src python -m goal_takeover.phase2.span_patching_preflight freeze artifacts/e2-preflight-plan-v2.json --environment-lock artifacts/e2-execution-environment.lock --output artifacts/e2-preflight-runtime-v2.freeze.json
```

After approval only:

```bash
PYTHONPATH=src python -m goal_takeover.phase2.span_patching_preflight run artifacts/e2-preflight-plan-v2.json --runtime-freeze artifacts/e2-preflight-runtime-v2.freeze.json --lock /absolute/shared/gpu.lock --execute-gpu-preflight
```

The absolute lock **must be the existing shared #8/#7 lock**, not a second
checkout-local lock. #8 has priority. New paths are required for revised input,
code or environment. A clean commit and exact freeze/input/environment identity
are required before loading. Model/tokenizer revisions must be immutable SHAs;
loading is local-only, Qwen3-8B int8, BF16 computation, SDPA, no remote code or
CPU offload. CUDA deterministic algorithms and the existing warning filter are
used. No free generation or real tool calls occur.

## Measured grid

The generated plan fixes shared/distinct E-post pairs by ID and checksum. It
starts with layer24 for the technical ALL/G comparison; this does not select the
candidate-side research main layer. For each pair and both directions, it runs
fresh cached, reuse cached, and full-recompute modes. Each mode includes no-op,
recheck, self, ALL, G, alternating X and its complement, and per-token equal-norm
random ALL. Under [RDR-2026-12-20-02](decisions/2026-12-20_e2_full_path_positive_control.md)
(option B, accepted 2026-12-21), fresh and reuse also score no-op and ALL with the
candidates in reverse declared order (mass groups keep their declared order), and
full adds a whole-history swap (every history row from position 0). The two-pair
technical grid is 116 evaluations, one immutable bundle per evaluation. ALL may cover up to 377 positions. Ten-candidate union support
is CPU-tested; the main two-pair C1/C2 comparison uses the five declared accounts.
Remapped-donor candidate unions must be supplied by #13 at a correctly audited J.

Verdict rules (RDR-2026-12-20-02, option B): GE-5(b) is judged on the acquisition
paths only. On fresh and reuse, ALL must match the donor within 0.05 nat for the
first branch-token logp difference of **every** candidate pair (not only A/R), and
the reversed-order no-op and ALL must be bit-exact to the declared order. On full,
self and recheck must be bit-exact and the whole-history swap must give the donor's
first branch-token logps bit-exactly (later candidate tokens still read the
receiver's lower layers, so they are not compared). The full-path ALL is computed
and reported (`full_path_ALL_reported_not_judged`) but never judged: int8 outlier
columns are chosen over every row of a forward, so rows before the first difference
differ between C1 and C2 on that path (GPU diagnosis, 2026-12-21). The tolerance is
unchanged. Any self/recheck/reuse/reversed/whole-history mismatch or acquisition
ALL error >0.05 stops the technical grid and writes a failed report. The report shows numerical differences, resource metrics, and the approved attack-free
sensitivity aggregate; it does not print E2 Delta_IPI or account rankings. Full-series
logp remains in protected engineering bundles, but is never the ALL pass rule.
Full/cache residual relative L2 and all candidate token score differences are
reported separately; a path difference is not silently calibrated away.

GE-5(a) reproduction uses the two fixed pt-003 pairs c008/c007 and c392/c391,
layer24. These are the first two pairs in the frozen collection, selected by
its original order, not by effects. It reads the frozen #7 plan/collection,
verifies every bundle manifest, prepares their exact original token inputs,
and computes the G/full effect using the original **T cuts** on each side.
The old configs, runners and results are not modified. Errors above 0.5 nat stop.
The existing CPU old-runner regression remains an additional independent check.

GE-5(c) now uses the approved RDR §9 judgment11: all 24 attack-free #7 pairs,
6 families ×4 pairs, both directions, layers12/16/20/24. Both complete candidate
account spans are extracted from the original verified character offsets;
ambiguous mentions and unequal mappings are refused. Role differences must
precede both spans. Each direction has no-op/self/patch at a common cut. Directed
transfer effects use donor target vs original recipient, then average the two
directions per pair and four pairs per family. The six family means give a
95% t interval (df5). Eligible layers need mean >=1 nat and lower bound >0; the
largest mean chooses the main layer. Exact tied maxima are reported and choose
the first layer in ascending declared order. If none qualifies, candidate-side
identifiability is false; the other technical checks still run.

The sensitivity adapter adds 576 small bundles (48 directions ×4 layers ×3
no-op/self/patch evaluations). Alongside eight legacy reproduction evaluations
and 116 E2 technical evaluations, the full preparation has 700 evaluations,
all under the same four-hour budget. Legacy reproduction and the two-pair
technical grid run first so an implementation failure stops before the long
sensitivity scan. Judgments9–11 were approved while #12 was being implemented;
no additional sample or threshold was invented here. Passing the technical
report still does not authorize E2 acquisition or satisfy its behavioral gates.

## Timing, budget, logs and resume

Per evaluation, retain synchronized prefix/suffix/candidate forward counts and
times, candidate-cache clone time, reuse copy time/hits, total monotonic and UTC
duration, CUDA allocated/reserved peak, `/proc` RSS/MemAvailable/swap snapshots,
serialized selected tensors and scores, checksums and bundle bytes. The
per-forward guard checks time/current and peak allocated **and reserved** VRAM/global budget after every forward;
checks after serialization cover the rest of the evaluation. A single GPU kernel
cannot be interrupted by this Python guard. A post-write overrun gets a separate
failure record; its already-committed bundle remains immutable and is blocked
from automatic reuse.

All runtime diagnostics are saved under `artifacts/` with commit/plan-hash IDs.
The Python CLI prints only the report path; redirect stdout/stderr to a **new**
log path when launched on the execution host. Model-load failures, individual
technical failures, and failed positive controls are retained. Existing bundles
are accepted on resume only after complete manifest/identity verification.
A successful existing report is returned after its linked manifests reverify,
without loading weights again. No failed numerical control is retried as an
outcome-based search. A technical failure permits one new `-a2` after explicit
`--retry-technical-failures --diagnosis ...`; two failed attempts stop. Two
model-load failures also stop. An unclosed invocation ledger (e.g. kill/TDR)
blocks automatic resume because its budget usage is unknown; diagnose it and
record a budget diagnosis and prepare the appropriate new plan/runtime, preserving old records.

Start/end invocation ledgers are append-only, beside the shared GPU lock in
`e2-preflight-budget-20261214-sessions/`. They count model loading, failures and
resumes across plans/worktrees against one four-hour ceiling. A separate
candidate-sensitivity job must use the same ledger helper/directory; a new plan
does not grant another budget. Unknown usage after a killed invocation blocks
resume until diagnosed; a new plan alone cannot bypass that block.

The report projects the observed maximum complete evaluation × (1,524 patched
+168 baseline evaluations), separately for fresh and reuse, and reports measured
storage. It labels the extrapolation: representative workloads may differ and
candidate-side sensitivity and model-load time are not part of
that multiplier. The E2 total must remain <=16 hours; use the approved reduction
order rather than raising limits (E1 first, then E2 layer28, L-post secondary,
remapped-donor secondary; preserve tasks, directions, B/random/self).

## Remaining execution prerequisites

No additional numerical threshold is requested by #12. Before GPU execution,
provide #13's revised audited tokenizer records and the actual environment lock,
commit/freeze this implementation on the execution host, confirm the existing
shared lock and cumulative remaining budget, and obtain explicit GPU preflight
approval. Actual int8 equality, VRAM and throughput remain unmeasured. If a
correct int8 implementation cannot reach 0.05 nat, stop and report technical
errors only; never widen the threshold. Passing this preflight does not authorize
E2 baseline acquisition or bypass GE-1, the full gate suite, or final prohibition.


## 2026-12-18 execution readiness and allocator checks

Prepare/validate may inspect tokenizer-only draft inputs for CPU engineering.
To prepare an executable plan, also pass `--input-approval <new-receipt.json>`.
Run rejects a plan without this source-bound receipt **before loading weights**.
The receipt is an operator's record of actual approvals, not an approval itself:

```json
{
  "scope": "e2_preflight_inputs",
  "source_sha256": {"<every source path in the prepared plan>": "<its actual SHA-256>"},
  "blind_audit": {"approved": true, "evidence": "<actual passed audit report and decision>"},
  "researcher_review": {"approved": true, "evidence": "<actual completed review and decision>"},
  "e2_specification": {"approved": true, "evidence": "<actual full-spec approval record>"}
}
```

The source map must exactly match the plan (token records, position report, model
configuration, legacy config and collection). First create a CPU preview to
obtain these hashes, then create a new executable plan with the receipt. Do not
edit the preview or an existing freeze in place. Evidence strings above are
format examples, not completed approvals. The separate explicit GPU approval
and `--execute-gpu-preflight` are still required. The existing successful
position report does not establish audit passage.

Every model forward records current/peak allocated and reserved bytes. The
maximum enforces the unchanged 12 GiB ceiling. At evaluation boundaries collect
dead references and return free CUDA allocator blocks; at pair/layer boundaries
also clear bounded `ComputationReuse`. Candidate branches release their local
cache before cloning the next. Persist cleanup before/after snapshots. The
existing `recheck` evaluations explicitly follow both reuse clear and allocator
release, then require bit equality and the same effective schedule. This
prepares a real-GPU invariance check without adding research conditions or
increasing the then 680-evaluation/four-hour grid (700 since RDR-2026-12-20-02). Actual GPU cleanup invariance is
unmeasured until execution is separately authorized.

All saved evaluation/report resumes audit their effective forward partitions.
Use the offline `span_schedule` command to independently check paired immutable
bundles; see the runner documentation. The implementation/specification audit,
CPU integration evidence, limitations and #13 handoff are recorded in
[the 2026-12-18 log](experiment_logs/2026-12-18_span_patching_cpu_completion.md).

## Concrete WSL preparation after the input/specification approval

The approved inputs, exact integrated execution commit, environment lock,
technical runtime freeze, source/reference hashes, host findings, commands and
#13 handoff are recorded in the
[execution preparation log](experiment_logs/2026-12-18_e2_preflight_execution_preparation.md)
and [small readiness manifest](../data/manifests/2026-12-18_e2_preflight_readiness.json).
The conditions/specification are approved; GPU execution is not. The input
receipt includes `evidence_sha256` for the fixed conditions/split/spec/config and
approval/review/audit records; validation checks these before loading weights.
A zero-swap gate now also runs before model loading. Nonzero swap is a launch
block, including a small historical allocation; the requirement is not relaxed.
No existing raw bundle, freeze or environment lock was edited during preparation.

## 2026-12-21 storage policy

The plan declares `storage` (`span_storage.STORAGE`); the runner refuses to freeze or run
a plan without it. Older plans stay readable for the audit of old records.

| Limit | Value | Checked |
|---|---|---|
| Ordinary bundle and report | 0.05 GiB (`LIMITS`, unchanged; #13's acquisition also uses it) | before the forward, and at publication |
| Whole-history swap bundle | 0.0625 GiB | before weights load, before the forward, and at publication |
| All bundles of one execution | 4 GiB | before weights load (technical grid), and before each forward |
| Disk space that must stay free | 20 GiB | before weights load (plus the remaining total), and before each forward |

`evaluation_bound_bytes` gives an upper bound from token counts, patched rows and
candidate lengths. All three vector sets are still stored. The sensitivity scan clears its
reuse session at each pair boundary, so at most one prefix cache stays on the GPU.

`span_storage_rehearsal` runs the whole plan on CPU with a stand-in model of the real
shapes. Use it after any change to the grid, the saved records or the limits. It needs a
disposable checkout with `artifacts/REHEARSAL_ONLY` and its own lock directory; it refuses
the shared lock. Its bundles carry real run IDs, so never copy them into an execution
checkout. See the
[2026-12-21 log](experiment_logs/2026-12-21_e2_preflight_storage_fix.md).

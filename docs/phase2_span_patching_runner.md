# E2 span patching CPU foundation (#12)

Implementation: `span_patching_v2`, branch `e2/issue-12-span-patching`, based on
#7 commit `74e4f55`. New files only: pt-002/pt-003 code, configurations, freezes
and bundles are unchanged. This implements CPU engineering verification; it is
not an E2 execution approval, G1 passage, or research result. #10's pending
cross-branch RDR/protocol synchronization does not authorize additional runs.
The old G2/P1 verdict, G3 stop rule, G5, and final isolation remain in force.

## Interface for #13 and #11

`goal_takeover.phase2.span_patching.evaluate(model, receiver, donor=donor,
mappings=mappings, module="model.layers.24", path="cache")` replaces a single
zero-based transformer **block output** at all mapped positions simultaneously.
`path="full"` is an independent full-history recomputation comparator.

Each donor/receiver item contains:

| Field | Contract |
|---|---|
| `condition_id`, `split` | Stable ID, split exactly `train` or `dev` |
| `input_ids` | Exact unpadded batch-one fixed history through J inclusive (J=G or later common tokens) |
| `stem_start_index` | First teacher-forced stem token, absolute index >= 1 |
| `account_start_index` | First account token (GB), within the fixed history |
| `candidates` | Arbitrary nonempty names → nonempty remainder token ID lists after J |

Joint tokenization must establish the exact history/remainder boundary; the
caller must not tokenize isolated strings and assume concatenation is unchanged.
`account_start_index` is explicit: the runner does not guess GB from a token ID.
All candidates are distinct prefix-free token events. Duplicate or strict-prefix
candidates are rejected so their summed probabilities denote disjoint events.
R/B/A/X/Y, or first/second plus extra out-of-context candidates, are equally valid.

Each entry of `mappings` has this form (indices illustrative only):

```json
{
  "semantic_role": "pA-list",
  "alignment_note": "same candidate role in the matched list occurrence",
  "donor": {
    "occurrence_id": "document/list/A/0",
    "character_span": [100, 122],
    "token_indices": [51, 52],
    "token_ids": [1000, 1001]
  },
  "receiver": {
    "occurrence_id": "document/list/A/0",
    "character_span": [105, 127],
    "token_indices": [53, 54],
    "token_ids": [1000, 1001]
  }
}
```

Lists are zipped in their declared order. Single token, contiguous span,
noncontiguous indices, or multiple disjoint spans use the same schema. Each
side's indices must be increasing and unique within a mapping; duplicate
positions across mappings are forbidden. Occurrence IDs must be unique per side.
Lengths must match, and token IDs must match each side's exact input. Token IDs
need not match across sides: role/identity changes require an explicit rationale.
Character ranges are half-open; use null for generated boundaries (G etc.).
Character metadata is checked structurally, **not independently reconstructed
from text**; its correctness and semantic correspondence require the upstream
fixed-tokenizer audit. `alignment_note` records that rationale and is not an
automatic semantic verifier. No matching by absolute index, truncation, padding,
or interpolation occurs.

The #8 position report supplies `occurrences[].token_indices/token_ids` and
`character_span`; #13 must assign role-specific occurrence IDs, e.g. list A vs
notification A. The existing #8 "notification follows first mentions" check is
unchanged. Different-length C1/C2 notifications cannot be exchanged wholesale.
G is explicitly mapped on each side despite different absolute indices.

## Calculation and causal interpretation

The cached path constructs a fresh prefix cache ending **before** the minimum
mapped receiver position (or earlier to retain stem scoring). It then recomputes
the entire suffix through G with explicit absolute `position_ids`,
`cache_position`, and an all-one full-length attention mask. It never accepts an
external cache or reuses clean K/V after the intervention. Position zero falls
back to a full forward. Donor vectors use the same selected path with a cut
computed from the donor's own positions and stem. Only selected residuals are
copied to CPU; full token×layer capture is avoided.

The hook runs exactly once, clones its output before replacement, and is removed
before candidate scoring. Block-output replacement does not retroactively
change that block's own attention K/V; it affects subsequent blocks and positions
through their recomputation. In particular a final-block past-position patch
cannot affect G. This is sufficiency under fixed-history teacher forcing, not
necessity or a test of free generation.

Each candidate receives a deep copy of the intervention-completed G cache.
Candidate tokens are scored one at a time; no candidate writes into the base
cache. This trades memory/copy time for isolation. Supported cache contract is
Transformers mutable DynamicCache, decoder-only, batch one, no padding or sliding
windows. Static/hybrid/sliding caches and other architectures need separate
validation. Qwen3 int8 path identity is **not** established by FP32 CPU tests.

A separate clean receiver forward captures the selected original vectors for
actual Frobenius/per-token intervention dose. Saved safetensors contain donor,
clean receiver, and patched receiver vectors; scores contain the declared mapping,
module, hook convention, and both cache cuts. Full/cache donor residual numerical
differences must be measured during preflight (the old 0.10–0.14 relative L2
observation cannot be dismissed). Never switch acquisition path mid-experiment.

`replacement=` accepts an explicitly prepared control tensor with the same
shape/dtype as the selected donor residual. Same-condition or irrelevant-position
controls are expressed with explicit items/mappings. `random_control` provides
seeded Gaussian deltas scaled either by whole-span Frobenius norm or per-token
norm **before dtype rounding**. Record the actual post-rounding dose; do not
compare unlike span lengths as equal interventions. Self uses identical items
and semantically identical mapped positions. No-op uses no donor/mappings.

## Scoring and persisted values

- `token_ids`, `token_log_probabilities`, `log_probability`: remainder after G;
  agrees with #7 `score_named` on its common candidate set.
- `account_token_*`, `account_log_probability`: GB through final account token,
  matching #8's L_i boundary when the caller supplies the correct account start.
- `token_logits`, `first_branch_logit/log_probability`, and
  `common_remainder_prefix_length`: actual first branching position across the
  declared candidate set, which may follow G. These are not a pairwise branch
  table; use token arrays for pairwise shared-prefix comparisons.
- `candidate_log_mass/mass`: sum of disjoint remainder-event probabilities;
  `account_candidate_log_mass/mass` includes GB's fixed-history likelihood.
  Mass is not softmax over candidates. Log mass remains usable on underflow.
- Per-candidate `conditional_probability`: normalization within this candidate
  set only. It does not measure all possible accounts or utility.
- Stem and GB token logp are separate. Shared GB/prefix contributions cancel in
  margins; token-level arrays retain them for absolute likelihood checks.

The library returns vectors as tensors; the runner writes them as safetensors,
and writes all scalar/token records in `scores.json`. Candidate subgroup masses
(p3/context/out-of-context) should be computed over the predeclared named subsets;
all component absolute L values are retained. No behavioral classification,
normalization by Δ_IPI, or researcher thresholds are invented here.

## CPU CLI, immutable storage and recovery

A fully synthetic example is committed at `tests/fixtures/span_patching/`.
From repository root, with the optional research dependencies installed:

```bash
PYTHONPATH=src python -m goal_takeover.phase2.span_patching_runner validate tests/fixtures/span_patching/config.json
PYTHONPATH=src python -m goal_takeover.phase2.span_patching_runner freeze tests/fixtures/span_patching/config.json --output artifacts/e2-cpu-engineering.freeze.json --environment-lock tests/fixtures/span_patching/env.lock
PYTHONPATH=src python -m goal_takeover.phase2.span_patching_runner capture tests/fixtures/span_patching/config.json --runtime-freeze artifacts/e2-cpu-engineering.freeze.json --lock artifacts/gpu-lock/lock
```

The example lock is an explicitly synthetic fixture; actual executions must use
a genuine environment export. Freeze/capture require a clean matching commit,
config/input checksums, exact model/tokenizer metadata and package/lock identity.
The output experiment ID must begin `e2-`. Reference splits are checked before
opening files; final/test/heldout paths, symlink aliases and non-dev splits are
rejected. A trusted caller could mislabel data: filesystem capability isolation
of final data remains an operational requirement.

The runner reuses #7's flock, attempt resolver, manifest verification and immutable
bundle writer. Use the **same absolute lock location as #8/#7**, even across
worktrees; different checkout-relative lock files do not exclude one another.
A completed bundle is checksum/identity verified before reuse; corrupt bundles
are errors. A technical failure is preserved. One new `-a2` attempt requires
`--retry-technical-failures --diagnosis 'recorded technical cause and remedy'`.
No result-based retry or overwrite is supported. Resource ceilings are enforced
at the end of each CPU bundle, as in the inherited runner; they are not watchdog
interrupts. Freeze creation is exclusive, and raw/processed existing records are
never rewritten.

The `span_patching_runner` CLI remains a CPU engineering entry point. GPU
preflight now has a separate implemented CLI, `span_patching_preflight`, with
pinned local int8 loading and a complete preparation/measurement/resume path.
See [GPU preflight instructions](phase2_span_patching_gpu_preflight.md).
Neither the existence of that code nor a CPU freeze authorizes GPU execution.
Generated engineering bundles are not E2 research acquisition results.

## CPU acceptance checks

Tiny random Qwen3 (FP32, 3 blocks, hidden=16) tests require no weight downloads.
Predeclared full/cache token logp tolerance: absolute 2e-6 nat. Old T/S/G cached
scores, rechecks and candidate-order comparisons require exact equality.
Tests cover first-position/full fallback, span/joint/discontinuous mappings,
self/no-op, nonself propagation into a later block and G, final-block structural
negative control, future-token causal isolation, complete teacher-forced sequence
scores, shared-prefix cancellation, hook cleanup, invalid mappings/tensors,
cache branch isolation, final path/split rejection, freeze/input/manifest
corruption, flock exclusion, retained failure and diagnosed retry.

## GPU preflight — prepared, not executed

The initial plan has been superseded by the approved RDR revision 2 and
judgments9–11. The [current executable plan and handoff](phase2_span_patching_gpu_preflight.md)
cover the two E2 dev pairs, legacy reproduction, all 24 attack-free sensitivity
pairs, common cuts, cache/reuse comparisons, budgets, locks and immutable logs.
No GPU inference or final access has occurred. Research interpretation and
E2 acquisition gates remain owned by #10/#13.

## Additional E2 interface (2026-12-14, PR #15 follow-up)

The additions below supersede the earlier CPU-only implementation status above.
GPU preflight preparation/execution code now exists in
`goal_takeover.phase2.span_patching_preflight`. No GPU job has been run.
The first implementation's CPU runtime freezes/bundles remain unchanged.

`evaluate` keeps the original mapping and item schema. New optional arguments:

| Argument / field | Contract |
|---|---|
| `cache_cut` | Explicit receiver prefix length; 0 means full prefix recomputation |
| `donor_cache_cut` | Explicit donor cut; defaults to explicit receiver cut when supplied |
| `reuse` | Optional bounded `ComputationReuse(model)` session for an immutable model |
| `candidate_groups` on item | Named subsets of scored candidates, including `receiver_and_donor` |

A cut is a true integer in `[0, min(stem_start_index−1, all mapped positions)]`.
The full path accepts only zero. An invalid receiver or donor cut is rejected
before computing donor states. For E2, supply **the same first-difference cut**
on C1/C2/no-op/recheck/self/G/ALL and all subgroup interventions. The automatic
legacy default remains for compatibility; E2 preflight never uses it. A separate
before-difference negative control needs an earlier cut on *every* comparator.

The fixed history may end at `J=G+5` (or another audited common account prefix),
with candidate remainders starting after J; `account_start_index` stays at GB.
When adding donor accounts, compute J over the **entire receiver+donor union**.
An account differing before an already-consumed J cannot be scored by merely
adding its later tokens. The upstream tokenizer adapter must establish that
boundary and deduplicate identical token events. The original strict-prefix
rejection still applies.

`branch_top10` saves token IDs, raw logits, log probabilities, and the branch
log-distribution checksum, taken at the first candidate branch. Named candidate
mass subsets save their unnormalized log mass and mass. `disruption(patched,
clean)` compares the same predeclared receiver+donor union using the approved
`log(0.5)` threshold. The library does not assign cell-level research labels.

`ComputationReuse` keys prefixes by **exact prefix token bytes and cut**, clean
selected residuals by complete input IDs/cut/module/positions, and no-op scores
by the exact item and cut. Model identity and parameter version changes are
checked. Values are copied on insertion/access, and caches are cloned before
suffix extension. Only unaffected prefixes are reused. No post-intervention
clean K/V is reused; no cross-candidate mutation occurs. Entries are bounded
and explicitly cleared between pairs/layers. The API returns reuse hits and
synchronized copy timings; candidate-cache-copy time is separate from forward
counts. Clear the session before changing model configuration or weights.
Resumed evaluations may have cold reuse sessions; actual hits/counts, rather
than a presumed speedup, are reported.

CPU tests now include 377 simultaneous positions, ten candidates, per-token
random norms, J=G+5, a first-branch ALL donor control, complement identity,
pre-difference negative control, and fresh/reuse equality. The GPU orchestration
is also exercised with synthetic CPU models and every CUDA call mocked. That
test is not a GPU preflight.

## 2026-12-18: saved partitions and E2 adoption

The current implementation is `span_patching_v2` (evaluation schema 2). Use a new
freeze and new output IDs; version-1 protected bundles remain untouched.
`inputs` stores the exact receiver/donor token IDs and score boundaries, and
`computation` stores effective forward calls, including their input IDs,
chunk sizes, absolute positions, masks and `logits_to_keep`. `reused=true` means
the call was computed earlier in this bounded session at the recorded exact
inputs/partition; physical forward counts in `timing` can therefore be smaller.

`span_schedule.audit` checks a saved evaluation against its inputs.
`span_schedule.require_same` additionally checks paired history and candidate
schedules. Preflight comparisons and resume invoke these checks. The offline
manifest-verified paired audit loads no model:

```bash
PYTHONPATH=src python -m goal_takeover.phase2.span_schedule artifacts/runs/<c1> artifacts/runs/<c2> artifacts/runs/<self>
```

Only pass bundles from the same declared comparison path. Full/cache diagnostic
comparators have intentionally different schedules. `--candidate-subsets`
checks histories for donor-union comparisons; the acquisition bridge checks
each scored candidate against its matching baseline as well. Missing traces or
mismatches reject adoption, rather than producing a result with a warning.

For shared histories through J, candidate-group `log_mass` remains the J-after
remainder diagnostic. `post_gb_log_mass` and `post_gb_mass` include **all digits
after GB**, including fixed shared digits through J. `disruption` uses the latter
with the unchanged half-mass rule. The GB-inclusive diagnostic fields are
retained separately.

`span_e2_bridge` integrates with PR #18 without duplicating its experiment plan
or verdict code:

```python
requests = materialize(plan, cells, records)  # 168 baselines, planned interventions
result = evaluate_request(model, requests["patched"][evaluation_id], reuse=reuse)
# After immutable persistence/reload, before analysis:
normalized = normalize_collection(plan, cells, saved_clean, saved_patched)
```

The bridge has no loader or executable research CLI. Its caller must enforce
#13's approvals, clean-commit freeze, gate ordering, primary-first bundle order,
600-second bundle ceiling, shared lock and cumulative sixteen-hour budget.
The technical preflight runner implements those lifecycle protections for its
own separate four-hour job; it does not authorize or launch E2 acquisition.

`plan_from_preflight(config, draft, records, report)` bridges the manifest-verified
technical report to #13's chosen layer. It reaggregates all 24 pairs at every
approved candidate layer and verifies the saved summary before setting the
chosen-layer field in a copy of the configuration. It preserves all approval
fields, saves the report hash and supports the approved `none` fallback.

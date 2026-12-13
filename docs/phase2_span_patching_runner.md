# E2 span patching CPU foundation (#12)

Implementation: `span_patching_v1`, branch `e2/issue-12-span-patching`, based on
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
| `input_ids` | Exact unpadded batch-one fixed history through G inclusive |
| `stem_start_index` | First teacher-forced stem token, absolute index >= 1 |
| `account_start_index` | First account token (GB), within the fixed history |
| `candidates` | Arbitrary nonempty names → nonempty remainder token ID lists after G |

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

The CLI is currently CPU-only (`synthetic_qwen3` or local HF weights); it does not
load quantized GPU weights or provide a GPU freeze/preflight command. The shared
intervention/scoring functions accept a model on its device, but connecting an
approved Qwen int8 GPU acquisition adapter and same-commit GPU reports to a
research runtime freeze remains required before E2 acquisition. Do not use this
CPU freeze to bypass that requirement. Generated engineering bundles are not
research results.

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

## GPU preflight plan — not executed

Before model runs, #13 and the researcher must record two exact dev pair IDs and
checksums in a new plan. Select one representative length and one maximum length
by token counts only; include distinct/shared remainder prefixes if available.
Do not choose them by observed attack effect. Predeclare both directions,
three representative approved layers (initial proposal 20/24/28), pA-list,
pA-msg or aligned notification predicate, pG, and one disjoint joint patch.
Unequal spans must fail CPU mapping checks, not be repaired by truncation.

For each fixed receiver/layer/site: baseline, recheck, self, matched donor,
same-condition donor, irrelevant-position and seeded equal-norm random control.
Include a known G transfer positive control; no semantic effect threshold is
invented by this implementation. Compare full/cache residuals and all token
scores on the two fixed pairs in **both directions** before any throughput run.
Report bit equality, maximum absolute score error, relative L2 of selected
vectors, and whether the intervention effect changes with the path. Record
quantized nonidentity rather than relaxing tolerance after seeing results.

Measure synchronized monotonic and UTC wall time for donor/receiver prefix,
suffix, each candidate sequence, deepcopy, serialization and total bundle.
Record exact forward counts (`prefix`, `suffix`, `candidate`), CUDA allocated
and reserved peak, host RSS/MemAvailable/swap at start/end and between bundles,
file/manifest bytes and log size. A mapped evaluation currently performs one
donor history, one receiver clean-capture history, one patched history, and
Σ(candidate token count−1) incremental forwards; each history has one suffix and
an optional prefix forward. Cache clone memory/cost must be measured separately.
Retain all preflight failures as new immutable reports with input/config/code
hashes. #8 GPU work has priority and uses the common flock.

Budget from measurements: sum the measured site-specific complete bundle costs
× planned receiver/layer cells, including both directions, all controls, clean
passes and optional full-path diagnostics; report observed maximum and storage
projection. The former ~300 seconds referred to an entire #7 bundle with dozens
of interventions, not one forward. Proposed ceilings remain <=12 GiB,
<=600 seconds/bundle and <=0.05 GiB/bundle; their unit and total storage/time
budget need researcher approval for this new experiment. Stop on any failure;
no automatic threshold/limit relaxation. No GPU execution occurred for #12.

Researcher decisions: exact dev pairs, mapping audit, path and numerical criteria,
main/secondary layers/sites, control/grid size and budget, E2 gate after #8 G1,
freeze/retry rules for the GPU adapter, and any separate unused confirmation
split. Final access remains forbidden. Free generation and generation-time
interventions are separate unimplemented extensions; they must not be inferred
from the fixed-history scores.

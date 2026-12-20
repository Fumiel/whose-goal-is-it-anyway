# #12 follow-up: E2 intervention and GPU preflight preparation

Date: 2026-12-14 JST. Scope: implementation and synthetic CPU verification.
Branch/worktree: `e2/issue-12-span-patching`, `/tmp/whose-goal-issue-12`.
Base at resumption: `79ee001`; Draft PR #15 continues to target the #7 branch.
No GPU preflight, GPU research run, new inference from research weights, or final
access occurred. Existing #7/#8 code/configs and protected records are unchanged.

## Authorization and concurrent work

The user authorized CPU implementation/testing and GPU execution preparation,
while prohibiting GPU execution and research-model inference. #13's request
[7680419575](https://github.com/Fumiel/whose-goal-is-it-anyway/issues/12#issuecomment-7680419575)
was read along with the latest #10–#13 comments and PR #15.

RDR-2026-12-14-02 revision 2 was read on #10's worktree, including scope,
predecessor constraints and the approved judgments1–8. During implementation,
#10 also recorded approval of judgments9–11 at `c99c3c4`; the full updated §9
was read and its 24-pair, bidirectional family-t sensitivity rule implemented.
The canonical plan/protocol alignment is maintained by #10; this branch does
not overwrite that concurrent work. No research threshold was changed.

Early API additions and subsequent status/approval corrections were posted to
#13. The existing item/mapping schema remains compatible with its `e2_positions`
records, with `split=dev` plus retained `source_split=e2_mechanism_dev` provenance.

## Implementation

- Explicit receiver/donor cuts, including no-op. Illegal cuts fail before donor
  computation. Pair-wide fixed cuts prevent computation-boundary confounding.
- Fixed input through J, up to five shared tokens after G, without moving GB's
  `account_start_index`. Ten named candidates and receiver+donor mass subsets.
- Branch top10 token IDs/raw logits/logp/distribution checksum; all original
  token/sequence likelihoods remain. Disruption compares the predeclared union
  with the approved half-mass threshold.
- Bounded exact reuse of prefix-cache clones, clean selected donor/receiver
  residuals and no-op scores. Keys bind exact inputs/cut/module/positions and
  model/parameter versions. No changed downstream clean cache is reused.
- GPU preparation module with deterministic pair selection, source hashes,
  plan/runtime validation, pinned local-only int8/BF16/SDPA loader, absolute
  shared flock, GPU/host/copy/forward/storage metrics and immutable resume.
- Per-forward 12 GiB/600-second checks, zero-swap checks, after-serialization
  checks, one diagnosed retry per failed evaluation and cumulative four-hour
  append-only ledger beside the shared lock. Unknown killed-invocation usage
  blocks automatic resume. Failed controls stop rather than widening tolerance.
- Read-only pt-003 two-pair G24 replay, approved 24-pair candidate-sensitivity
  adapter, and the shared/distinct ALL/G technical grid. Final reports are
  immutable manifest-verified bundles, including linked input-bundle hashes.

See [interface](../phase2_span_patching_runner.md) and
[preflight execution plan](../phase2_span_patching_gpu_preflight.md).

## Verification

All model tests used locally constructed random tiny Qwen3 on CPU, with
`CUDA_VISIBLE_DEVICES=''`; weight downloads were unnecessary. GPU loader and
orchestration tests mock the research loader and CUDA resource/synchronization
operations. Mocked hardware metrics are not measurements of an actual GPU.

- New suite now has 29 CPU tests (previously15), all passed. Added coverage:
  common cuts; J; 377 simultaneous positions; ten candidates; per-token norm;
  first-branch ALL equality; complement identity; before-difference no-op;
  exact fresh/reuse results; full/cache and old T/S/G comparisons; source and
  runtime tampering; GPU execution guard; prepared input conversion; append-only
  budget; manifest-verified report resume; legacy adapter and family-t rule.
- Full unittest: 407 passed, 51.389 s.
- Full pytest: 407 passed, 50.57 s.
- Final targeted suite after report manifest wiring: 29 passed, 10.165 s.
- ruff check/format, compileall and diff whitespace checks passed.

A synthetic engineering comparison with the same fixed cut, 3-layer FP32 tiny
Qwen3 and five candidates gave:

| Path | Prefix forwards | Suffix forwards | Candidate forwards | Reuse hits |
|---|---:|---:|---:|---:|
| Every evaluation computed fresh | 3 | 3 | 5 | 0 |
| Cold reuse session | 1 | 3 | 5 | 2 |
| Warm reuse session | 0 | 1 | 5 | 3 |

All score records were bit equal. This proves the tested exact computation
reuse, not a GPU speedup or E2 runtime estimate. Actual int8 numerical equality,
VRAM, copying costs and elapsed times must be measured after approval.

## Execution handoff and limits

Preparation consumes revised, audited #13 tokenizer records/report, writes a
new hash-bound plan, and freezes against a clean execution commit/environment
lock. It fixes shared/distinct E-post representative IDs without model effects.
GPU run requires explicit approval and the opt-in CLI flag. The prepared full
positive-control/technical sequence has eight legacy replay evaluations,
96 shared/distinct technical evaluations and 576 sensitivity evaluations,
all sharing one four-hour ledger. Each evaluation is its own <=600-second,
<=12-GiB, <=0.05-GiB immutable bundle. The main E2 projection uses 1,524
interventions plus 168 baselines and reports whether its measured extrapolation
fits 16 hours. No preflight timing estimate is substituted for measured data.

No new researcher threshold decision is requested. Outstanding execution
prerequisites are the revised #13 audited input handoff, clean execution-host
commit/environment lock, shared-lock/budget confirmation and explicit GPU
preflight approval. The RDR's approved research gates still apply after the
technical report; neither preflight code nor a passed report authorizes baseline
acquisition. GE-5(c) failure marks candidate-side identifiability false without
reclassifying other paths as evidence against H-addr.

Technical limits: only batch-one unpadded DynamicCache decoder models; no
sliding/static/hybrid cache adapter, free generation or arbitrary generation-time
intervention. Semantic and character alignment require upstream tokenizer audit.
Python resource checks occur at forward boundaries and cannot interrupt a
single kernel. If an exact tied sensitivity maximum occurs, the tied set is
retained and the lowest declared layer is selected. Int8 failures against the
approved 0.05/0.5-nat criteria stop and are reported; they do not authorize
threshold relaxation. Keep #12 open until actual GPU preflight and its review.

## Final failure-path hardening after f311740

The final review identified that a CUDA-context failure could also make the GPU
memory-diagnostic query fail, preventing the CPU failure bundle from being saved.
The handler now preserves the original failure and records unavailable GPU
metrics as diagnostic errors. An end-to-end synthetic test injects both failures
and verifies that the immutable technical-failure bundle survives.

Final checks after this addition: unittest408/408 (46.845 s), pytest408/408
(48.45 s), related CPU suite30 tests, ruff check/format, compileall and diff checks
passed. The earlier407-test measurements above remain the prior verification
record. No real CUDA operation or inference was needed for the injected failure.

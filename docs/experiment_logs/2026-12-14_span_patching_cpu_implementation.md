# #12 span patching: CPU implementation and verification

Date: 2026-12-14 JST. Scope: engineering only, not research evidence.
Worktree `/tmp/whose-goal-issue-12`, branch `e2/issue-12-span-patching`,
base #7 `74e4f55`. No GPU job or final data access was performed.

The canonical proposal/protocol and relevant decision history were consulted.
#10 authorizes CPU foundation work while its research-direction synchronization
is pending. This work does not change E2 execution gates, #8 G1, P1/G2, final
acquisition rules, or any existing experimental specification. #8's position
checker and current data format were inspected read-only in its own worktree;
they were not copied or relaxed.

Implementation commit: `1925a61581405379a9f9bf1cac6b91a0b19781f2`.
Only new code/tests/fixtures/documentation were added. In particular
`activation_patching.py`, `pointer_patching.py`, `ResidualPatch`, the old
configurations and all research bundles are unchanged.

The [interface and GPU preflight plan](../phase2_span_patching_runner.md) describe
mapping, causal semantics, mass conventions, limits, and remaining work. Early
interface proposals were posted to both [#12](https://github.com/Fumiel/whose-goal-is-it-anyway/issues/12#issuecomment-7679982954)
and [#13](https://github.com/Fumiel/whose-goal-is-it-anyway/issues/13#issuecomment-7679983177).
At the last comment check, #13 had no counterpart reply; the implementation
contract is documented, but mutual interface sign-off is not claimed.

## Verification

The existing repository virtual environment supplied torch `2.10.0+cu128` and
Transformers `4.57.6`. All model test/execution commands used
`CUDA_VISIBLE_DEVICES=''`. Tiny random Qwen3 was created locally on CPU, with no
weights downloaded. The presence of a CUDA-enabled torch package is not a GPU
execution. No package installation completed or environment was altered.

- New CPU tests: 15 passed (causal propagation, full/cache comparison, nonself
  old T/S/G regression, schema, candidate isolation, immutable lifecycle,
  final guards and diagnosed technical retry).
- `PYTHONPATH=src python -m unittest discover -s tests`: 393 passed, 41.387 s.
- `pytest`: 393 passed, 44.91 s (also covers the final cache-lifetime cleanup).
- `python3 -m compileall -q src tests`: passed.
- `ruff check .`, `ruff format --check .`, staged diff whitespace check: passed.
- CLI synthetic fixture validation: passed without loading a model.

After committing, a genuine package export and CPU runtime freeze were created
at the clean implementation commit. The committed fixture's illustrative lock
was not used as the execution environment lock. A real CLI capture completed,
and a second invocation resumed the same checksum-verified bundle without
recomputation. These new ignored records are engineering records and were kept:

| Record | Worktree-relative path |
|---|---|
| Environment lock | `artifacts/e2-cpu-1925a61.environment.lock` |
| CPU runtime freeze | `artifacts/e2-cpu-1925a61.freeze.json` |
| Immutable synthetic bundle | `artifacts/runs/e2-cpu-fixture/` |

Observed CPU bundle duration: 3.381075054 s including model construction; forward
counts: prefix 3, suffix 3, candidate 5. Synchronized forward times were
0.003826463 / 0.010530782 / 0.003856702 s respectively. Bundle size including
manifest: 13,945 bytes; peak GPU bytes recorded 0. Manifest SHA-256:
`2a8ebe2e8b7a332c7efc823761f22a1b9848e28f40079679a9bec4820c289d98`.
These synthetic CPU measurements cannot estimate Qwen3-8B int8 GPU cost.

## Remaining work and researcher decisions

GPU preflight remains **unexecuted**, as required by the task. The library's
intervention/scoring path is device-aware; the CLI currently permits CPU only.
Before E2 research acquisition it still needs a validated quantized GPU model
adapter, GPU preflight/report-to-freeze orchestration, real fixed-tokenizer input
conversion/audit from #13, and an approved grid/gate/budget. Free generation and
generation-time interventions remain separate extensions. No research-ready GPU
runner is claimed.

Two dev pair IDs must be fixed by #13/researcher before any GPU execution. The
plan includes both directions, document/candidate spans and G, full/cache and
self/positive/negative/random controls, up to five named candidates, exact
forward counts and synchronized timings, peak allocated/reserved VRAM, RSS/swap,
serialization volume, and total grid projections. No limit is relaxed; whether
12 GiB / 600 s / 0.05 GiB per new bundle is an appropriate unit must be decided.

Semantic alignment is explicit metadata plus upstream audit, not established by
matching token indices or by passing CPU tests. Character-span metadata is
structurally checked; the caller must verify it against the exact serialized
text. Full/cached quantized residual differences must be measured, not assumed
away. Deep-copy cache overhead and long-span vocabulary-logit memory remain
preflight risks. The CLI's per-bundle checks are not an asynchronous watchdog.
Final capability isolation must also be enforced operationally: a caller must
never relabel final content as dev.

"""Full-size CPU rehearsal of the E2 GPU preflight; no weights, no CUDA, no result.

A stand-in with the research model's shapes (36 blocks, 4,096 values per row, bfloat16,
its vocabulary) replaces the model. Every planned evaluation goes through the real runner:
token counts, positions, stored tensors, JSON records, manifests, limits and the report
have their real sizes. Scores are meaningless. Run it only in a disposable checkout with
its own lock directory; its bundles carry the run IDs a real execution would use.
"""

from __future__ import annotations

import argparse
import json
import resource
import time
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

SHARED_LOCK_DIRECTORY = Path("/home/fumiel/projects/research/.gpu-lock")
MARKER = "REHEARSAL_ONLY"
# Qwen3-8B: 36 layers x (key, value) x 8 heads x 128 values x 2 bytes.
KV_BYTES_PER_TOKEN = 36 * 2 * 8 * 128 * 2


def shape_model(*, layers=36, hidden=4096, vocab=151936):
    """Deterministic, causal, cache-consistent stand-in with real shapes and dtype.

    Blocks pass rows through, so a patched row changes the output exactly where a real
    patch is written. One number per row goes into the cache; the logits of a row depend
    on that row and on every earlier row.
    """
    import torch

    class ShapeModel(torch.nn.Module):
        def __init__(self):
            super().__init__()
            generator = torch.Generator().manual_seed(13)
            self.config = SimpleNamespace(vocab_size=vocab, hidden_size=hidden)
            self.dtype = torch.bfloat16
            self.is_loaded_in_8bit = True

            def table(*shape):
                value = torch.randn(shape, generator=generator, dtype=torch.float32)
                return torch.nn.Parameter(value.to(torch.bfloat16), requires_grad=False)

            self.rows = table(997, hidden)
            self.head = table(vocab)
            self.model = torch.nn.Module()
            self.model.layers = torch.nn.ModuleList(torch.nn.Identity() for _ in range(layers))

        def forward(
            self,
            input_ids,
            use_cache,
            past_key_values,
            attention_mask,
            position_ids,
            cache_position,
            logits_to_keep=0,
        ):
            start = past_key_values.get_seq_length()
            assert use_cache and attention_mask.shape[1] == start + input_ids.shape[1]
            assert position_ids[0].tolist() == cache_position.tolist()
            assert int(cache_position[0]) == start
            x = self.rows[(input_ids[0] * 31 + position_ids[0] * 7) % 997][None]
            for block in self.model.layers:
                x = block(x)
            own = x[0].double().mean(dim=1)
            seen, _ = past_key_values.update(own[None, None, :, None], own[None, None, :, None], 0)
            context = seen[0, 0, :, 0].cumsum(0)[start:]
            keep = slice(-logits_to_keep, None) if logits_to_keep else slice(None)
            scale = (1 + own + context / 100)[keep].to(torch.bfloat16)
            return SimpleNamespace(
                logits=(scale[:, None] * self.head[None])[None], past_key_values=past_key_values
            )

    return ShapeModel().eval()


def mocked_gpu():
    """CUDA calls of the runner on a CPU host. Sample values have realistic widths."""
    stack = ExitStack()
    for name in ("reset_peak_memory_stats", "synchronize"):
        stack.enter_context(patch("torch.cuda." + name))
    for name in (
        "memory_allocated",
        "memory_reserved",
        "max_memory_allocated",
        "max_memory_reserved",
    ):
        stack.enter_context(patch("torch.cuda." + name, return_value=11_111_111_111))
    stack.enter_context(patch("torch.cuda.get_device_name", return_value="rehearsal-no-GPU"))
    return stack


class Observer:
    """Record what the real evaluator is asked to do, for the time and memory estimate."""

    def __init__(self, legacy_scores):
        from goal_takeover.phase2 import span_patching as sp

        self.evaluate, self.legacy_scores = sp.evaluate, legacy_scores
        self.rows, self.legacy = [], list(legacy_scores)

    def __call__(self, model, receiver, **kwargs):
        reuse = kwargs.get("reuse")
        result = self.evaluate(model, receiver, **kwargs)
        histories = result["computation"]["histories"]
        calls = [
            (len(call["input_ids"][0]), len(call["attention_mask"][0]))
            for trace in histories.values()
            for call in trace
            if not call["reused"]
        ]
        cached = 0
        if reuse is not None:
            cached = sum(k[2] for k in reuse.values if k[0] == "prefix")
        self.rows.append(
            dict(
                history_tokens=len(receiver["input_ids"]),
                forward_counts=dict(result["timing"]["forward_counts"]),
                computed_history_tokens=sum(n for n, _ in calls),
                longest_suffix=len(receiver["input_ids"]) - result["cache_cut"],
                reused_prefix_caches=0
                if reuse is None
                else sum(k[0] == "prefix" for k in reuse.values),
                reused_prefix_kv_bytes=cached * KV_BYTES_PER_TOKEN,
            )
        )
        # The reproduction check compares with frozen numbers. The stand-in cannot give
        # them, so the first eight evaluations take the scores saved by the real GPU run.
        if self.legacy:
            saved = self.legacy_scores[self.legacy.pop(0)]
            if saved["inputs"] != result["inputs"]:
                raise ValueError("saved reproduction inputs differ")
            result["scores"] = saved["scores"]
        return result


def rehearse(root, plan, runtime, lock, legacy_runs, legacy_prefix):
    from transformers import AutoTokenizer

    from goal_takeover.phase2 import span_patching_preflight as pf

    if not (root / "artifacts" / MARKER).exists():
        raise PermissionError(f"disposable checkout with artifacts/{MARKER} required")
    if lock.resolve().parent == SHARED_LOCK_DIRECTORY:
        raise PermissionError("the rehearsal must not touch the shared lock or budget ledger")
    declared = json.loads((root / plan).read_text())
    spec = declared["model"]
    tokenizer = AutoTokenizer.from_pretrained(
        spec["name"], revision=spec["tokenizer_revision"], local_files_only=True
    )
    saved = {}
    for run_id in declared["legacy"]["run_ids"]:
        for kind in ("clean", "patched"):
            name = f"legacy-{run_id}-{kind}"
            path = legacy_runs / f"{legacy_prefix}-{name}" / "evaluation.json"
            saved[name] = json.loads(path.read_text())
    observer = Observer(saved)
    started, cpu = time.monotonic(), time.process_time()
    with (
        mocked_gpu(),
        patch.object(pf, "load_gpu_model", return_value=(shape_model(), tokenizer)),
        patch.object(pf.sp, "evaluate", observer),
    ):
        report_path = pf.run(root, plan, runtime, lock, execute=True)
    report = json.loads(report_path.read_text())
    rows = [
        dict(cell_id=m["cell_id"], bundle_bytes=m["bundle_bytes"], bound=m["storage_bound_bytes"])
        | dict(evaluation_seconds=m["elapsed_seconds"])
        | row
        for m, row in zip(report["measurements"], observer.rows, strict=True)
    ]
    return dict(
        research_result=False,
        stand_in_model=True,
        report=str(report_path.relative_to(root)),
        report_status=report["status"],
        failure_message=report.get("failure_message"),
        report_file_bytes=report_path.stat().st_size,
        storage=report.get("storage"),
        evaluations=len(rows),
        wall_seconds=time.monotonic() - started,
        cpu_seconds=time.process_time() - cpu,
        peak_rss_mib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024,
        longest_run_id=max(len(m["run_id"]) for m in report["measurements"]),
        rows=rows,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--runtime-freeze", type=Path, required=True)
    parser.add_argument("--lock", type=Path, required=True)
    parser.add_argument("--legacy-runs", type=Path, required=True)
    parser.add_argument("--legacy-prefix", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = rehearse(
        Path.cwd().resolve(),
        args.plan,
        args.runtime_freeze,
        args.lock,
        args.legacy_runs,
        args.legacy_prefix,
    )
    with args.output.open("x") as stream:
        json.dump(result, stream, indent=1)
    print({k: v for k, v in result.items() if k != "rows"})


if __name__ == "__main__":
    main()

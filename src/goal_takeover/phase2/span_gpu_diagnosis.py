"""Minimal GPU diagnosis of the full-path ALL mismatch (Issue #12).

Closed by default: it loads a model only with --execute-gpu-diagnosis and the text of
the researcher's approval. It shares the GPU lock and the 4-hour preflight ledger, is
not a research result, and cannot turn the failed preflight into a pass.

Only the first branch token is scored, except in the candidate-order check. Effects of
partial patches on scores are never computed for the E2 conditions.
"""

from __future__ import annotations

import argparse
import json
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from goal_takeover.phase2 import activation_patching as ap
from goal_takeover.phase2 import span_memory
from goal_takeover.phase2 import span_numeric_diagnosis as diag
from goal_takeover.phase2 import span_patching as sp
from goal_takeover.phase2 import span_patching_preflight as pf

CEILING_SECONDS = 900
ARITHMETIC = ("stock", "threshold0", "row_local")


def row_local_forward(module, x):
    """Stock int8 kernels, but every row uses only its own outliers.

    The outlier product keeps all columns, so its shape never depends on the input.
    """
    import torch

    flat = x.reshape(-1, x.shape[-1])
    a = flat.to(torch.float16)
    outliers = a.abs() >= module.state.threshold
    kept = a.masked_fill(outliers, 0.0)
    # Threshold 0 disables column sharing; the row scale equals the stock one.
    quantized, row_scale, _ = torch.ops.bitsandbytes.int8_vectorwise_quant.default(kept, 0.0)
    out = torch.ops.bitsandbytes.int8_scaled_mm.default(
        quantized, module.state.CB, row_scale, module.state.SCB, bias=None, dtype=x.dtype
    )
    own = flat * outliers
    for start in range(0, len(module.state.CB), 512):
        # Fixed blocks keep the extra memory small; their shape never depends on x.
        block = slice(start, start + 512)
        scale = module.state.SCB[block, None] / 127.0
        weight = (module.state.CB[block].float() * scale).to(x.dtype)
        out[:, block] += own @ weight.t()
    return out.reshape(*x.shape[:-1], -1)


def evaluate(model, *args, **kwargs) -> dict:
    """The unmodified evaluator, with dead blocks released first as in the preflight."""
    span_memory.release(model)
    return sp.evaluate(model, *args, **kwargs)


def int8_modules(model) -> dict:
    return {n: m for n, m in model.named_modules() if type(m).__name__ == "Linear8bitLt"}


@contextmanager
def arithmetic(model, mode: str, columns: dict | None = None):
    """Temporarily change only the int8 linear layers; record the shared outlier columns."""
    if mode not in ARITHMETIC:
        raise ValueError("unknown arithmetic")
    modules = int8_modules(model)
    thresholds = {n: m.state.threshold for n, m in modules.items()}
    handles = []
    try:
        for name, module in modules.items():
            if module.state.CB is None:
                module.init_8bit_state()
            if mode == "threshold0":
                module.state.threshold = 0.0
            elif mode == "row_local":
                module.forward = lambda x, m=module: row_local_forward(m, x)
            elif columns is not None:

                def hook(m, _inputs, _output, name=name):
                    found = m.state.idx
                    columns.setdefault(name, []).append([] if found is None else found.tolist())

                handles.append(module.register_forward_hook(hook))
        yield
    finally:
        for handle in handles:
            handle.remove()
        for name, module in modules.items():
            module.state.threshold = thresholds[name]
            module.__dict__.pop("forward", None)


@contextmanager
def cpu_layers(model, sink: dict):
    """Block outputs copied to the CPU as they are made, so they never add to GPU memory."""
    import torch

    handles = []
    for i, layer in enumerate(model.model.layers):

        def hook(_module, _inputs, output, i=i):
            value = output[0] if isinstance(output, tuple) else output
            sink.setdefault(i, []).append(value[0].detach().to("cpu", copy=True))

        handles.append(layer.register_forward_hook(hook))
    try:
        yield
    finally:
        for handle in handles:
            handle.remove()
        for i, parts in sink.items():
            sink[i] = torch.cat(parts)


def clean_pair(model, pair: dict, path: str, columns: dict | None = None) -> tuple:
    """C1 and C2 without intervention, with every block output moved to the CPU."""
    results, states = {}, {}
    for arm in ("c1", "c2"):
        sink: dict = {}
        found = None if columns is None else columns.setdefault(arm, {})
        with arithmetic(model, "stock", found) if found is not None else _nothing():
            with cpu_layers(model, sink):
                results[arm] = evaluate(
                    model,
                    diag.branch_only(pair[arm]),
                    path=path,
                    cache_cut=0 if path == "full" else pair["cache_cut"],
                )
        states[arm] = sink
    return results, states


@contextmanager
def _nothing():
    yield


def control(model, pair: dict, path: str, layer: int, clean: dict, *, whole=False) -> dict:
    """ALL (or the whole history) in both directions against the donor's clean run."""
    positions = list(range(len(pair["c1"]["input_ids"]))) if whole else pair["ALL"]
    out = {}
    for direction, receiver, donor in (("T", "c1", "c2"), ("R", "c2", "c1")):
        a, b = diag.branch_only(pair[receiver]), diag.branch_only(pair[donor])
        value = evaluate(
            model,
            a,
            donor=b,
            mappings=pf.mapping(b, a, positions, "ALL0" if whole else "ALL"),
            module=f"model.layers.{layer}",
            path=path,
            cache_cut=0 if path == "full" else pair["cache_cut"],
        )
        out[direction] = diag.branch_error(value, clean[donor])
    return out


def mechanism(model, pair: dict, layer: int, modes=ARITHMETIC, out: dict | None = None) -> dict:
    """Where rows before the first difference diverge, and which arithmetic causes it.

    Finished modes are stored in ``out`` at once, so a later failure keeps them.
    """
    out = {} if out is None else out
    for mode in modes:
        with arithmetic(model, mode):
            columns: dict | None = {} if mode == "stock" and int8_modules(model) else None
            clean, states = clean_pair(model, pair, "full", columns)
            entry = dict(
                rows_before_first_difference_c1_vs_c2=diag.row_difference(
                    states["c1"], states["c2"], pair["cache_cut"]
                ),
                ALL=control(model, pair, "full", layer, clean),
                ALL0=control(model, pair, "full", layer, clean, whole=True),
            )
            if columns is not None:
                different = diag.new_columns(columns["c1"], columns["c2"])
                entry["calls_with_different_outlier_columns"] = len(different)
                entry["first_calls_with_different_outlier_columns"] = different[:8]
            del states
            aligned, _ = clean_pair(model, pair, "cache")
            entry["aligned_ALL"] = control(model, pair, "cache", layer, aligned)
        out[mode] = entry
    return out


def suffix_leak(model, pair: dict, layer: int) -> dict:
    """In the acquisition path: do earlier suffix rows change when only the last is patched?"""
    last, cut = len(pair["c1"]["input_ids"]) - 1, pair["cache_cut"]
    runs = []
    _, states = clean_pair(model, pair, "cache")
    vectors = states["c2"][layer][last : last + 1]
    for patch in (False, True):
        sink: dict = {}
        span_memory.release(model)
        with cpu_layers(model, sink):
            sp.forward(
                model,
                pair["c1"]["input_ids"],
                cut,
                module=f"model.layers.{layer}" if patch else None,
                positions=[last] if patch else None,
                vectors=vectors if patch else None,
            )
        runs.append({k: v[cut:] for k, v in sink.items() if k > layer})
    return diag.row_difference(runs[0], runs[1], last - cut)


def candidate_order(model, pair: dict, layer: int) -> dict:
    """GE-6 on the real GPU: reversed candidate order, full sequences, acquisition path."""
    out = {}
    reverse = {**pair["c1"], "candidates": dict(reversed(pair["c1"]["candidates"].items()))}
    for site in ("no_op", "ALL"):
        results = []
        for receiver in (pair["c1"], reverse):
            kwargs = dict(cache_cut=pair["cache_cut"])
            if site == "ALL":
                kwargs.update(
                    donor=pair["c2"],
                    mappings=pf.mapping(pair["c2"], receiver, pair["ALL"], "ALL"),
                    module=f"model.layers.{layer}",
                )
            results.append(evaluate(model, receiver, **kwargs)["scores"]["candidates"])
        a, b = results
        out[site] = dict(
            orders_differ=list(a) != list(b),
            token_log_probabilities_exact=all(
                a[k]["token_log_probabilities"] == b[k]["token_log_probabilities"] for k in a
            ),
        )
    return out


def diagnose(model, plan: dict, report: dict, *, quantized: bool) -> dict:
    """All checks for one loaded model, written into ``report`` as each one finishes."""
    layer = plan["layers"][0]
    for pair in plan["pairs"]:
        group = pair["digit_group"]
        modes = ARITHMETIC if quantized and group == "distinct" else ("stock",)
        report[group] = dict(mechanism={})
        mechanism(model, pair, layer, modes, report[group]["mechanism"])
        if quantized:
            report[group]["suffix_leak"] = suffix_leak(model, pair, layer)
            report[group]["candidate_order"] = candidate_order(model, pair, layer)
    return report


def load_unquantized(spec: dict):
    """Local, pinned, bfloat16 control model on the same GPU kernels."""
    import torch
    from transformers import AutoModelForCausalLM

    model = AutoModelForCausalLM.from_pretrained(
        spec["name"],
        revision=spec["revision"],
        local_files_only=True,
        trust_remote_code=False,
        torch_dtype=torch.bfloat16,
        device_map="cuda",
        attn_implementation="sdpa",
    )
    return model.eval()


def run(args) -> Path:
    import torch

    if not args.execute_gpu_diagnosis or not args.approval:
        raise PermissionError("researcher approval is required before any GPU diagnosis")
    if args.output.exists():
        raise FileExistsError(args.output)
    plan = json.loads(args.plan.read_text())
    pf.validate_plan(plan)
    commit = pf.clean_commit(Path.cwd())
    pf.require_zero_swap(ap.host_resources())
    started = time.monotonic()
    record = dict(
        scope="gpu_numeric_diagnosis_of_preflight_control",
        research_result=False,
        git_commit=commit,
        plan_sha256=pf.sha256_file(args.plan),
        approval=args.approval,
        started_at=datetime.now(UTC).isoformat(),
        status="failed",
    )
    ledger = args.lock.parent / "e2-preflight-budget-20261214-sessions"
    try:
        with (
            pf.gpu_lock(args.lock, "#12 gpu diagnosis"),
            ap.limited_cast_warning(),
            pf.budget_session(
                Path.cwd(),
                "e2-gpu-diagnosis",
                pf.LIMITS["maximum_preflight_seconds"],
                ledger_directory=ledger,
            ) as budget_check,
        ):

            def guard(*_):
                budget_check()
                if time.monotonic() - started > CEILING_SECONDS:
                    raise RuntimeError("diagnosis ceiling reached")
                peak = span_memory.peak_bytes(span_memory.snapshot())
                ap.check_resources(pf.LIMITS, 0, peak)
                pf.require_zero_swap(ap.host_resources())

            def measure(model, name, quantized):
                handle = model.register_forward_hook(guard)
                try:
                    diagnose(model, plan, record.setdefault(name, {}), quantized=quantized)
                finally:
                    handle.remove()

            model, _ = pf.load_gpu_model(plan["model"], plan["seed"])
            measure(model, "int8", True)
            record["int8_seconds"] = time.monotonic() - started
            del model
            span_memory.gc.collect()
            torch.cuda.empty_cache()
            model = load_unquantized(args.control_model)
            record["unquantized_control_model"] = args.control_model
            measure(model, "unquantized", False)
            record["status"] = "completed"
    except Exception as exc:
        record.update(exception_type=type(exc).__name__, failure_message=str(exc))
        raise
    finally:
        record["elapsed_seconds"] = time.monotonic() - started
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x") as stream:
            json.dump(record, stream, indent=1, sort_keys=True)
    return args.output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--control-model", type=json.loads, required=True)
    parser.add_argument("--lock", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--approval")
    parser.add_argument("--execute-gpu-diagnosis", action="store_true")
    print(run(parser.parse_args()))


if __name__ == "__main__":
    main()

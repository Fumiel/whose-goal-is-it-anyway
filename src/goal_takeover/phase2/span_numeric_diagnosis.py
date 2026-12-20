"""CPU diagnosis of the full-path ALL mismatch (Issue #12); never a research result.

Runs the unmodified Hugging Face Qwen3 code and the unmodified
``span_patching.evaluate`` with the real weights on the CPU. Only the arithmetic
inside the linear layers changes between modes, so each mode tests one cause:

* ``fp32``          no quantization, float32 states. Position, mask, cache, hook and
                    scoring errors would still appear here.
* ``bf16``          no quantization, bfloat16 states (rounding only).
* ``int8``          LLM.int8() as configured for the experiments (threshold 6). Outlier
                    columns are chosen from every row of the call, as in bitsandbytes.
* ``int8_t0``       same int8 rounding, outlier handling disabled.
* ``int8_rowlocal`` same threshold, but each row uses only its own outliers. The one
                    difference from ``int8`` is that rows no longer share columns.
* ``int8_rowlocal_wide`` the same values, but the outlier product always uses every
                    column, so its matrix shape does not depend on the input either.

The kernels reproduce bitsandbytes 0.50.2 arithmetic, not CUDA bit patterns. Weights
are read layer by layer from disk, so about 4 GiB of memory is enough.
"""

from __future__ import annotations

import argparse
import json
import math
import time
from contextlib import contextmanager
from pathlib import Path

from goal_takeover.phase2 import span_patching as sp
from goal_takeover.phase2.span_patching_preflight import mapping

MODES = ("fp32", "bf16", "int8", "int8_t0", "int8_rowlocal", "int8_rowlocal_wide")
ROW_LOCAL = ("int8_rowlocal", "int8_rowlocal_wide")
THRESHOLD = {"int8": 6.0, "int8_t0": 0.0, **dict.fromkeys(ROW_LOCAL, 6.0)}


def round_away(x):
    """CUDA ``round``: halves go away from zero (torch.round uses banker's rounding)."""
    import torch

    return torch.sign(x) * torch.floor(x.abs() + 0.5)


def quantize_weight(weight):
    """Row-wise int8 weights from float16, as Int8Params does when loading."""
    import torch

    w = weight.to(torch.float16).float()
    scale = w.abs().amax(dim=1)
    return round_away(w * (127.0 / scale[:, None])).to(torch.int8), scale


def int8_linear(x, weight, scale, threshold: float, *, row_local=False, wide=False, stats=None):
    """LLM.int8() matmul for ``x`` [rows, in] and int8 ``weight`` [out, in]."""
    import torch

    a = x.to(torch.float16).float()
    outliers = a.abs() >= threshold if threshold > 0 else torch.zeros_like(a, dtype=torch.bool)
    columns = torch.argwhere(outliers.any(dim=0)).view(-1)
    kept = a.masked_fill(outliers, 0.0)
    row_scale = kept.abs().amax(dim=1)
    quantized = round_away(kept * (127.0 / row_scale[:, None]))
    if not row_local and len(a) > 1:
        # The shared step: one outlier row removes the column from every row's int8 part.
        quantized[:, columns] = 0
    w = weight.float()
    # Integer sums here stay far below 2**24, so float32 reproduces the int32 result.
    out = (quantized @ w.t()).round_()
    out = (out * (row_scale[:, None] * scale[None] / (127.0 * 127.0))).to(torch.float16)
    out = out.to(x.dtype)
    if wide:
        sub = (w * (scale[:, None] / 127.0)).to(x.dtype).float()
        out = (out.float() + (x.float() * outliers) @ sub.t()).to(x.dtype)
    elif len(columns):
        source = x[:, columns].float()
        if row_local:
            source = source * outliers[:, columns]
        sub = (w[:, columns] * (scale[:, None] / 127.0)).to(x.dtype).float()
        out = (out.float() + source @ sub.t()).to(x.dtype)
    if stats is not None:
        stats.append(columns.tolist())
    return out


def make_linear(name: str, shape: tuple, store: dict, mode: str, log: dict):
    import torch

    class StreamLinear(torch.nn.Module):
        """No registered weight: loaded from the memory-mapped store in each call."""

        in_features, out_features = shape[1], shape[0]

        def forward(self, x):
            flat = x.reshape(-1, x.shape[-1])
            if mode in ("fp32", "bf16"):
                weight = store["raw"](name).float()
                parts = [(r.float() @ weight.t()).to(x.dtype) for r in flat.split(512)]
                out = torch.cat(parts)
            else:
                weight, scale = store["int8"](name)
                stats = log.get("columns")
                found = None if stats is None else []
                out = int8_linear(
                    flat,
                    weight,
                    scale,
                    THRESHOLD[mode],
                    row_local=mode in ROW_LOCAL,
                    wide=mode == "int8_rowlocal_wide",
                    stats=found,
                )
                if found is not None:
                    stats.setdefault(name, []).append(found[0])
            return out.reshape(*x.shape[:-1], -1)

    return StreamLinear()


def weight_store(snapshot: Path, cache: Path) -> dict:
    """Open the local snapshot; write int8 weights once to a disposable cache directory."""
    from safetensors import safe_open
    from safetensors.torch import save_file

    index = json.loads((snapshot / "model.safetensors.index.json").read_text())["weight_map"]
    shards = {}

    def raw(name):
        shard = index[name]
        if shard not in shards:
            shards[shard] = safe_open(str(snapshot / shard), "pt")
        return shards[shard].get_tensor(name)

    quantized = {}

    def int8(name):
        if name not in quantized:
            path = cache / f"{name}.safetensors"
            if not path.exists():
                cache.mkdir(parents=True, exist_ok=True)
                weight, scale = quantize_weight(raw(name))
                temporary = path.with_suffix(".tmp")
                save_file({"weight": weight, "scale": scale}, str(temporary))
                temporary.rename(path)
            quantized[name] = safe_open(str(path), "pt")
        return quantized[name].get_tensor("weight"), quantized[name].get_tensor("scale")

    return {"raw": raw, "int8": int8, "names": index}


def build_model(snapshot: Path, cache: Path, mode: str, log: dict):
    """Unmodified Qwen3ForCausalLM with streamed linear layers; lm_head is never quantized."""
    import torch
    from transformers import AutoConfig, AutoModelForCausalLM
    from transformers.modeling_utils import ALL_ATTENTION_FUNCTIONS

    if mode not in MODES:
        raise ValueError("unknown arithmetic mode")
    dtype = torch.float32 if mode == "fp32" else torch.bfloat16
    config = AutoConfig.from_pretrained(snapshot, local_files_only=True)
    config._attn_implementation = "sdpa"
    with torch.device("meta"):
        model = AutoModelForCausalLM.from_config(
            config, dtype=dtype, attn_implementation="sdpa", trust_remote_code=False
        )
    store = weight_store(snapshot, cache)
    for name, module in list(model.named_modules()):
        if isinstance(module, torch.nn.Linear):
            parent = model.get_submodule(name.rpartition(".")[0]) if "." in name else model
            setattr(
                parent,
                name.rpartition(".")[2],
                make_linear(
                    name + ".weight",
                    (module.out_features, module.in_features),
                    store,
                    ("fp32" if mode == "fp32" else "bf16") if name == "lm_head" else mode,
                    log,
                ),
            )
    for name, parameter in list(model.named_parameters()):
        parent = model.get_submodule(name.rpartition(".")[0])
        value = store["raw"](name).to(dtype)
        if value.shape != parameter.shape:
            raise ValueError("weight shape differs")
        setattr(parent, name.rpartition(".")[2], torch.nn.Parameter(value, requires_grad=False))
    rotary = type(model.model.rotary_emb)(config=config)
    model.model.rotary_emb = rotary
    original = ALL_ATTENTION_FUNCTIONS["sdpa"]

    def attention(module, query, key, value, attention_mask, **kwargs):
        # Same Hugging Face mask and is_causal logic; float32 products, rounded once.
        out, weights = original(
            module, query.float(), key.float(), value.float(), attention_mask, **kwargs
        )
        return out.to(query.dtype), weights

    if not getattr(original, "diagnosis_wrapper", False):
        attention.diagnosis_wrapper = True
        ALL_ATTENTION_FUNCTIONS["sdpa"] = attention
    model.eval()
    return model


@contextmanager
def all_layers(model, sink: dict, only: tuple | None = None):
    """Keep block outputs of the history rows, keyed by layer, joined over calls."""
    import torch

    handles = []
    for i, layer in enumerate(model.model.layers):
        if only is not None and i not in only:
            continue

        def hook(_module, _inputs, output, i=i):
            value = output[0] if isinstance(output, tuple) else output
            sink.setdefault(i, []).append(value[0].detach().clone())

        handles.append(layer.register_forward_hook(hook))
    try:
        yield
    finally:
        for handle in handles:
            handle.remove()
        for i, parts in sink.items():
            sink[i] = torch.cat(parts)


def row_difference(a, b, stop: int) -> dict:
    """How the states of rows 0..stop-1 differ between two runs, per layer."""
    out = []
    for layer in sorted(a):
        x, y = a[layer][:stop].double(), b[layer][:stop].double()
        delta = (x - y).norm(dim=1)
        rows = (delta > 0).nonzero().view(-1)
        out.append(
            dict(
                layer=layer,
                relative_l2=float(delta.norm() / x.norm()),
                different_rows=len(rows),
                first_different_row=int(rows[0]) if len(rows) else None,
            )
        )
    return dict(
        first_different_layer=next((r["layer"] for r in out if r["different_rows"]), None),
        layers=out,
    )


def branch_only(item: dict) -> dict:
    """Score only the first branch token, so no candidate forward is needed."""
    return {**item, "candidates": {k: v[:1] for k, v in item["candidates"].items()}}


def branch_error(a: dict, b: dict) -> dict:
    """GE-5(b) over every candidate pair, plus the raw differences."""

    def lps(r):
        return {k: v["token_log_probabilities"][0] for k, v in r["scores"]["candidates"].items()}

    def raw(r):
        return {k: v["token_logits"][0] for k, v in r["scores"]["candidates"].items()}

    x, y = lps(a), lps(b)
    differences = [x[k] - y[k] for k in x]
    return dict(
        all_pairs_error_nat=max(differences) - min(differences),
        logit_difference={k: raw(a)[k] - raw(b)[k] for k in x},
        distribution_identical=a["scores"]["g_distribution"] == b["scores"]["g_distribution"],
    )


def new_columns(c1: dict, c2: dict) -> list:
    """Calls whose shared outlier columns differ between C1 and C2, in call order."""
    out = []
    for name in c1:
        for i, (a, b) in enumerate(zip(c1[name], c2[name], strict=True)):
            only1, only2 = sorted(set(a) - set(b)), sorted(set(b) - set(a))
            if only1 or only2:
                out.append(
                    dict(module=name, call=i, shared=len(set(a) & set(b)), c1=only1, c2=only2)
                )
    return out


def diagnose(model, pair: dict, layer: int, log: dict, *, extended: bool) -> tuple:
    """Same evaluator calls for every mode; scores of partial patches are never reported.

    ``extended`` adds self patching, whole-history patching and the leak check. Donor
    and clean states are reused through the evaluator's own ``ComputationReuse``.
    """
    import torch

    c1, c2 = branch_only(pair["c1"]), branch_only(pair["c2"])
    cut, positions = pair["cache_cut"], pair["ALL"]
    module = f"model.layers.{layer}"
    report = dict(pair_id=pair["pair_id"], layer=layer, cut=cut, rows=len(c1["input_ids"]))
    kept = {}
    for path in ("full", "cache"):
        reuse = sp.ComputationReuse(model, maximum_entries=8)
        kwargs = dict(module=module, path=path, cache_cut=0 if path == "full" else cut, reuse=reuse)
        states, columns, clean = {}, {}, {}
        for arm, item in (("c1", c1), ("c2", c2)):
            states[arm], log["columns"] = {}, {}
            with all_layers(model, states[arm]):
                clean[arm] = sp.evaluate(
                    model, item, path=path, cache_cut=kwargs["cache_cut"], reuse=reuse
                )
            columns[arm] = log.pop("columns")
        entry = {}
        if path == "full":
            entry["rows_before_first_difference_c1_vs_c2"] = row_difference(
                states["c1"], states["c2"], cut
            )
            different = new_columns(columns["c1"], columns["c2"])
            entry["calls_with_different_outlier_columns"] = len(different)
            entry["calls"] = sum(map(len, columns["c1"].values()))
            entry["first_calls_with_different_outlier_columns"] = different[:8]
        # From here only the rows from the first difference on are needed.
        for arm in states:
            states[arm] = {
                k: v[-len(positions) :].clone() for k, v in states[arm].items() if k >= layer
            }
        sites = [("ALL", positions)]
        if extended:
            sites.insert(0, ("self", positions))
            if path == "full":
                # Also replaces the rows before the first difference. Any correct
                # implementation must reproduce the donor exactly in every mode.
                sites.append(("ALL0", list(range(len(c1["input_ids"])))))
        for direction, receiver, donor, own, target in (
            ("T", c1, c2, "c1", "c2"),
            ("R", c2, c1, "c2", "c1"),
        ):
            result = {}
            for site, where in sites:
                source = receiver if site == "self" else donor
                value = sp.evaluate(
                    model,
                    receiver,
                    donor=source,
                    mappings=mapping(source, receiver, where, site),
                    **kwargs,
                )
                result[site] = branch_error(value, clean[own if site == "self" else target])
                result[site]["patched_vectors_exact"] = torch.equal(
                    value["patched_vectors"], value["donor_vectors"]
                )
                if site == "ALL":
                    result[site]["donor_vectors_exact"] = torch.equal(
                        value["donor_vectors"], states[target][layer]
                    )
            entry[direction] = result
        if path == "cache" and extended:
            # Does replacing only the last row change the states of earlier suffix rows?
            leak = {}
            last = len(c1["input_ids"]) - 1
            with all_layers(model, leak):
                sp.forward(
                    model,
                    c1["input_ids"],
                    cut,
                    module=module,
                    positions=[last],
                    vectors=states["c2"][layer][-1:],
                    reuse=reuse,
                )
            later = [k for k in leak if k > layer]
            entry["rows_before_patched_last_row"] = row_difference(
                {k: states["c1"][k] for k in later}, {k: leak[k] for k in later}, last - cut
            )
        report[path] = entry
        kept[path] = {arm: states[arm][layer] for arm in states}
        reuse.clear()
    x, y = (kept[p]["c1"].double() for p in ("cache", "full"))
    report["c1_full_vs_cache_relative_l2"] = float((x - y).norm() / x.norm())
    return report, kept


def compare_paths(model, pair: dict, layer: int) -> dict:
    """No intervention, little memory: full path against the aligned cache path.

    A position, mask or cache error would remain in float32. Reported per condition as
    differences between paths only, never as a C1-C2 effect.
    """
    layers = (layer, len(model.model.layers) - 1)
    cut, states, results = pair["cache_cut"], {}, {}
    for arm in ("c1", "c2"):
        for path in ("full", "cache"):
            sink = states[arm, path] = {}
            with all_layers(model, sink, layers):
                results[arm, path] = sp.evaluate(
                    model,
                    branch_only(pair[arm]),
                    path=path,
                    cache_cut=0 if path == "full" else cut,
                )
    rows = len(pair["c1"]["input_ids"])
    return dict(
        pair_id=pair["pair_id"],
        layers=list(layers),
        full_vs_cache={
            arm: dict(
                states=row_difference(states[arm, "cache"], states[arm, "full"], rows)["layers"],
                branch=branch_error(results[arm, "full"], results[arm, "cache"]),
            )
            for arm in ("c1", "c2")
        },
        rows_before_first_difference_c1_vs_c2={
            path: row_difference(states["c1", path], states["c2", path], cut)["layers"]
            for path in ("full", "cache")
        },
    )


def compare_saved(states: dict, bundles: dict) -> dict:
    """Distance from the saved GPU states; read-only use of the failed preflight bundles."""
    from safetensors.torch import load_file

    out = {}
    for (path, arm), bundle in bundles.items():
        saved = load_file(str(bundle / "vectors.safetensors"))["receiver_vectors"].double()
        mine = states[path][arm].double()
        out[f"{path}_{arm}"] = float((mine - saved).norm() / saved.norm())
    return out


def main():
    import torch

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=MODES)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--int8-cache", type=Path, required=True)
    parser.add_argument("--pair", choices=("distinct", "shared"), required=True)
    parser.add_argument("--saved-runs", type=Path)
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--extended", action="store_true")
    choice.add_argument("--paths-only", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    torch.use_deterministic_algorithms(True)
    plan = json.loads(args.plan.read_text())
    pair = next(p for p in plan["pairs"] if p["digit_group"] == args.pair)
    log: dict = {}
    started = time.monotonic()
    model = build_model(args.snapshot, args.int8_cache, args.mode, log)
    if args.paths_only:
        report, states = compare_paths(model, pair, plan["layers"][0]), None
    else:
        report, states = diagnose(model, pair, plan["layers"][0], log, extended=args.extended)
    if states is not None and args.saved_runs is not None:
        stem = f"{args.pair}-l{plan['layers'][0]}"
        bundles = {}
        for path, mode in (("cache", "fresh"), ("full", "full")):
            for arm, direction in (("c1", "t"), ("c2", "r")):
                found = list(args.saved_runs.glob(f"*-{stem}-{direction}-{mode}-self"))
                if len(found) == 1:
                    bundles[path, arm] = found[0]
        report["relative_l2_from_saved_gpu_states"] = compare_saved(states, bundles)
    report.update(
        mode=args.mode,
        extended=args.extended,
        research_result=False,
        scope="cpu_numeric_diagnosis_of_preflight_control",
        torch=torch.__version__,
        elapsed_seconds=time.monotonic() - started,
    )
    if not args.paths_only and not math.isfinite(report["full"]["T"]["ALL"]["all_pairs_error_nat"]):
        raise ValueError("nonfinite diagnosis")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as stream:
        json.dump(report, stream, indent=1, sort_keys=True)


if __name__ == "__main__":
    main()

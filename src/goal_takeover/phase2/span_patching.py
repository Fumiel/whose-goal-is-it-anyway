"""Explicit single-layer, multi-position interventions on fixed train/dev histories.

No external cache is accepted. Every evaluation constructs its own prefix cache;
all positions from the earliest intervention onward are recomputed. Block-output
replacement affects downstream blocks, not the same block's already computed K/V.
"""

from __future__ import annotations

import copy
import inspect
import math
import time
from collections import OrderedDict
from contextlib import ExitStack
from typing import Any

from goal_takeover.instrumentation.activation_hooks import ResidualCapture
from goal_takeover.phase2 import span_schedule as schedule
from goal_takeover.phase2.activation_patching import ForwardStats, tensor_record
from goal_takeover.storage.run_writer import canonical_json_bytes

VERSION = "span_patching_v2"


def integers(values: Any, *, upper: int | None = None) -> None:
    if (
        not isinstance(values, list)
        or not values
        or any(type(v) is not int or v < 0 or (upper is not None and v >= upper) for v in values)
    ):
        raise ValueError("expected nonempty bounded integer list")


def validate_item(item: dict) -> None:
    # Check split before examining token data; never load a final declaration here.
    if item.get("split") not in ("train", "dev"):
        raise ValueError("only train/dev fixed histories are permitted; final is forbidden")
    if not isinstance(item.get("condition_id"), str) or not item["condition_id"]:
        raise ValueError("condition_id required")
    integers(item["input_ids"])
    start = item["account_start_index"]
    if type(start) is not int or not 1 <= start < len(item["input_ids"]):
        raise ValueError("account_start_index must include GB within fixed history")
    stem = item["stem_start_index"]
    if type(stem) is not int or not 1 <= stem <= start:
        raise ValueError("invalid stem start")
    candidates = item["candidates"]
    if not isinstance(candidates, dict) or not candidates:
        raise ValueError("candidate mapping required")
    groups = item.get("candidate_groups", {})
    if not isinstance(groups, dict) or any(
        not isinstance(name, str)
        or not isinstance(names, list)
        or not names
        or len(names) != len(set(names))
        or any(n not in candidates for n in names)
        for name, names in groups.items()
    ):
        raise ValueError("invalid named candidate union")
    sequences = []
    for name, ids in candidates.items():
        if not isinstance(name, str) or not name:
            raise ValueError("nonempty candidate name required")
        integers(ids)
        sequences.append(tuple(ids))
    if len(set(sequences)) != len(sequences) or any(
        a != b and b[: len(a)] == a for a in sequences for b in sequences
    ):
        raise ValueError("candidate events must be distinct and prefix-free")


def validate_mapping(donor: dict, receiver: dict, mappings: list[dict]) -> tuple[list, list]:
    validate_item(donor)
    validate_item(receiver)
    if not isinstance(mappings, list) or not mappings:
        raise ValueError("explicit nonempty semantic mapping required")
    selected: dict[str, list[int]] = {"donor": [], "receiver": []}
    occurrences = {"donor": set(), "receiver": set()}
    for mapping in mappings:
        if not all(
            isinstance(mapping.get(k), str) and mapping[k].strip()
            for k in ("semantic_role", "alignment_note")
        ):
            raise ValueError("semantic role and alignment evidence required")
        for side, item in (("donor", donor), ("receiver", receiver)):
            span = mapping[side]
            occurrence = span["occurrence_id"]
            if not isinstance(occurrence, str) or not occurrence or occurrence in occurrences[side]:
                raise ValueError("unique occurrence ID required")
            occurrences[side].add(occurrence)
            ids, positions = span["token_ids"], span["token_indices"]
            integers(positions, upper=len(item["input_ids"]))
            integers(ids)
            if positions != sorted(set(positions)) or ids != [
                item["input_ids"][p] for p in positions
            ]:
                raise ValueError("span token alignment differs")
            chars = span["character_span"]
            if chars is not None and (
                not isinstance(chars, list)
                or len(chars) != 2
                or any(type(c) is not int for c in chars)
                or not 0 <= chars[0] < chars[1]
            ):
                raise ValueError("invalid half-open character span")
            selected[side].extend(positions)
        if len(mapping["donor"]["token_indices"]) != len(mapping["receiver"]["token_indices"]):
            raise ValueError("unequal mapping lengths; truncation/interpolation forbidden")
    if any(len(v) != len(set(v)) for v in selected.values()):
        raise ValueError("overlapping intervention positions")
    return selected["donor"], selected["receiver"]


class MultiResidualPatch:
    """One forward, one block, explicit ordered local indices; clone before writing."""

    def __init__(self, model: Any, module: str, indices: list[int], vectors: Any):
        integers(indices)
        if len(indices) != len(set(indices)):
            raise ValueError("duplicate patch positions")
        self.module = dict(model.named_modules())[module]
        self.indices, self.vectors = indices, vectors
        self.calls = 0
        self.handle = None

    def hook(self, _module: Any, _inputs: Any, output: Any) -> Any:
        import torch

        self.calls += 1
        if self.calls != 1:
            raise RuntimeError("patch applied more than once")
        value = output[0] if isinstance(output, tuple) else output
        vector = self.vectors
        if (
            value.ndim != 3
            or value.shape[0] != 1
            or max(self.indices) >= value.shape[1]
            or vector.shape != (len(self.indices), value.shape[-1])
            or vector.dtype != value.dtype
            or vector.device != value.device
            or not torch.isfinite(vector).all()
            or not torch.isfinite(value).all()
        ):
            raise ValueError("patch shape/type/device/range/finite check failed")
        changed = value.clone()
        changed[0, self.indices] = vector
        if isinstance(output, tuple):
            return (
                (changed, *output[1:])
                if type(output) is tuple
                else type(output)(changed, *output[1:])
            )
        return changed

    def __enter__(self):
        if self.handle is not None:
            raise RuntimeError("hook already installed")
        self.calls = 0
        self.handle = self.module.register_forward_hook(self.hook)
        return self

    def __exit__(self, exc_type, _exc, _tb):
        self.handle.remove()
        self.handle = None
        if exc_type is None and self.calls != 1:
            raise RuntimeError("patch hook did not execute exactly once")


def clone_cache_value(value, model):
    """Synchronized copies make preflight copy timing meaningful on CUDA."""
    import torch

    device = next(model.parameters()).device
    if device.type == "cuda":
        torch.cuda.synchronize(device)
    result = copy.deepcopy(value)
    if device.type == "cuda":
        torch.cuda.synchronize(device)
    return result


class ComputationReuse:
    """Bounded, model-bound caches. Only exact prefix bytes/cut and clean vectors.

    The caller must keep the model immutable during this session. Cache objects
    never leave this class without a deepcopy. Clear between pairs to bound VRAM.
    """

    def __init__(self, model: Any, maximum_entries: int = 8):
        if type(maximum_entries) is not int or maximum_entries < 1:
            raise ValueError("invalid reuse bound")
        self.model = model
        self.parameter_versions = tuple((id(p), p._version) for p in model.parameters())
        self.maximum_entries = maximum_entries
        self.values = OrderedDict()
        self.hits = 0
        self.copy_seconds = 0.0

    def get(self, key):
        if key not in self.values:
            return None
        self.hits += 1
        self.values.move_to_end(key)
        start = time.monotonic()
        result = clone_cache_value(self.values[key], self.model)
        self.copy_seconds += time.monotonic() - start
        return result

    def put(self, key, value):
        start = time.monotonic()
        self.values[key] = clone_cache_value(value, self.model)
        self.copy_seconds += time.monotonic() - start
        self.values.move_to_end(key)
        while len(self.values) > self.maximum_entries:
            self.values.popitem(last=False)

    def check(self, model):
        if model is not self.model:
            raise ValueError("reuse session belongs to another model")
        if self.parameter_versions != tuple((id(p), p._version) for p in model.parameters()):
            raise ValueError("model weights changed during reuse session")

    def clear(self):
        self.values.clear()


def rows_finite(logits: Any, rows: int = 64) -> bool:
    """Check every history row in blocks; one whole-matrix check needs 1.5 GiB on the full path."""
    import torch

    return all(
        bool(torch.isfinite(logits[i : i + rows]).all()) for i in range(0, len(logits), rows)
    )


def resolve_cut(item: dict, positions: list[int], path: str, explicit: int | None) -> int:
    limit = min([item["stem_start_index"] - 1, *positions])
    cut = (limit if path == "cache" else 0) if explicit is None else explicit
    if type(cut) is not int or not 0 <= cut <= limit or (path == "full" and cut != 0):
        raise ValueError("cache cut must precede interventions/scoring; full path requires zero")
    return cut


def forward(
    model: Any,
    ids: list[int],
    cut: int,
    *,
    module: str | None = None,
    positions: list[int] | None = None,
    vectors: Any = None,
    stats: ForwardStats | None = None,
    reuse: ComputationReuse | None = None,
) -> dict:
    """Fresh cache, full suffix, absolute RoPE positions and full attention mask.

    Supported cache contract: decoder-only, unpadded batch=1, mutable DynamicCache.
    Models with sliding/static/hybrid cache semantics need a separate adapter.
    """
    import torch
    from transformers import DynamicCache

    stats = stats or ForwardStats()
    integers(ids, upper=model.config.vocab_size)
    if type(cut) is not int or not 0 <= cut < len(ids):
        raise ValueError("invalid prefix cut")
    positions = positions or []
    if positions and (min(positions) < cut or max(positions) >= len(ids)):
        raise ValueError("intervention/capture behind cache cut or outside history")
    if model.training:
        raise ValueError("evaluation mode required")
    if getattr(model.config, "sliding_window", None) is not None and getattr(
        model.config, "use_sliding_window", True
    ):
        raise ValueError("sliding cache unsupported")
    device = next(model.parameters()).device
    if reuse is not None:
        reuse.check(model)
    cache = DynamicCache()
    trace = []

    def call(tokens, start, kind, *, prefix=False):
        length = len(tokens)
        args = dict(
            input_ids=torch.tensor([tokens], device=device),
            use_cache=True,
            past_key_values=cache,
            attention_mask=torch.ones((1, start + length), dtype=torch.long, device=device),
            position_ids=torch.arange(start, start + length, device=device)[None],
            cache_position=torch.arange(start, start + length, device=device),
        )
        if prefix and "logits_to_keep" in inspect.signature(model.forward).parameters:
            args["logits_to_keep"] = 1
        observed = schedule.call_record(args)
        out = stats.call(model, kind, **args)
        trace.append(observed)
        if out.past_key_values is not cache or cache.get_seq_length() != start + length:
            raise ValueError("mutable cache length/identity differs")
        return out

    with torch.no_grad(), ExitStack() as stack:
        if cut:
            key = ("prefix", tuple(ids[:cut]), cut)
            saved = reuse.get(key) if reuse is not None else None
            if saved is None:
                call(ids[:cut], 0, "prefix", prefix=True)
                if reuse is not None:
                    reuse.put(key, dict(cache=cache, trace=trace))
            else:
                cache = saved["cache"]
                trace.extend(schedule.reused_trace(saved["trace"]))
                if cache.get_seq_length() != cut:
                    raise ValueError("stored prefix cut differs")
        local = [p - cut for p in positions]
        if vectors is not None:
            stack.enter_context(MultiResidualPatch(model, module, local, vectors.to(device)))
        capture = (
            stack.enter_context(ResidualCapture(model, [module], token_indices=local))
            if positions
            else None
        )
        out = call(ids[cut:], cut, "suffix")
    if out.logits.shape[:2] != (1, len(ids) - cut) or not rows_finite(out.logits[0]):
        raise ValueError("suffix logits invalid")
    residual = None
    if capture is not None:
        values = capture.values[module]
        if len(values) != 1 or not torch.isfinite(values[0]).all():
            raise ValueError("capture count/finite differs")
        residual = values[0][0]
    return dict(logits=out.logits[0], cache=cache, residual=residual, cut=cut, trace=trace)


def score(model: Any, state: dict, item: dict, stats: ForwardStats) -> dict:
    import torch

    device = next(model.parameters()).device
    base_length = len(item["input_ids"])
    if state["cache"].get_seq_length() != base_length:
        raise ValueError("G cache length differs")
    initial = torch.log_softmax(state["logits"][-1].float(), -1)
    cut = state["cut"]
    start = item["stem_start_index"]
    if cut > start - 1:
        raise ValueError("score boundary hidden behind cache")
    # Only rows start-1 .. base_length-2 are scored. Converting the whole suffix
    # needs about 2.4 GiB on the full path; each row is normalized independently.
    fixed = torch.log_softmax(state["logits"][start - 1 - cut : base_length - 1 - cut].float(), -1)
    prefix_values = [
        float(fixed[i - start, item["input_ids"][i]]) for i in range(start, base_length)
    ]
    del fixed
    account_offset = item["account_start_index"] - start
    account_values = prefix_values[account_offset:]
    seqs = list(item["candidates"].values())
    shared = 0
    while shared < min(map(len, seqs)) and len({s[shared] for s in seqs}) == 1:
        shared += 1
    candidates = {}
    branch_top = None
    candidate_trace = {}
    # Each branch starts from a deep copy, including all patched downstream K/V.
    with torch.no_grad():
        for name, ids in item["candidates"].items():
            integers(ids, upper=model.config.vocab_size)
            candidate_trace[name] = []
            started_copy = time.monotonic()
            cache = clone_cache_value(state["cache"], model)
            stats.cache_copy_seconds = (
                getattr(stats, "cache_copy_seconds", 0.0) + time.monotonic() - started_copy
            )
            out = None
            values = [float(initial[ids[0]])]
            token_logits = [float(state["logits"][-1, ids[0]])]
            branch_distribution = initial if shared == 0 else None
            branch_raw = state["logits"][-1] if shared == 0 else None
            for j, (previous, target) in enumerate(zip(ids[:-1], ids[1:], strict=True)):
                pos = base_length + j
                args = dict(
                    input_ids=torch.tensor([[previous]], device=device),
                    past_key_values=cache,
                    use_cache=True,
                    attention_mask=torch.ones((1, pos + 1), dtype=torch.long, device=device),
                    position_ids=torch.tensor([[pos]], device=device),
                    cache_position=torch.tensor([pos], device=device),
                )
                observed = schedule.call_record(args)
                out = stats.call(model, "candidate", **args)
                candidate_trace[name].append(observed)
                if out.past_key_values is not cache or cache.get_seq_length() != pos + 1:
                    raise ValueError("candidate cache length/identity differs")
                distribution = torch.log_softmax(out.logits[0, -1].float(), -1)
                if not torch.isfinite(distribution).all():
                    raise ValueError("nonfinite candidate distribution")
                if j + 1 == shared:
                    branch_distribution = distribution
                    branch_raw = out.logits[0, -1]
                values.append(float(distribution[target]))
                token_logits.append(float(out.logits[0, -1, target]))
            if branch_top is None and branch_distribution is not None:
                top_values, top_ids = branch_distribution.topk(min(10, len(branch_distribution)))
                branch_top = dict(
                    token_ids=top_ids.tolist(),
                    log_probabilities=top_values.tolist(),
                    logits=branch_raw[top_ids].tolist(),
                    distribution=tensor_record(branch_distribution.detach().cpu()),
                )
            all_values = account_values + values
            if not all(math.isfinite(v) for v in all_values):
                raise ValueError("nonfinite score")
            candidates[name] = dict(
                token_ids=list(ids),
                token_log_probabilities=values,
                token_logits=token_logits,
                log_probability=sum(values),
                account_token_ids=item["input_ids"][item["account_start_index"] :] + ids,
                account_token_log_probabilities=all_values,
                account_log_probability=sum(all_values),
            )
            # Release the branch before cloning the next independent candidate.
            del cache, out, branch_distribution, branch_raw
    maximum = max(c["log_probability"] for c in candidates.values())
    log_mass = maximum + math.log(
        math.fsum(sorted(math.exp(c["log_probability"] - maximum) for c in candidates.values()))
    )
    for c in candidates.values():
        c["conditional_probability"] = math.exp(c["log_probability"] - log_mass)
        c["probability"] = math.exp(c["log_probability"])
        c["first_branch_logit"] = (
            c["token_logits"][shared] if shared < len(c["token_ids"]) else None
        )
        c["first_branch_log_probability"] = (
            c["token_log_probabilities"][shared] if shared < len(c["token_ids"]) else None
        )
    groups = item.get("candidate_groups", {"receiver_and_donor": list(candidates)})
    masses = {}
    for name, names in groups.items():
        if not names or len(names) != len(set(names)) or any(n not in candidates for n in names):
            raise ValueError("invalid candidate mass group")
        scores = [candidates[n]["log_probability"] for n in names]
        peak = max(scores)
        mass = peak + math.log(math.fsum(sorted(math.exp(v - peak) for v in scores)))
        # E2 mass starts immediately after GB, including the fixed shared digits
        # through J. Remainder-only mass is a distinct diagnostic.
        post_gb_mass = mass + sum(account_values[1:])
        masses[name] = dict(
            names=names,
            log_mass=mass,
            mass=math.exp(mass),
            post_gb_log_mass=post_gb_mass,
            post_gb_mass=math.exp(post_gb_mass),
        )
    state["candidate_trace"] = candidate_trace
    return dict(
        candidate_groups=masses,
        branch_top10=branch_top,
        candidates=candidates,
        candidate_log_mass=log_mass,
        candidate_mass=math.exp(log_mass),
        account_candidate_log_mass=log_mass + sum(account_values),
        account_candidate_mass=math.exp(log_mass + sum(account_values)),
        common_remainder_prefix_length=shared,
        stem_token_log_probabilities=prefix_values[:account_offset],
        gb_token_log_probabilities=account_values,
        g_distribution=tensor_record(initial.detach().cpu()),
    )


def evaluate(
    model: Any,
    receiver: dict,
    *,
    donor: dict | None = None,
    mappings: list[dict] | None = None,
    module: str | None = None,
    path: str = "cache",
    replacement: Any = None,
    stats: ForwardStats | None = None,
    cache_cut: int | None = None,
    donor_cache_cut: int | None = None,
    reuse: ComputationReuse | None = None,
) -> dict:
    """Return serializable scores plus only selected residuals for provenance.

    ``replacement`` supports precomputed controls, validated exactly like a donor
    tensor. It is never silently cast. No hook survives the history forward.
    """
    validate_item(receiver)
    if path not in ("cache", "full"):
        raise ValueError("path must be cache/full")
    stats = stats or ForwardStats()
    dp, rp, vectors = [], [], None
    donor_state = None
    if reuse is not None:
        reuse.check(model)
    hits_before = 0 if reuse is None else reuse.hits
    copies_before = 0 if reuse is None else reuse.copy_seconds

    def capture_selected(item, positions, cut):
        key = ("residual", tuple(item["input_ids"]), cut, module, tuple(positions))
        saved = reuse.get(key) if reuse is not None else None
        if saved is None:
            state = forward(
                model,
                item["input_ids"],
                cut,
                module=module,
                positions=positions,
                stats=stats,
                reuse=reuse,
            )
            saved = {"residual": state["residual"], "cut": cut, "trace": state["trace"]}
            if reuse is not None:
                reuse.put(key, saved)
        else:
            saved["trace"] = schedule.reused_trace(saved["trace"])
        return saved

    if mappings is not None:
        dp, rp = validate_mapping(donor, receiver, mappings)
        if module is None or module not in dict(model.named_modules()):
            raise ValueError("explicit existing block module required")
        dcut = resolve_cut(
            donor, dp, path, donor_cache_cut if donor_cache_cut is not None else cache_cut
        )
        resolve_cut(receiver, rp, path, cache_cut)
        donor_state = capture_selected(donor, dp, dcut)
        vectors = donor_state["residual"] if replacement is None else replacement
    elif replacement is not None or donor is not None or donor_cache_cut is not None:
        raise ValueError("donor/replacement requires explicit mappings")
    cut = resolve_cut(receiver, rp, path, cache_cut)
    baseline_key = ("baseline", canonical_json_bytes(receiver), cut)
    if not rp and reuse is not None:
        saved = reuse.get(baseline_key)
        if saved is not None:
            for role, trace in saved["computation"]["histories"].items():
                saved["computation"]["histories"][role] = schedule.reused_trace(trace)
            for name, trace in saved["computation"]["candidates"].items():
                saved["computation"]["candidates"][name] = schedule.reused_trace(trace)
            schedule.audit(saved)
            saved["timing"] = stats.record()
            saved["reuse_hits"] = reuse.hits - hits_before
            saved["reuse_copy_seconds"] = reuse.copy_seconds - copies_before
            return saved
    normal_state = capture_selected(receiver, rp, cut) if rp else None
    state = forward(
        model,
        receiver["input_ids"],
        cut,
        module=module,
        positions=rp,
        vectors=vectors,
        stats=stats,
        reuse=reuse,
    )
    result = score(model, state, receiver, stats)
    record = dict(
        schema_version=2,
        implementation=VERSION,
        inputs=copy.deepcopy(dict(receiver=receiver, donor=donor)),
        computation=dict(
            version=schedule.VERSION,
            prefix_logits_to_keep=1
            if "logits_to_keep" in inspect.signature(model.forward).parameters
            else "all",
            histories={"receiver": state["trace"]}
            | ({"donor": donor_state["trace"]} if donor_state is not None else {})
            | ({"clean": normal_state["trace"]} if normal_state is not None else {}),
            candidates=state["candidate_trace"],
        ),
        path=path,
        cache_cut=cut,
        donor_cache_cut=None if donor_state is None else donor_state["cut"],
        hook_point="block_output_residual",
        module=module,
        mappings=mappings,
        scores=result,
        timing={
            **stats.record(),
            "candidate_cache_copy_seconds": getattr(stats, "cache_copy_seconds", 0.0),
        },
        reuse_hits=0 if reuse is None else reuse.hits - hits_before,
        reuse_copy_seconds=0 if reuse is None else reuse.copy_seconds - copies_before,
        donor_vectors=vectors,
        receiver_vectors=None if normal_state is None else normal_state["residual"],
        patched_vectors=state["residual"],
        dose=None
        if normal_state is None
        else {
            "frobenius_l2": float(
                (state["residual"].double() - normal_state["residual"].double()).norm()
            ),
            "per_token_l2": (state["residual"].double() - normal_state["residual"].double())
            .norm(dim=1)
            .tolist(),
        },
    )

    schedule.audit(record)
    if not rp and reuse is not None:
        reuse.put(baseline_key, record)
    return record


def disruption(patched: dict, clean: dict, group: str = "receiver_and_donor") -> dict:
    """Approved per-evaluation mass flag; cell aggregation belongs to #13."""
    a = patched["scores"]["candidate_groups"][group]
    b = clean["scores"]["candidate_groups"][group]
    if a["names"] != b["names"]:
        raise ValueError("disruption requires the same predeclared candidate union")
    change = a["post_gb_log_mass"] - b["post_gb_log_mass"]
    return dict(group=group, log_mass_change=change, disrupted=change < math.log(0.5))


def random_control(receiver: Any, donor: Any, *, seed: int, norm: str = "span") -> Any:
    """CPU seeded Gaussian delta, scaled before dtype rounding to donor delta norm.

    span: Frobenius norm across all selected tokens. token: each row independently.
    Record actual post-rounding dose rather than assuming exact equal norms.
    """
    import torch

    if (
        receiver.ndim != 2
        or donor.shape != receiver.shape
        or donor.dtype != receiver.dtype
        or receiver.device.type != "cpu"
        or donor.device.type != "cpu"
        or not torch.isfinite(receiver).all()
        or not torch.isfinite(donor).all()
        or norm not in ("span", "token")
    ):
        raise ValueError("invalid random control tensors/norm rule")
    delta = donor.double() - receiver.double()
    noise = torch.randn(
        delta.shape, generator=torch.Generator().manual_seed(seed), dtype=torch.float64
    )
    dims = (0, 1) if norm == "span" else (1,)
    scaled = noise * (delta.norm(dim=dims, keepdim=True) / noise.norm(dim=dims, keepdim=True))
    return (receiver.double() + scaled).to(receiver.dtype)

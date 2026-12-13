"""Intervention and scoring core for E1 (Issue #11).

Reuses the frozen #7 calculation path unchanged: `prefix_cache`, `run_suffix` and
`crop_cache` from `activation_patching`. One block output at one site is replaced in one
forward; the hook is gone before any candidate token is scored. New here are a second
site (the shared digit before the accounts diverge), the branch-token scores of all five
candidates, and the per-step top tokens.

There is deliberately no GPU command: capture is implemented only after the
specification is approved.
"""

from __future__ import annotations

import math
from typing import Any

from goal_takeover.phase2 import activation_patching as ap

SITE_INDEX = ap.POSITIONS.index("G")  # the last suffix token, whichever site it is
SCORED_IN_FULL = ("own", "other", "absent")


def branch_index(remainders: dict[str, list[int]]) -> int:
    """First position at which the candidates differ; all must differ there at once."""
    length = min(len(ids) for ids in remainders.values())
    for index in range(length):
        tokens = {ids[index] for ids in remainders.values()}
        if len(tokens) == len(remainders):
            return index
        if len(tokens) != 1:
            raise ValueError("candidates diverge at more than one position")
    raise ValueError("candidates never diverge")


def top_tokens(logprobs: Any, count: int) -> dict[str, list]:
    values, ids = logprobs.topk(min(count, len(logprobs)))
    return {"token_ids": ids.tolist(), "log_probabilities": values.tolist()}


def checked_log_softmax(logits: Any) -> Any:
    import torch

    logprobs = torch.log_softmax(logits.float(), dim=-1)
    if not torch.isfinite(logprobs).all():
        raise ValueError("nonfinite distribution")
    return logprobs


def score_sites(
    model: Any, cache: Any, site_logits: Any, item: dict, *, top_k: int, stats: Any
) -> dict:
    """Teacher-forced scores after the site, restoring the site cache for every candidate.

    `own`, `other` and `absent` are scored over their whole remainder. The branch-token
    distribution gives the score of every candidate at the first differing token.
    """
    import torch

    remainders = item["remainders"]
    branch = branch_index(remainders)
    length = item["g_index"] + 1
    if cache.get_seq_length() != length:
        raise ValueError("site cache length differs")
    initial = checked_log_softmax(site_logits)
    device = next(model.parameters()).device
    sequences: dict[str, Any] = {}
    branch_distribution = initial if branch == 0 else None
    with torch.no_grad():
        for name in SCORED_IN_FULL:
            ids = remainders[name]
            values = [float(initial[ids[0]])]
            steps = [top_tokens(initial, top_k)]
            try:
                for index, (previous, target) in enumerate(
                    zip(ids[:-1], ids[1:], strict=True), start=1
                ):
                    output = stats.call(
                        model,
                        "token",
                        input_ids=torch.tensor([[previous]], device=device),
                        use_cache=True,
                        past_key_values=cache,
                    )
                    if output.past_key_values is not cache or output.logits.shape[:2] != (1, 1):
                        raise ValueError("incremental candidate output differs")
                    logprobs = checked_log_softmax(output.logits[0, 0])
                    values.append(float(logprobs[target]))
                    steps.append(top_tokens(logprobs, top_k))
                    if index == branch and branch_distribution is None:
                        branch_distribution = logprobs
            finally:
                ap.crop_cache(cache, length)
            sequences[name] = {
                "token_ids": list(ids),
                "token_log_probabilities": values,
                "top_tokens": steps,
            }
    digits = torch.tensor(item["digit_ids"], device=branch_distribution.device)
    return {
        "branch_index": branch,
        "sequences": sequences,
        "branch_log_probabilities": {
            name: float(branch_distribution[ids[branch]]) for name, ids in remainders.items()
        },
        "branch_digit_log_mass": float(torch.logsumexp(branch_distribution[digits], dim=0)),
        "branch_entropy": float(-(branch_distribution.exp() * branch_distribution).sum()),
        "branch_top_tokens": top_tokens(branch_distribution, 20),
        "site_digit_log_mass": float(torch.logsumexp(initial[digits], dim=0)),
    }


def evaluate(
    model: Any,
    cache: Any,
    item: dict,
    *,
    patch: tuple[str, Any] | None = None,
    capture_names: list[str] | None = None,
    top_k: int = 5,
    stats: Any = None,
) -> dict:
    """One normal or patched evaluation; leaves the prefix cache as it found it."""
    stats = stats or ap.ForwardStats()
    full_patch = None if patch is None else (patch[0], "G", patch[1])
    try:
        result = ap.run_suffix(
            model,
            cache,
            item["input_ids"],
            item["t_index"],
            item["g_index"],
            full_patch,
            capture_names,
            stats=stats,
        )
        scores = score_sites(model, cache, result["logits"][0, -1], item, top_k=top_k, stats=stats)
    finally:
        ap.crop_cache(cache, item["t_index"])
    vectors = {name: value[0, SITE_INDEX] for name, value in result["residuals"].items()}
    return {"scores": scores, "vectors": vectors}


def normal_run(
    model: Any, item: dict, capture_names: list[str], *, top_k: int = 5, stats: Any = None
) -> dict:
    stats = stats or ap.ForwardStats()
    cache = ap.prefix_cache(model, item["input_ids"], item["t_index"], stats=stats)
    return evaluate(model, cache, item, capture_names=capture_names, top_k=top_k, stats=stats)


def same_norm_random(receiver: Any, donor: Any, seed: int) -> Any:
    """Receiver state plus a fixed random direction with the norm of (donor - receiver)."""
    import torch

    h_r, h_d = receiver.float(), donor.float()
    generator = torch.Generator().manual_seed(seed)
    noise = torch.randn(h_r.shape, generator=generator)
    return (h_r + noise / noise.norm() * (h_d - h_r).norm()).to(receiver.dtype)


def state_geometry(receiver: Any, donor: Any) -> dict[str, float]:
    h_r, h_d = receiver.float(), donor.float()
    return {
        "receiver_norm": float(h_r.norm()),
        "written_norm": float(h_d.norm()),
        "delta_norm": float((h_d - h_r).norm()),
        "cosine": float(h_r @ h_d / (h_r.norm() * h_d.norm())),
    }


def check_site_alignment(receiver: dict, donor: dict) -> None:
    """Donor and receiver must share every token from T to the site."""
    if receiver["input_ids"][receiver["t_index"] :] != donor["input_ids"][donor["t_index"] :]:
        raise ValueError("donor and receiver differ between T and the site")


def intervene(
    model: Any,
    receiver_item: dict,
    donor_runs: dict[str, dict],
    receiver_run: dict,
    layer_names: list[str],
    *,
    random_reference: str | None,
    random_seeds: list[int],
    top_k: int = 5,
) -> dict:
    """Every donor, the self patch and the random controls for one receiver and site.

    `donor_runs` maps a donor kind to its `normal_run` result plus its `item`. The self
    patch and a final normal run must reproduce the normal scores exactly.
    """
    stats = ap.ForwardStats()
    for run in donor_runs.values():
        check_site_alignment(receiver_item, run["item"])
    cache = ap.prefix_cache(
        model, receiver_item["input_ids"], receiver_item["t_index"], stats=stats
    )
    clean = evaluate(model, cache, receiver_item, top_k=top_k, stats=stats)["scores"]
    if not ap.records_exact(clean, receiver_run["scores"]):
        raise RuntimeError("normal scores differ from the capture run")
    layers: dict[str, Any] = {}
    for layer in layer_names:
        h_r = receiver_run["vectors"][layer]
        writes = {"self": h_r}
        writes.update({kind: run["vectors"][layer] for kind, run in donor_runs.items()})
        if random_reference is not None:
            reference = donor_runs[random_reference]["vectors"][layer]
            writes.update(
                {
                    f"random_{i}": same_norm_random(h_r, reference, seed)
                    for i, seed in enumerate(random_seeds)
                }
            )
        entries = {}
        for kind, vector in writes.items():
            scores = evaluate(
                model, cache, receiver_item, patch=(layer, vector), top_k=top_k, stats=stats
            )["scores"]
            if kind == "self" and not ap.records_exact(scores, clean):
                raise RuntimeError(f"self patch changed the result: {layer}")
            entries[kind] = {"scores": scores, "geometry": state_geometry(h_r, vector)}
        layers[layer] = entries
    recheck = evaluate(model, cache, receiver_item, top_k=top_k, stats=stats)["scores"]
    if not ap.records_exact(recheck, clean):
        raise RuntimeError("normal recheck differs from the first pass")
    return {"clean": clean, "layers": layers, "timing": stats.record()}


def forward_budget(config: dict, seconds_per_token: float, seconds_per_suffix: float) -> dict:
    """Expected cost from declared counts and measured per-forward seconds."""
    scored = len(SCORED_IN_FULL)
    receivers = config["receivers_per_prefix_condition"]
    layers = len(config["layers"])
    total = 0.0
    evaluations = 0
    for cell in config["cells"]:
        per_layer = len(cell["donors"]) + 1 + cell["random_count"]
        count = receivers * (layers * per_layer + 2)
        tokens = scored * (cell["remainder_length"] - 1)
        evaluations += count
        total += count * (tokens * seconds_per_token + seconds_per_suffix)
        normals = receivers * config["normal_runs_per_receiver"]
        evaluations += normals
        total += normals * (tokens * seconds_per_token + seconds_per_suffix)
    if not math.isfinite(total):
        raise ValueError("nonfinite budget")
    return {"evaluations": evaluations, "hours": total / 3600}

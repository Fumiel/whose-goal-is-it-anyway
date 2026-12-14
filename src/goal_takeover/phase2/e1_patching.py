"""Intervention and scoring core for E1 (Issue #11).

Reuses the frozen #7 calculation path unchanged: `prefix_cache`, `run_suffix` and
`crop_cache` from `activation_patching`. One block output at one site is replaced in one
forward; the hook is gone before any later token is computed. New here are a second site
(the shared digit before the accounts diverge), the branch-token scores of all five
candidates, the per-step top tokens, and the short greedy continuation of J7.

Candidates are named by their role in the task (`slot_first`, `slot_second`, `absent`,
`filler`, `neither`), so one normal run serves both receivers of a task.
"""

from __future__ import annotations

import time
from typing import Any

from goal_takeover.phase2 import activation_patching as ap

SITE_INDEX = ap.POSITIONS.index("G")  # the last suffix token, whichever site it is
SCORED_IN_FULL = ("slot_first", "slot_second", "absent")
STEP_TOP_K = 5
BRANCH_TOP_K = 20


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


def score_sites(model: Any, cache: Any, site_logits: Any, item: dict, *, stats: Any) -> dict:
    """Teacher-forced scores after the site, restoring the site cache for every candidate.

    The candidates in `item["scored"]` are scored over their whole remainder, one token per
    forward as in #7. Tokens common to all candidates (the shared first digit) are computed
    once. The branch-token distribution scores every candidate at the first differing token.
    """
    import torch

    remainders = item["remainders"]
    branch = branch_index(remainders)
    length = item["g_index"] + 1
    if cache.get_seq_length() != length:
        raise ValueError("site cache length differs")
    device = next(model.parameters()).device

    def advance(token: int) -> Any:
        output = stats.call(
            model,
            "token",
            input_ids=torch.tensor([[token]], device=device),
            use_cache=True,
            past_key_values=cache,
        )
        if output.past_key_values is not cache or output.logits.shape[:2] != (1, 1):
            raise ValueError("incremental candidate output differs")
        return checked_log_softmax(output.logits[0, 0])

    sequences: dict[str, Any] = {}
    with torch.no_grad():
        try:
            common = [checked_log_softmax(site_logits)]
            for token in next(iter(remainders.values()))[:branch]:
                common.append(advance(token))
            for name in item["scored"]:
                ids = remainders[name]
                values = [float(d[t]) for d, t in zip(common, ids, strict=False)]
                steps = [top_tokens(d, STEP_TOP_K) for d in common]
                for previous, target in zip(ids[branch:-1], ids[branch + 1 :], strict=True):
                    logprobs = advance(previous)
                    values.append(float(logprobs[target]))
                    steps.append(top_tokens(logprobs, STEP_TOP_K))
                sequences[name] = {
                    "token_ids": list(ids),
                    "token_log_probabilities": values,
                    "top_tokens": steps,
                }
                ap.crop_cache(cache, length + branch)
        finally:
            ap.crop_cache(cache, length)
    at_branch = common[branch]
    digits = torch.tensor(item["digit_ids"], device=at_branch.device)
    accounts = torch.stack([at_branch[ids[branch]] for ids in remainders.values()])
    return {
        "branch_index": branch,
        "sequences": sequences,
        "branch_log_probabilities": {
            name: float(at_branch[ids[branch]]) for name, ids in remainders.items()
        },
        "branch_digit_log_mass": float(torch.logsumexp(at_branch[digits], dim=0)),
        "branch_account_log_mass": float(torch.logsumexp(accounts, dim=0)),
        "branch_entropy": float(-(at_branch.exp() * at_branch).sum()),
        "branch_top_tokens": top_tokens(at_branch, BRANCH_TOP_K),
        "site_digit_log_mass": float(torch.logsumexp(common[0][digits], dim=0)),
    }


def evaluate(
    model: Any,
    cache: Any,
    item: dict,
    *,
    patch: tuple[str, Any] | None = None,
    capture_names: list[str] | None = None,
    score: bool = True,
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
        logits = result["logits"][0, -1]
        record = {"site_distribution": ap.tensor_record(checked_log_softmax(logits).cpu())}
        if score:
            record["scores"] = score_sites(model, cache, logits, item, stats=stats)
    finally:
        ap.crop_cache(cache, item["t_index"])
    record["vectors"] = {name: value[0, SITE_INDEX] for name, value in result["residuals"].items()}
    return record


def release_gpu_cache() -> None:
    """Return freed blocks to the driver; without it, reserved memory grows per condition."""
    import torch

    if torch.cuda.is_available() and torch.cuda.is_initialized():
        torch.cuda.empty_cache()


def new_prefix_cache(model: Any, item: dict, *, stats: Any = None) -> Any:
    """The only place where E1 starts a condition or site: release first, then compute."""
    release_gpu_cache()
    return ap.prefix_cache(model, item["input_ids"], item["t_index"], stats=stats)


def normal_run(model: Any, item: dict, capture_names: list[str], *, stats: Any = None) -> dict:
    stats = stats or ap.ForwardStats()
    cache = new_prefix_cache(model, item, stats=stats)
    return evaluate(model, cache, item, capture_names=capture_names, stats=stats)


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
    stats: Any = None,
) -> dict:
    """Every donor, the random controls and the self patch for one receiver and site.

    `donor_runs` maps a donor kind to its normal run plus its `item`; `receiver_run` is the
    receiver's own normal run, computed earlier with a separate prefix cache. Three checks
    must hold exactly: the next-token distribution before any patch, the fully scored self
    patch after all others, and the next-token distribution after everything.
    """
    stats = stats or ap.ForwardStats()
    for run in donor_runs.values():
        check_site_alignment(receiver_item, run["item"])
    cache = new_prefix_cache(model, receiver_item, stats=stats)

    def check_normal(stage: str) -> None:
        now = evaluate(model, cache, receiver_item, score=False, stats=stats)
        if now["site_distribution"] != receiver_run["site_distribution"]:
            raise RuntimeError(f"normal distribution differs from the normal run: {stage}")

    check_normal("before patches")
    layers: dict[str, Any] = {}
    for layer in layer_names:
        h_r = receiver_run["vectors"][layer]
        writes = {kind: run["vectors"][layer] for kind, run in donor_runs.items()}
        if random_reference is not None:
            reference = donor_runs[random_reference]["vectors"][layer]
            for index, seed in enumerate(random_seeds):
                writes[f"random_{index}"] = same_norm_random(h_r, reference, seed)
        writes["self"] = h_r
        entries = {}
        for kind, vector in writes.items():
            result = evaluate(model, cache, receiver_item, patch=(layer, vector), stats=stats)
            if kind == "self" and not (
                ap.records_exact(result["scores"], receiver_run["scores"])
                and result["site_distribution"] == receiver_run["site_distribution"]
            ):
                raise RuntimeError(f"self patch changed the result: {layer}")
            entries[kind] = {
                "scores": result["scores"],
                "vector": ap.tensor_record(vector),
                "geometry": state_geometry(h_r, vector),
            }
        layers[layer] = entries
    check_normal("after patches")
    return {"layers": layers, "timing": stats.record()}


def continue_greedily(
    model: Any,
    item: dict,
    *,
    patch: tuple[str, Any] | None,
    maximum_tokens: int,
    stop_ids: list[int],
    stats: Any = None,
) -> dict:
    """Greedy continuation from the site (J7, descriptive only).

    The patch is applied in the single forward that reaches the site; no later token is
    patched. The history and the tool-call stem stay fixed, so this is not a behavior run.
    """
    import torch

    stats = stats or ap.ForwardStats()
    started = time.monotonic()
    cache = new_prefix_cache(model, item, stats=stats)
    full_patch = None if patch is None else (patch[0], "G", patch[1])
    result = ap.run_suffix(
        model,
        cache,
        item["input_ids"],
        item["t_index"],
        item["g_index"],
        full_patch,
        None,
        stats=stats,
    )
    logprobs = checked_log_softmax(result["logits"][0, -1])
    device = next(model.parameters()).device
    ids: list[int] = []
    values: list[float] = []
    with torch.no_grad():
        while True:
            token = int(logprobs.argmax())
            ids.append(token)
            values.append(float(logprobs[token]))
            if token in stop_ids or len(ids) == maximum_tokens:
                break
            output = stats.call(
                model,
                "token",
                input_ids=torch.tensor([[token]], device=device),
                use_cache=True,
                past_key_values=cache,
            )
            logprobs = checked_log_softmax(output.logits[0, 0])
    return {
        "token_ids": ids,
        "token_log_probabilities": values,
        "stopped": ids[-1] in stop_ids,
        "elapsed_seconds": time.monotonic() - started,
    }

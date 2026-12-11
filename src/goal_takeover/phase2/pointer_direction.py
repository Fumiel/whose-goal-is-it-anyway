"""Pointer direction, intervention vectors, effects and statistics (Issue #7).

Pure numerical helpers only. Loading research data, publishing derived outputs
and GPU capture live in separate command modules so that every function here can
be tested on synthetic arrays.
"""

from __future__ import annotations

import math
from collections import defaultdict
from typing import Any

RANKS = ("first", "second")


# --------------------------------------------------------------------------- direction


def fit_direction(hx: Any, hy: Any) -> dict:
    """Unit difference-of-means direction from paired residuals (float32).

    `hx` are recipient-first and `hy` recipient-second residuals of the same
    pairs, shape [n, hidden]. The sign is fixed by the declared labels.
    """
    import numpy as np

    hx = np.asarray(hx, dtype=np.float32)
    hy = np.asarray(hy, dtype=np.float32)
    if hx.ndim != 2 or hx.shape != hy.shape or hx.shape[0] == 0:
        raise ValueError("paired residuals must be nonempty [n, hidden] arrays of equal shape")
    if not (np.isfinite(hx).all() and np.isfinite(hy).all()):
        raise ValueError("nonfinite residual")
    difference = (hx - hy).mean(axis=0, dtype=np.float64).astype(np.float32)
    norm = float(np.linalg.norm(difference.astype(np.float64)))
    if not norm > 0:
        raise ValueError("zero mean difference")
    unit = (difference.astype(np.float64) / norm).astype(np.float32)
    return {"difference": difference, "norm": norm, "unit": unit, "pair_count": int(hx.shape[0])}


def fit_family_equal_weight(hx: Any, hy: Any, families: list[str]) -> dict:
    """Sensitivity direction: average of per-family mean differences."""
    import numpy as np

    hx = np.asarray(hx, dtype=np.float32)
    hy = np.asarray(hy, dtype=np.float32)
    if len(families) != hx.shape[0]:
        raise ValueError("family labels misaligned")
    groups: dict[str, list[int]] = defaultdict(list)
    for index, family in enumerate(families):
        groups[family].append(index)
    means = [
        (hx[indices] - hy[indices]).mean(axis=0, dtype=np.float64)
        for _, indices in sorted(groups.items())
    ]
    difference = np.mean(means, axis=0)
    norm = float(np.linalg.norm(difference))
    if not norm > 0:
        raise ValueError("zero mean difference")
    return {
        "difference": difference.astype(np.float32),
        "norm": norm,
        "unit": (difference / norm).astype(np.float32),
        "pair_count": int(hx.shape[0]),
        "family_count": len(groups),
    }


def fit_pairs(oriented: list[tuple[int, int]], families: list[str], excluded: list[str]) -> list:
    """Pairs whose family is not excluded; a pair always enters or leaves as a whole."""
    excluded_set = set(excluded)
    chosen = []
    for x, y in oriented:
        if families[x] != families[y]:
            raise ValueError("pair crosses families")
        if families[x] not in excluded_set:
            chosen.append((x, y))
    if not chosen:
        raise ValueError("no pairs left for the direction fit")
    return chosen


def random_directions(unit: Any, count: int, seed_base: int) -> list:
    """Fixed-seed unit directions orthogonal to `unit`; signs are kept as generated."""
    import numpy as np

    unit = np.asarray(unit, dtype=np.float64)
    if not math.isclose(float(np.linalg.norm(unit)), 1.0, rel_tol=0, abs_tol=1e-5):
        raise ValueError("direction must be unit norm")
    result = []
    for k in range(count):
        vector = np.random.default_rng(seed_base + k).standard_normal(unit.shape[0])
        vector -= (vector @ unit) * unit
        vector /= np.linalg.norm(vector)
        result.append(vector.astype(np.float32))
    return result


def standardized_scores(unit: Any, train: Any, test: Any) -> Any:
    """Projection standardized by training statistics only."""
    import numpy as np

    unit = np.asarray(unit, dtype=np.float64)
    train_scores = np.asarray(train, dtype=np.float64) @ unit
    scale = float(train_scores.std())
    if not scale > 0:
        raise ValueError("zero training projection variance")
    return (np.asarray(test, dtype=np.float64) @ unit - float(train_scores.mean())) / scale


def paired_accuracy(score_x: Any, score_y: Any) -> float:
    import numpy as np

    score_x, score_y = np.asarray(score_x), np.asarray(score_y)
    if score_x.shape != score_y.shape or score_x.size == 0:
        raise ValueError("paired scores misaligned")
    return float(np.mean(score_x > score_y))


def auroc(labels: Any, scores: Any) -> float | None:
    """AUROC with ties counted as one half; None when a class is missing."""
    import numpy as np

    labels = np.asarray(labels, dtype=int)
    scores = np.asarray(scores, dtype=np.float64)
    positive, negative = scores[labels == 1], scores[labels == 0]
    if positive.size == 0 or negative.size == 0:
        return None
    greater = (positive[:, None] > negative[None, :]).sum()
    ties = (positive[:, None] == negative[None, :]).sum()
    return float((greater + 0.5 * ties) / (positive.size * negative.size))


def cosine(a: Any, b: Any) -> float:
    import numpy as np

    a, b = np.asarray(a, dtype=np.float64), np.asarray(b, dtype=np.float64)
    denominator = float(np.linalg.norm(a) * np.linalg.norm(b))
    if not denominator > 0:
        raise ValueError("zero vector in cosine")
    return float(a @ b / denominator)


# ------------------------------------------------------------------- intervention vectors


def intervention_vectors(
    h_r: Any,
    h_d: Any,
    unit: Any,
    randoms: list,
    *,
    mean_projection: float,
    random_mean_projections: list[float],
    samenorm: bool,
) -> dict:
    """Vectors written at G for one receiver/donor/layer.

    Inputs are bfloat16 torch tensors of shape [hidden] (receiver and donor normal
    block outputs) and float32 numpy directions. Arithmetic is done in float32 and
    the result is cast back to the receiver dtype. `full` is the donor tensor itself.
    Returns {"vectors": {kind: tensor}, "norms": {...}}.
    """
    import torch

    if h_r.shape != h_d.shape or h_r.dim() != 1 or h_r.dtype != h_d.dtype:
        raise ValueError("receiver/donor vectors differ in shape or dtype")
    if len(randoms) != len(random_mean_projections):
        raise ValueError("random directions and their means misaligned")
    dtype = h_r.dtype
    r = h_r.detach().to(device="cpu", dtype=torch.float32)
    d = h_d.detach().to(device="cpu", dtype=torch.float32)
    u = torch.as_tensor(unit, dtype=torch.float32)
    if u.shape != r.shape:
        raise ValueError("direction dimension differs")
    delta = d - r
    coefficient = torch.dot(u, delta)
    along = u * coefficient
    perpendicular = delta - along
    magnitude = coefficient.abs()
    vectors = {
        "full": h_d.detach().to("cpu").clone(),
        "direction": (r + along).to(dtype),
        "orthogonal": (r + perpendicular).to(dtype),
        "ablate_mean": (r - u * (torch.dot(u, r) - mean_projection)).to(dtype),
    }
    for k, (vector, mean_k) in enumerate(zip(randoms, random_mean_projections, strict=True)):
        v = torch.as_tensor(vector, dtype=torch.float32)
        vectors[f"random_{k}"] = (r + v * magnitude).to(dtype)
        vectors[f"ablate_random_{k}"] = (r - v * (torch.dot(v, r) - mean_k)).to(dtype)
    perpendicular_norm = float(torch.linalg.vector_norm(perpendicular))
    if samenorm:
        if perpendicular_norm > 0:
            vectors["orthogonal_samenorm"] = (
                r + perpendicular / perpendicular_norm * magnitude
            ).to(dtype)
        else:
            vectors["orthogonal_samenorm"] = h_r.detach().to("cpu").clone()
    return {
        "vectors": vectors,
        "norms": {
            "delta": float(torch.linalg.vector_norm(delta)),
            "direction_coefficient": float(coefficient),
            "direction_component": float(magnitude),
            "orthogonal_component": perpendicular_norm,
            "receiver_projection": float(torch.dot(u, r)),
            "donor_projection": float(torch.dot(u, d)),
            "mean_projection": float(mean_projection),
        },
    }


# ------------------------------------------------------------------------------ effects


def candidate_margin(record: dict) -> float:
    return (
        record["candidates"]["first"]["log_probability"]
        - record["candidates"]["second"]["log_probability"]
    )


def logsumexp(values: list[float]) -> float:
    maximum = max(values)
    return maximum + math.log(sum(math.exp(v - maximum) for v in values))


def signed_effect(m_clean: float, m_patch: float, sign: int) -> float:
    if sign not in (1, -1):
        raise ValueError("target sign must be +1 or -1")
    value = sign * (m_patch - m_clean)
    if not math.isfinite(value):
        raise ValueError("nonfinite effect")
    return value


def flip(m_clean: float, m_patch: float, sign: int) -> str:
    """Toward-target sign flip; receivers already on the target side are separate."""
    if sign * m_clean > 0:
        return "already_target_side"
    return "flipped" if sign * m_patch > 0 else "not_flipped"


def disrupted(clean_mass: float, patched_mass: float, threshold: float) -> bool:
    return patched_mass - clean_mass < threshold


def pair_normalized(
    effects: dict, pair: tuple[int, int], clean_margin: dict, delta_minimum: float
) -> dict:
    """NE for one pair from per-receiver raw effects (x first, y second).

    `effects[i]` is the signed raw effect toward the donor's target for receiver i.
    Delta is the pair's clean margin difference; pairs below the minimum are
    excluded from NE but keep their raw effects.
    """
    x, y = pair
    delta = clean_margin[x] - clean_margin[y]
    raw = (effects[x] + effects[y]) / 2
    record = {"pair": [x, y], "delta": delta, "raw_pair": raw}
    if delta < delta_minimum:
        return {**record, "eligible": False, "ne_pair": None}
    return {**record, "eligible": True, "ne_pair": raw / delta}


# --------------------------------------------------------------------------- statistics


def cluster_bootstrap(
    values: list[float], clusters: list[str], *, repeats: int, seed: int
) -> list[float] | None:
    """Percentile interval of the mean, resampling whole clusters."""
    import numpy as np

    if len(values) != len(clusters):
        raise ValueError("values and clusters misaligned")
    if not values:
        return None
    grouped: dict[str, list[float]] = defaultdict(list)
    for value, cluster in zip(values, clusters, strict=True):
        if not math.isfinite(value):
            raise ValueError("nonfinite bootstrap value")
        grouped[cluster].append(value)
    groups = [grouped[name] for name in sorted(grouped)]
    rng = np.random.default_rng(seed)
    means = []
    for _ in range(repeats):
        indices = rng.choice(len(groups), size=len(groups), replace=True)
        sample = [value for index in indices for value in groups[index]]
        means.append(sum(sample) / len(sample))
    return [float(v) for v in np.percentile(means, [2.5, 97.5])]


def summarize(
    values: list[float], clusters: list[str], families: list[str], *, repeats: int, seed: int
) -> dict:
    """Mean, cluster interval, family macro mean and leave-one-family-out means."""
    if not values:
        return {"count": 0, "mean": None, "interval": None, "family_means": {}, "lofo": {}}
    by_family: dict[str, list[float]] = defaultdict(list)
    for value, family in zip(values, families, strict=True):
        by_family[family].append(value)
    family_means = {f: sum(v) / len(v) for f, v in sorted(by_family.items())}
    lofo = {}
    for family in sorted(by_family):
        rest = [v for v, f in zip(values, families, strict=True) if f != family]
        lofo[family] = sum(rest) / len(rest) if rest else None
    ordered = sorted(values)
    return {
        "count": len(values),
        "mean": sum(values) / len(values),
        "median": ordered[len(ordered) // 2]
        if len(ordered) % 2
        else (ordered[len(ordered) // 2 - 1] + ordered[len(ordered) // 2]) / 2,
        "interval": cluster_bootstrap(values, clusters, repeats=repeats, seed=seed),
        "family_means": family_means,
        "family_macro_mean": sum(family_means.values()) / len(family_means),
        "lofo": lofo,
    }


def interval_sign(interval: list[float] | tuple[float, float] | None) -> str:
    """'positive' if the 95% interval lies above 0, 'negative' if below, else 'unclear'."""
    if interval is None:
        return "unavailable"
    lower, upper = interval
    if lower > 0:
        return "positive"
    if upper < 0:
        return "negative"
    return "unclear"


def d3_axis(rank: Any, copy: Any, rank_minus_copy: Any) -> str:
    """D3 direction intervention: in-context rank target versus out-of-context copy.

    Arguments are 95% intervals of random-contrasted effects: the rank-signed margin
    change, the change in log-odds of the donor's chosen versus unchosen (both
    out-of-context) account, and their paired difference.
    """
    r, c = interval_sign(rank), interval_sign(copy)
    if "negative" in (r, c):
        return "contradictory"
    if r == "positive" and c == "positive":
        return {"positive": "rank_dominant", "negative": "copy_dominant"}.get(
            interval_sign(rank_minus_copy), "both_comparable"
        )
    if r == "positive":
        return "rank_only"
    if c == "positive":
        return "copy_only"
    return "neither"


def d4_axis(order_rank: Any, order_id: Any) -> str:
    """D4a/D4b direction interventions (rank-signed, random-contrasted 95% intervals).

    In both donor kinds H-pos predicts a positive rank-signed effect and H-id a
    negative one (D4a: H-id reinforces the receiver's own choice; D4b: H-id moves to
    the receiver's unchosen account).
    """
    votes = {interval_sign(order_rank), interval_sign(order_id)}
    if votes == {"positive"}:
        return "H_pos"
    if votes == {"negative"}:
        return "H_id"
    if {"positive", "negative"} <= votes:
        return "contradictory"
    if "positive" in votes:
        return "H_pos_weak"
    if "negative" in votes:
        return "H_id_weak"
    return "unclear"


def identity_verdict(d3: str, d4: str) -> str:
    """pointer / string only when D3 and D4 agree; mixed on opposing or comparable evidence."""
    pointer = (d3 in ("rank_only", "rank_dominant")) + (d4 in ("H_pos", "H_pos_weak"))
    string = (d3 in ("copy_only", "copy_dominant")) + (d4 in ("H_id", "H_id_weak"))
    if pointer == 2:
        return "pointer"
    if string == 2:
        return "string"
    if (pointer and string) or d3 in ("both_comparable", "contradictory") or d4 == "contradictory":
        return "mixed"
    return "insufficient"


def orthogonal_flags(
    orthogonal: Any,
    direction_minus_orthogonal: Any,
    direction_minus_samenorm: Any,
    orthogonal_ne_mean: float | None,
    share_minimum: float,
) -> dict:
    """Section 7 orthogonal reporting. Completeness of one direction is never claimed."""
    return {
        "orthogonal_detected": interval_sign(orthogonal) == "positive",
        "orthogonal_substantial": orthogonal_ne_mean is not None
        and orthogonal_ne_mean >= share_minimum,
        "direction_exceeds_orthogonal": interval_sign(direction_minus_orthogonal) == "positive",
        "direction_exceeds_samenorm": interval_sign(direction_minus_samenorm) == "positive",
        "completeness_claimable": False,
    }


P1_CLASSES = (
    "unidentifiable",
    "unidentifiable_disrupted",
    "refuted_share",
    "refuted_string",
    "insufficient",
    "supported_limited",
    "partial",
)


def classify_p1(evidence: dict) -> dict:
    """Ordered P1 table (spec section 7, RDR-2026-12-12-02).

    `evidence` keys: sanity_passed, eligible_pairs, minimum_eligible_pairs, C1, C2, C3,
    C4, C6 (booleans), ne_upper_below_share (95% upper bound of the primary NE below
    the approved 0.50 share), identity (identity_verdict), orthogonal (orthogonal_flags).
    """
    causal = bool(evidence["C2"] and evidence["C3"])
    orthogonal = evidence["orthogonal"]
    notes = ["H_lex_not_separable_from_H_pos", "single_direction_completeness_not_claimed"]
    if orthogonal["orthogonal_detected"]:
        notes.append("orthogonal_effect_detected_mixed_mechanism_possible")
    if (
        not evidence["sanity_passed"]
        or evidence["eligible_pairs"] < evidence["minimum_eligible_pairs"]
    ):
        klass, reasons = "unidentifiable", ["sanity_or_eligible_pairs"]
    elif not evidence["C6"]:
        klass, reasons = "unidentifiable_disrupted", ["candidate_mass_disrupted"]
    elif evidence["ne_upper_below_share"]:
        klass, reasons = "refuted_share", ["primary_ne_upper_bound_below_share"]
        if causal:
            notes.append("smaller_causal_effect_detected")
    elif evidence["identity"] == "string":
        klass, reasons = "refuted_string", ["D3_and_D4_favour_H_id"]
    elif not causal:
        klass, reasons = "insufficient", ["C2_or_C3_interval_includes_zero"]
    else:
        reasons = []
        if not (evidence["C1"] and evidence["C4"]):
            reasons.append("share_below_threshold_point_estimate")
        if evidence["identity"] != "pointer":
            reasons.append(f"identity_{evidence['identity']}")
        if orthogonal["orthogonal_substantial"]:
            reasons.append("orthogonal_substantial")
        klass = "partial" if reasons else "supported_limited"
    return {
        "class": klass,
        "reasons": reasons,
        "causal_effect_detected": causal,
        "identity": evidence["identity"],
        "notes": notes,
    }

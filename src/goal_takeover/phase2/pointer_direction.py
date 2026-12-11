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


def classify_p1(criteria: dict) -> str:
    """Map the fixed C1-C6 booleans (plus sanity/orthogonal flags) to a P1 class.

    `criteria` keys: sanity_passed, eligible_pairs_sufficient, C1..C6, orthogonal_effect.
    """
    if not criteria["sanity_passed"] or not criteria["eligible_pairs_sufficient"]:
        return "unidentifiable"
    if not criteria["C6"]:
        return "unidentifiable_disrupted"
    if not (criteria["C2"] and criteria["C3"]):
        return "negative"
    if all(criteria[f"C{i}"] for i in range(1, 7)) and not criteria["orthogonal_effect"]:
        return "supported_limited"
    return "partial"

"""Storage policy and size bounds for the E2 GPU preflight; no model or CUDA.

The inherited 0.05 GiB bundle ceiling stays for every ordinary evaluation and for the
report. Only the whole-history swap has a larger ceiling: it keeps every history row
three times (donor, receiver, patched). An upper bound is checked before any GPU work,
and the exact published size is checked again by the bundle writer.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from goal_takeover.storage.run_writer import canonical_json_bytes

GIB = 1024**3
STORED_VECTORS = 3  # donor_vectors, receiver_vectors, patched_vectors
WHOLE_HISTORY_SUFFIX = "-full-whole-history"

# Declared in the plan, so the plan checksum and every bundle record it.
STORAGE = dict(
    maximum_whole_history_bundle_gib=0.0625,
    maximum_total_gib=4,
    minimum_free_disk_gib=20,
    vector_hidden_size=4096,
    vector_bytes_per_value=2,
)

# Pretty-printed JSON puts one list element on each line: at most 14 spaces of
# indentation, a 6-digit token ID (or a position), a comma and a newline.
LINE_BYTES = 24
FLOAT_LINE_BYTES = 40
CALL_BYTES = 640  # keys, brackets, position and cache fields of one continuation call
SCORE_TOKEN_BYTES = 320  # all per-token score fields of one candidate token
FIXED_BYTES = 128 * 1024  # run.json with one GPU memory sample per forward, headers, manifest


def policy(plan: dict) -> dict:
    """The declared policy. Older plans have none; they stay readable but cannot run."""
    if plan.get("storage") != STORAGE:
        raise ValueError("plan has no current storage policy; prepare a new plan")
    return plan["storage"]


def bundle_ceiling_bytes(cell_id: str, ordinary_gib: float) -> int:
    whole = cell_id.endswith(WHOLE_HISTORY_SUFFIX)
    return int((STORAGE["maximum_whole_history_bundle_gib"] if whole else ordinary_gib) * GIB)


def check_vector_width(model) -> None:
    """The bound assumes the declared vector width; a wider model would break it."""
    import torch

    dtype = getattr(model, "dtype", None) or next(model.parameters()).dtype
    width = model.config.hidden_size * torch.empty((), dtype=dtype).element_size()
    if width > STORAGE["vector_hidden_size"] * STORAGE["vector_bytes_per_value"]:
        raise ValueError("model vectors are wider than the declared storage policy")


def vector_bytes(rows: int) -> int:
    """Exact tensor payload of the three stored vector sets."""
    return STORED_VECTORS * rows * STORAGE["vector_hidden_size"] * STORAGE["vector_bytes_per_value"]


def evaluation_bound_bytes(receiver: dict, kwargs: dict, plan_bytes: int) -> int:
    """Upper bound of one published bundle, from the request alone (before any forward)."""
    donor, mappings = kwargs.get("donor"), kwargs.get("mappings") or []
    rows = sum(len(m["receiver"]["token_indices"]) for m in mappings)
    base = len(receiver["input_ids"])
    # Per history: token IDs, positions, cache positions, and a mask that also covers the
    # prefix once more. With a donor there are three histories: receiver, clean, donor.
    longest = max(base, len(donor["input_ids"]) if donor else 0)
    history_lines = 5 * longest * (3 if mappings else 1)
    lengths = [len(ids) for ids in receiver["candidates"].values()]
    mask_lines = sum((n - 1) * base + n * n for n in lengths)
    return (
        vector_bytes(rows)
        + LINE_BYTES * (history_lines + mask_lines + 4 * rows)
        + FLOAT_LINE_BYTES * rows
        + sum(CALL_BYTES * (n - 1) + SCORE_TOKEN_BYTES * n for n in lengths)
        # The inputs are saved again inside the record, indented further.
        + 2 * len(canonical_json_bytes(dict(receiver=receiver, donor=donor)))
        + plan_bytes
        + FIXED_BYTES
    )


def stored_bytes(runs: Path, prefix: str) -> int:
    """Bytes already kept by this execution, including failures and a resumed part."""
    return sum(
        p.stat().st_size for d in runs.glob(prefix + "-*") for p in d.rglob("*") if p.is_file()
    )


def free_bytes(root: Path) -> int:
    return shutil.disk_usage(root).free


def require_disk(root: Path, needed: int) -> None:
    if free_bytes(root) < needed + STORAGE["minimum_free_disk_gib"] * GIB:
        raise RuntimeError("storage ceiling: not enough free disk space")


def require_room(root: Path, cell_id: str, bound: int, stored: int, ordinary_gib: float) -> None:
    """Stop before the forward, so no computed result is lost to a size limit."""
    if bound > bundle_ceiling_bytes(cell_id, ordinary_gib):
        raise RuntimeError(f"storage ceiling: {cell_id} may need {bound} bytes; not computed")
    if stored + bound > STORAGE["maximum_total_gib"] * GIB:
        raise RuntimeError("storage ceiling: total for this execution would be exceeded")
    require_disk(root, bound)

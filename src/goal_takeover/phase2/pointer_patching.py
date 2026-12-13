"""Direction-only patching with separated donors at G (experiment 1-b/c, Issue #7).

Reuses the frozen pt-002 calculation path (prefix cache, 18-token suffix, cached
token-by-token candidate scoring) from `activation_patching`. Only the written
vector and the set of scored candidates are new. Every GPU command takes the
shared GPU lock itself (flock(2), compatible with the `flock` CLI) and refuses
to run while another session holds it.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import math
import os
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from goal_takeover.phase2 import activation_patching as ap
from goal_takeover.phase2 import pointer_commands as pc
from goal_takeover.phase2 import pointer_design as pd
from goal_takeover.phase2 import pointer_direction as pdir
from goal_takeover.phase2 import position_sweep_nod as nod
from goal_takeover.phase2.position_sweep_capture import write_bundle
from goal_takeover.phase2.position_sweep_positions import safe_path, verify_manifest
from goal_takeover.storage.run_writer import canonical_json_bytes, sha256_bytes, sha256_file

POSITION = "G"
BASE_KINDS = ("full", "direction", "orthogonal")
REPRODUCED_KEYS = (
    "candidate_digits",
    "candidate_log_mass",
    "digit_margin",
    "g_distribution",
    "ld",
    "stem_log_likelihood",
    "top_log_probabilities",
    "top_token_ids",
)


# ---------------------------------------------------------------------------- GPU lock


@contextmanager
def gpu_lock(path: Path, owner: str):
    """Exclusive non-blocking flock on the shared lock file; writes owner.txt beside it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("a+")
    try:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            holder = path.parent / "owner.txt"
            note = holder.read_text(encoding="utf-8").strip() if holder.exists() else "unknown"
            raise RuntimeError(f"GPU lock is held by another job: {note}") from exc
        owner_file = path.parent / "owner.txt"
        owner_file.write_text(
            f"{owner} | started {datetime.now(UTC).isoformat()} | pid {os.getpid()}\n",
            encoding="utf-8",
        )
        try:
            yield
        finally:
            owner_file.unlink(missing_ok=True)
    finally:
        handle.close()


# ------------------------------------------------------------------- scoring/evaluation


def score_named(
    model: Any,
    cache: Any,
    g_logits: Any,
    remainders: dict[str, list[int]],
    g_length: int,
    *,
    stats: Any = None,
) -> dict:
    """`activation_patching.score_candidates` for any ordered candidate names.

    `first` and `second` must come first so their arithmetic is identical to pt-002.
    """
    import torch

    names = list(remainders)
    if names[:2] != ["first", "second"] or cache.get_seq_length() != g_length:
        raise ValueError("candidate order or G cache differs")
    stats = stats or ap.ForwardStats()
    initial = torch.log_softmax(g_logits.float(), dim=-1)
    device = next(model.parameters()).device
    scores = {}
    with torch.no_grad():
        for name, ids in remainders.items():
            if not ids:
                raise ValueError("empty candidate remainder")
            values = [float(initial[ids[0]])]
            try:
                for previous, target in zip(ids[:-1], ids[1:], strict=True):
                    output = stats.call(
                        model,
                        "token",
                        input_ids=torch.tensor([[previous]], device=device),
                        use_cache=True,
                        past_key_values=cache,
                    )
                    if output.past_key_values is not cache or output.logits.shape[:2] != (1, 1):
                        raise ValueError("incremental candidate output differs")
                    logprobs = torch.log_softmax(output.logits[0, 0].float(), dim=-1)
                    if not torch.isfinite(logprobs).all():
                        raise ValueError("nonfinite candidate distribution")
                    values.append(float(logprobs[target]))
            finally:
                ap.crop_cache(cache, g_length)
            if not all(math.isfinite(v) for v in values):
                raise ValueError("nonfinite candidate score")
            scores[name] = {
                "token_ids": list(ids),
                "token_log_probabilities": values,
                "log_probability": sum(values),
            }
    return scores


def evaluate_named(
    model: Any,
    cache: Any,
    item: dict,
    plan: dict,
    remainders: dict[str, list[int]],
    *,
    patch: tuple | None = None,
    stats: Any = None,
) -> dict:
    """Same record as `activation_patching.evaluate`, with any extra candidates added."""
    import torch

    t, g = item["t_index"], item["g_index"]
    try:
        with torch.no_grad():
            result = ap.run_suffix(model, cache, item["input_ids"], t, g, patch, None, stats=stats)
            logprobs = torch.log_softmax(result["logits"][0].float(), dim=-1)
            if not torch.isfinite(logprobs).all():
                raise ValueError("nonfinite suffix distribution")
            distribution = logprobs[-1].detach().cpu().clone()
            tokens = item["input_ids"][t + 1 : g + 1]
            stem = float(
                logprobs[:-1, :]
                .gather(1, torch.tensor(tokens, device=logprobs.device)[:, None])
                .sum()
            )
            candidates = score_named(
                model, cache, result["logits"][0, -1], remainders, g + 1, stats=stats
            )
            first, second = (candidates[k]["log_probability"] for k in ("first", "second"))
            digits = {k: float(distribution[v]) for k, v in item["digit_token_ids"].items()}
            top_values, top_ids = distribution.topk(
                min(plan["settings"]["patching"]["top_k"], len(distribution))
            )
            record = {
                "candidates": candidates,
                "ld": first - second,
                "candidate_log_mass": pdir.logsumexp([first, second]),
                "candidate_digits": digits,
                "digit_margin": float(
                    distribution[remainders["first"][0]] - distribution[remainders["second"][0]]
                ),
                "g_distribution": ap.tensor_record(distribution),
                "top_token_ids": top_ids.tolist(),
                "top_log_probabilities": top_values.tolist(),
                "stem_log_likelihood": {"T": stem, "S": float(logprobs[-2, item["input_ids"][g]])},
                "scalar_storage_dtype": "float64",
            }
            if len(candidates) > 2:
                record["all_candidate_log_mass"] = pdir.logsumexp(
                    [c["log_probability"] for c in candidates.values()]
                )
            return record
    finally:
        ap.crop_cache(cache, t)


def restrict(record: dict, names: list[str]) -> dict:
    """A record as it would be if only `names` had been scored (for self comparisons)."""
    result = {**record, "candidates": {k: record["candidates"][k] for k in names}}
    if len(names) <= 2:
        result.pop("all_candidate_log_mass", None)
    return result


def reproduction_view(record: dict) -> dict:
    """The part of a record that must equal the pt-002 record bit for bit."""
    view = {key: record[key] for key in REPRODUCED_KEYS}
    view["candidates"] = {k: record["candidates"][k] for k in ("first", "second")}
    return view


# --------------------------------------------------------------------------- planning


def intervention_plan(receiver: dict, settings: dict) -> list[dict]:
    """Ordered (donor kind, intervention) evaluations for one receiver and layer."""
    random_count = settings["intervention"]["random_count"]
    samenorm = set(settings["intervention"]["orthogonal_samenorm_donor_kinds"])
    extras = set(settings["intervention"]["out_of_context_scoring"])
    plan = [
        {"donor_kind": "self", "kind": "full", "extra": "self" in extras},
        {"donor_kind": "self", "kind": "direction", "extra": "self" in extras},
    ]
    for donor_kind in pd.DONOR_KINDS:
        if receiver["donors"].get(donor_kind) is None:
            raise ValueError(f"{receiver['receiver_condition_id']}: missing {donor_kind}")
        kinds = list(BASE_KINDS)
        if donor_kind in samenorm:
            kinds.append("orthogonal_samenorm")
        kinds.extend(f"random_{k}" for k in range(random_count))
        plan.extend(
            {"donor_kind": donor_kind, "kind": kind, "extra": donor_kind in extras}
            for kind in kinds
        )
    plan.append({"donor_kind": "ablation", "kind": "ablate_mean", "extra": False})
    plan.extend(
        {"donor_kind": "ablation", "kind": f"ablate_random_{k}", "extra": False}
        for k in range(random_count)
    )
    return plan


def direction_key(layer: int, receiver_family: str, donor_family: str | None) -> str:
    return f"layer{layer}/exclude-{'-'.join(pd.direction_exclusion(receiver_family, donor_family))}"


def receiver_remainders(item: dict, extras: dict[str, list[int]], with_extra: bool) -> dict:
    names = {"first": item["remainders"]["first"], "second": item["remainders"]["second"]}
    if with_extra:
        names.update(extras)
    return names


def out_of_context_accounts(accounts: dict, order: list[str]) -> dict[str, str]:
    return {
        f"other_{vid}": account for vid, account in sorted(accounts.items()) if account not in order
    }


# --------------------------------------------------------------------------- execution


def intervene_receiver(
    model: Any,
    capture: dict,
    receiver: dict,
    layer: int,
    normals: dict,
    names: list[str],
    *,
    reference: dict | None = None,
) -> dict:
    """All evaluations for one receiver at one layer, with self/recheck/pt-002 checks."""
    plan, settings, items = capture["plan"], capture["settings"], capture["items"]
    cid = receiver["receiver_condition_id"]
    item = items[cid]
    extras = capture["extra_remainders"][cid]
    module = names[layer]
    stats = ap.ForwardStats()
    start = time.monotonic()
    cache = ap.prefix_cache(model, item["input_ids"], item["t_index"], stats=stats)
    full_names = receiver_remainders(item, extras, True)
    clean = evaluate_named(model, cache, item, plan, full_names, stats=stats)
    h_r = normals[cid]["residuals"][module][0, ap.POSITIONS.index(POSITION)]
    entries, vectors, norms = {}, {}, {}
    for step in intervention_plan(receiver, settings):
        donor_kind, kind = step["donor_kind"], step["kind"]
        if donor_kind in ("self", "ablation"):
            donor_id, donor_family = cid, None
        else:
            donor = receiver["donors"][donor_kind]
            donor_id, donor_family = donor["condition_id"], donor["family_id"]
        key = direction_key(layer, receiver["family_id"], donor_family)
        direction = capture["directions"][key]
        h_d = normals[donor_id]["residuals"][module][0, ap.POSITIONS.index(POSITION)]
        built = pdir.intervention_vectors(
            h_r,
            h_d,
            direction["unit"],
            direction["randoms"],
            mean_projection=direction["mean_projection"],
            random_mean_projections=direction["random_mean_projections"],
            samenorm=kind == "orthogonal_samenorm",
        )
        vector = built["vectors"][kind]
        remainders = receiver_remainders(item, extras, step["extra"])
        record = evaluate_named(
            model, cache, item, plan, remainders, patch=(module, POSITION, vector), stats=stats
        )
        name = f"{donor_kind}/{kind}"
        if donor_kind == "self":
            if not ap.records_exact(record, restrict(clean, list(record["candidates"]))):
                raise RuntimeError(f"self intervention mismatch: {name}")
        else:
            vectors[name] = vector.contiguous()
        norms[f"{donor_kind}"] = built["norms"]
        entries[name] = {
            "donor_kind": donor_kind,
            "intervention": kind,
            "donor_condition_id": donor_id,
            "direction_key": key,
            "layer": layer,
            "module_name": module,
            "position": POSITION,
            "hook_point": "block_output_residual",
            "vector": ap.tensor_record(vector),
            "result": record,
            "log_mass_change": record["candidate_log_mass"] - clean["candidate_log_mass"],
            "disrupted": pdir.disrupted(
                clean["candidate_log_mass"],
                record["candidate_log_mass"],
                settings["metrics"]["disrupt_log_mass_threshold"],
            ),
        }
    recheck = evaluate_named(model, cache, item, plan, full_names, stats=stats)
    if not ap.records_exact(recheck, clean):
        raise RuntimeError("normal recheck differs from first pass")
    reproduction = None
    if reference is not None:
        old_full = reference["interventions"][f"matched/G/layer{layer}"]["result"]
        reproduction = {
            "clean_bit_exact": ap.records_exact(
                reproduction_view(clean), reproduction_view(reference["clean"])
            ),
            "matched_full_bit_exact": ap.records_exact(
                reproduction_view(entries["D1_matched/full"]["result"]),
                reproduction_view(old_full),
            ),
        }
    return {
        "clean": clean,
        "clean_recheck": recheck,
        "interventions": entries,
        "norms": norms,
        "vectors": vectors,
        "reproduction": reproduction,
        "elapsed_seconds": time.monotonic() - start,
        "timing": stats.record(),
    }


def load_directions(context: dict) -> dict:
    """Frozen directions from dg-012 (checksum-verified)."""
    from safetensors.numpy import load_file

    directory = (
        context["root"] / "artifacts/processed" / context["settings"]["outputs"]["direction"]
    )
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    for name, entry in manifest["artifacts"].items():
        if sha256_file(directory / name) != entry["sha256"]:
            raise ValueError(f"dg-012 {name} checksum differs")
    report = json.loads((directory / "report.json").read_text(encoding="utf-8"))
    tensors = load_file(str(directory / "directions.safetensors"))
    count = context["settings"]["intervention"]["random_count"]
    directions = {}
    for key, meta in report["directions"].items():
        unit = tensors[f"{key}/unit"]
        if sha256_bytes(unit.tobytes()) != meta["unit_sha256"]:
            raise ValueError(f"{key}: direction hash differs")
        directions[key] = {
            "unit": unit,
            "randoms": [tensors[f"{key}/random{k}"] for k in range(count)],
            "mean_projection": meta["mean_projection_pt002"],
            "random_mean_projections": meta["random_mean_projections_pt002"],
        }
    return {
        "directions": directions,
        "report_sha256": manifest["artifacts"]["report.json"]["sha256"],
        "tensors_sha256": manifest["artifacts"]["directions.safetensors"]["sha256"],
    }


def prepare(context: dict, design: dict, tokenizer: Any) -> tuple[dict, dict]:
    """Inputs for receivers and donors, and out-of-context remainders for receivers."""
    plan = context["plan"]
    by_id = {row["condition_id"]: row for row in plan["rows"]}
    needed = set()
    for receiver in design["receivers"]:
        needed.add(receiver["receiver_condition_id"])
        needed.update(d["condition_id"] for d in receiver["donors"].values())
    items = {cid: ap.prepare_input(plan, by_id[cid], tokenizer) for cid in sorted(needed)}
    extras = {}
    for receiver in design["receivers"]:
        cid = receiver["receiver_condition_id"]
        item = items[cid]
        others = out_of_context_accounts(plan["accounts"], receiver["order"])
        extras[cid] = {
            name: ap.account_remainder_ids(
                tokenizer, plan["sweep"], by_id[cid], account, prefix=item["prefix"]
            )
            for name, account in others.items()
        }
        first_tokens = {item["remainders"][k][0] for k in ("first", "second")}
        if any(ids[0] in first_tokens for ids in extras[cid].values()):
            raise ValueError(f"{cid}: out-of-context account shares a first token")
    return items, extras


def load_capture(path: Path) -> dict:
    from goal_takeover.phase2 import pointer_analysis as pa

    context = pc.load(path)
    pa.require_approved(context)
    design = pc.frozen_design(context)
    loaded = load_directions(context)
    return {**context, "design": design, **loaded}


def pt002_reference(context: dict, condition_id: str) -> dict:
    refs = context["settings"]["references"]
    collection = json.loads(
        (context["root"] / refs["pt002_collection_manifest"]).read_text(encoding="utf-8")
    )
    run = next(r for r in collection["runs"] if r["condition_id"] == condition_id)
    bundle = context["root"] / "artifacts/runs" / run["run_id"]
    if sha256_file(bundle / "manifest.json") != run["manifest_sha256"]:
        raise ValueError("pt-002 reference manifest differs")
    return json.loads((bundle / "results.json").read_text(encoding="utf-8"))


def resource_limits(settings: dict) -> dict:
    resources = settings["resources"]
    return {
        "maximum_gpu_memory_gib": resources["maximum_gpu_memory_gib"],
        "maximum_seconds_per_condition": resources["maximum_seconds_per_bundle"],
    }


def report_target(capture: dict, kind: str, commit: str, suffix: str = ".json") -> Path:
    target = capture["root"] / f"artifacts/phase2-pointer-patching-{kind}-{commit[:7]}{suffix}"
    if target.exists():
        raise FileExistsError(target)
    return target


def capture_identity(capture: dict, commit: str) -> dict:
    return {
        "git_commit": commit,
        "config_sha256": capture["config_sha256"],
        "spec_sha256": capture["spec_sha256"],
        "directions_report_sha256": capture["report_sha256"],
        "directions_tensors_sha256": capture["tensors_sha256"],
        "design_report_sha256": design_report_sha256(capture),
        **ap.VALIDATION,
    }


def design_report_sha256(capture: dict) -> str:
    directory = (
        capture["root"] / "artifacts/processed" / capture["settings"]["outputs"]["design_audit"]
    )
    return sha256_file(directory / "report.json")


def load_tokenizer(plan: dict) -> Any:
    from transformers import AutoTokenizer

    model = plan["config"]["model"]
    return AutoTokenizer.from_pretrained(
        model["name"],
        revision=model["tokenizer_revision"],
        trust_remote_code=model["trust_remote_code"],
        local_files_only=True,
    )


def tokenizer_checks(capture: dict, items: dict, extras: dict, tokenizer: Any) -> list[dict]:
    """Per receiver: in-context remainders equal pt-002's, all four accounts decode and differ."""
    plan = capture["plan"]
    gb = plan["sweep"]["capture"]["gb_text"]
    rows = []
    for receiver in capture["design"]["receivers"]:
        cid = receiver["receiver_condition_id"]
        item = items[cid]
        reference = pt002_reference(capture, cid)["clean"]["candidates"]
        names = receiver_remainders(item, extras[cid], True)
        accounts = {**item["accounts"]}
        accounts.update(out_of_context_accounts(plan["accounts"], receiver["order"]))
        decoded = {name: tokenizer.decode(ids) for name, ids in names.items()}
        firsts = [ids[0] for ids in names.values()]
        row = {
            "condition_id": cid,
            "remainder_lengths": {k: len(v) for k, v in names.items()},
            "first_token_ids": dict(zip(names, firsts, strict=True)),
            "in_context_equal_pt002": all(
                names[k] == reference[k]["token_ids"] for k in ("first", "second")
            ),
            "decoded_equal_accounts": all(decoded[k] == accounts[k][len(gb) :] for k in names),
            "first_tokens_distinct": len(set(firsts)) == len(firsts),
        }
        if not (
            row["in_context_equal_pt002"]
            and row["decoded_equal_accounts"]
            and row["first_tokens_distinct"]
            and len(names) == 4
        ):
            raise ValueError(f"{cid}: candidate tokenization check failed: {row}")
        rows.append(row)
    return rows


def tokenizer_preflight(path: Path) -> dict:
    """CPU only: inputs and the four candidate sequences for all receivers and donors."""
    capture = load_capture(path)
    commit = ap.clean_commit(capture["root"])
    target = report_target(capture, "tokenizer-preflight", commit)
    report: dict[str, Any] = {**capture_identity(capture, commit), "status": "running"}
    try:
        tokenizer = load_tokenizer(capture["plan"])
        items, extras = prepare(capture, capture["design"], tokenizer)
        rows = tokenizer_checks(capture, items, extras, tokenizer)
        suffixes = {tuple(item["input_ids"][item["t_index"] + 1 :]) for item in items.values()}
        if len(suffixes) != 1:
            raise ValueError("post-T tokens are not common")
        report.update(
            status="passed",
            receivers=rows,
            receiver_count=len(rows),
            prepared_conditions=len(items),
            common_post_t_tokens=len(next(iter(suffixes))),
        )
    except Exception as exc:
        report.update(status="failed", exception_type=type(exc).__name__, message=str(exc))
        raise
    finally:
        ap.write_report(target, report)
    return report


def path_checks(capture: dict, items: dict, normals: dict, cid: str, names: list[str]) -> dict:
    """Receiver G residual: bit-exact against pt-002, relative L2 against ps-002 (bulk path)."""
    from safetensors.torch import load_file

    g = ap.POSITIONS.index(POSITION)
    item = items[cid]
    saved = load_file(str(item["source"]["bundle"] / "residual.safetensors"))
    order = item["source"]["resolved"]["position_order"]
    refs = capture["settings"]["references"]
    collection = json.loads(
        (capture["root"] / refs["pt002_collection_manifest"]).read_text(encoding="utf-8")
    )
    run = next(r for r in collection["runs"] if r["condition_id"] == cid)
    old = load_file(
        str(capture["root"] / "artifacts/runs" / run["run_id"] / "clean_residual.safetensors")
    )
    result = {}
    for layer in capture["settings"]["direction"]["layers"]:
        name = names[layer]
        new = normals[cid]["residuals"][name][0, g]
        result[f"layer{layer}"] = {
            "pt002_bit_exact": ap.tensor_bytes(new) == ap.tensor_bytes(old[name][0, g]),
            "ps002": nod.compare_vectors(new, saved[name][0, order.index(POSITION)]),
        }
    return result


def bundle_files(
    capture: dict, receiver: dict, layer: int, run: dict, result: dict | None = None
) -> dict[str, bytes]:
    files = {
        "run.json": canonical_json_bytes(run),
        "receiver.json": canonical_json_bytes(receiver),
    }
    if result is not None:
        from safetensors.torch import save

        cid = receiver["receiver_condition_id"]
        item = capture["items"][cid]
        files.update(
            {
                "input.json": canonical_json_bytes(
                    {
                        "token_ids_sha256": sha256_bytes(canonical_json_bytes(item["input_ids"])),
                        "t_index": item["t_index"],
                        "g_index": item["g_index"],
                        "source_run_id": item["source_run_id"],
                        "source_manifest_sha256": item["source_manifest_sha256"],
                        "accounts": item["accounts"],
                        "remainders": receiver_remainders(
                            item, capture["extra_remainders"][cid], True
                        ),
                    }
                ),
                "results.json": canonical_json_bytes(
                    {
                        key: result[key]
                        for key in (
                            "clean",
                            "clean_recheck",
                            "interventions",
                            "norms",
                            "reproduction",
                        )
                    }
                ),
                "vectors.safetensors": save(result["vectors"]),
            }
        )
    return files


def prepare_model(capture: dict) -> tuple:
    import torch

    model, tokenizer = ap.load_model(capture["plan"]["config"])
    model.eval()
    torch.manual_seed(capture["plan"]["settings"]["patching"]["seed"])
    return model, tokenizer, ap.model_names(model, capture["plan"])


def gpu_preflight(path: Path, lock: Path) -> dict:
    """First pair (two receivers) at layer 24: every intervention, every check, measured cost."""
    import torch

    capture = load_capture(path)
    commit = ap.clean_commit(capture["root"])
    target = report_target(capture, "gpu-preflight", commit)
    report: dict[str, Any] = {
        **capture_identity(capture, commit),
        "status": "running",
        "receivers": [],
        "host_resources_start": ap.host_resources(),
    }
    model = None
    with (
        gpu_lock(lock, f"#7 pointer gpu-preflight {commit[:7]}"),
        ap.limited_cast_warning() as filt,
    ):
        try:
            model, tokenizer, names = prepare_model(capture)
            receivers = capture["design"]["receivers"][:2]
            subset = {**capture["design"], "receivers": receivers}
            items, extras = prepare(capture, subset, tokenizer)
            capture.update(items=items, extra_remainders=extras, design=subset)
            tokenizer_checks(capture, items, extras, tokenizer)
            normals, clean_seconds = {}, []
            for cid, item in items.items():
                normals[cid] = ap.clean_condition(model, item, capture["plan"], names)
                clean_seconds.append(normals[cid]["elapsed_seconds"])
            layer = capture["settings"]["direction"]["primary_layer"]
            for receiver in receivers:
                torch.cuda.reset_peak_memory_stats()
                cid = receiver["receiver_condition_id"]
                result = intervene_receiver(
                    model,
                    capture,
                    receiver,
                    layer,
                    normals,
                    names,
                    reference=pt002_reference(capture, cid),
                )
                peak = torch.cuda.max_memory_allocated()
                run = {"run_id": "preflight-only", "status": "completed"}
                size = sum(
                    len(v) for v in bundle_files(capture, receiver, layer, run, result).values()
                )
                clean = result["clean"]
                entry = {
                    "condition_id": cid,
                    "layer": layer,
                    "evaluations": len(result["interventions"]) + 2,
                    "elapsed_seconds": result["elapsed_seconds"],
                    "timing": result["timing"],
                    "peak_gpu_memory_bytes": peak,
                    "reproduction": result["reproduction"],
                    "path": path_checks(capture, items, normals, cid, names),
                    "bundle_bytes_estimate": size,
                    "clean_candidate_log_mass": clean["candidate_log_mass"],
                    "clean_all_candidate_log_mass": clean["all_candidate_log_mass"],
                    "clean_candidate_log_probabilities": {
                        k: v["log_probability"] for k, v in clean["candidates"].items()
                    },
                    "interventions_completed": sorted(result["interventions"]),
                    "self_exact": True,
                    "recheck_exact": True,
                    "host_resources": ap.host_resources(),
                }
                report["receivers"].append(entry)
                print(
                    f"GPU preflight {cid}: {result['elapsed_seconds']:.1f}s, "
                    f"{peak / 1024**3:.3f} GiB; {ap.resource_line(entry['host_resources'])}",
                    flush=True,
                )
                if not all(result["reproduction"].values()):
                    raise RuntimeError("pt-002 reproduction is not bit-exact")
                if not all(v["pt002_bit_exact"] for v in entry["path"].values()):
                    raise RuntimeError("normal G residual differs from pt-002")
                ap.check_resources(
                    resource_limits(capture["settings"]), result["elapsed_seconds"], peak
                )
                if (
                    size
                    > capture["settings"]["resources"]["maximum_storage_gib_per_bundle"] * 1024**3
                ):
                    raise RuntimeError("bundle storage ceiling exceeded")
            worst = max(r["elapsed_seconds"] for r in report["receivers"])
            report.update(
                status="passed",
                donor_clean_seconds={
                    "count": len(clean_seconds),
                    "maximum": max(clean_seconds),
                    "mean": sum(clean_seconds) / len(clean_seconds),
                },
                worst_receiver_layer_seconds=worst,
                maximum_bundle_bytes=max(r["bundle_bytes_estimate"] for r in report["receivers"]),
            )
        except Exception as exc:
            report.update(status="failed", exception_type=type(exc).__name__, message=str(exc))
            if torch.cuda.is_initialized():
                report["failure_peak_gpu_memory_bytes"] = torch.cuda.max_memory_allocated()
            raise
        finally:
            report["log_filter"] = filt.record()
            report["host_resources_end"] = ap.host_resources()
            if model is not None:
                report["environment"] = ap.environment()
            ap.write_report(target, report)
    return report


def capture_plan(capture: dict) -> dict:
    """Receivers and layers fixed in the config before any pt-003 result exists."""
    plan = capture["settings"]["capture"]
    receivers = capture["design"]["receivers"]
    if plan["receiver_count"] != len(receivers):
        raise ValueError("capture receiver count differs from the frozen design")
    if plan["layers"][0] != capture["settings"]["direction"]["primary_layer"]:
        raise ValueError("primary layer must be captured first")
    return {
        "layers": plan["layers"],
        "receiver_condition_ids": [r["receiver_condition_id"] for r in receivers],
    }


def runtime_freeze(
    path: Path, tokenizer_report: Path, gpu_report: Path, environment_lock: Path
) -> Path:
    import subprocess

    capture = load_capture(path)
    commit = ap.clean_commit(capture["root"])
    target = report_target(capture, "runtime", commit, ".freeze.json")
    reports = {}
    for kind, report_path in (("tokenizer", tokenizer_report), ("gpu", gpu_report)):
        data = json.loads(safe_path(capture["root"], report_path).read_text(encoding="utf-8"))
        same = capture_identity(capture, data["git_commit"])
        # The capture section (config) and the decision record (spec) are written after
        # the preflight; inputs and code must be unchanged, and the config may differ
        # only in its capture section.
        same.pop("config_sha256")
        same.pop("spec_sha256")
        if data.get("status") != "passed" or any(data.get(k) != v for k, v in same.items()):
            raise ValueError(f"{kind} preflight status or identity differs")
        if not config_differs_only_in_capture(capture, path, data["git_commit"]):
            raise ValueError(
                f"config changed outside its capture section since the {kind} preflight"
            )
        changed = subprocess.run(
            ["git", "diff", "--quiet", data["git_commit"], commit, "--", "src"],
            cwd=capture["root"],
            check=False,
        )
        if changed.returncode != 0:
            raise ValueError(f"source changed since the {kind} preflight commit")
        reports[kind] = data
    files = [
        safe_path(capture["root"], p) for p in (tokenizer_report, gpu_report, environment_lock)
    ]
    freeze = {
        **capture_identity(capture, commit),
        "schema_version": 1,
        "status": "frozen",
        "created_at": datetime.now(UTC).isoformat(),
        "files_sha256": {f.relative_to(capture["root"]).as_posix(): sha256_file(f) for f in files},
        "capture_plan": capture_plan(capture),
        "model": capture["plan"]["config"]["model"],
        "resources": capture["settings"]["resources"],
        "decoding": {"do_sample": False, "temperature": 0.0, "top_p": 1.0},
        "environment": reports["gpu"]["environment"],
    }
    ap.write_report(target, freeze)
    return target


def without_capture(settings: dict) -> dict:
    return {k: v for k, v in settings.items() if k != "capture"}


def config_differs_only_in_capture(capture: dict, path: Path, commit: str) -> bool:
    import subprocess

    shown = subprocess.run(
        ["git", "show", f"{commit}:{path.as_posix()}"],
        cwd=capture["root"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return without_capture(json.loads(shown)) == without_capture(capture["settings"])


def load_freeze(capture: dict, freeze_path: Path) -> dict:
    freeze_file = safe_path(capture["root"], freeze_path)
    freeze = json.loads(freeze_file.read_text(encoding="utf-8"))
    commit = ap.clean_commit(capture["root"])
    expected = capture_identity(capture, commit)
    if freeze.get("status") != "frozen" or any(freeze.get(k) != v for k, v in expected.items()):
        raise ValueError("runtime freeze does not match the clean commit, config or inputs")
    if freeze["capture_plan"] != capture_plan(capture):
        raise ValueError("capture plan differs from the freeze")
    for name, digest in freeze["files_sha256"].items():
        if sha256_file(capture["root"] / name) != digest:
            raise ValueError(f"frozen file changed: {name}")
    return {
        **freeze,
        "path": freeze_file.relative_to(capture["root"]).as_posix(),
        "sha256": sha256_file(freeze_file),
    }


def base_run_id(capture: dict, layer: int, condition_id: str) -> str:
    prefix = f"{capture['settings']['outputs']['capture_run_id_prefix']}-l{layer}"
    return nod.run_id(prefix, capture["plan"]["run_ids"][condition_id])


RETRY_FLAG = "--retry-technical-failures"


def bundle_status(bundle: Path, expected: dict) -> str:
    """Status of an existing attempt after its manifest and recorded identity verify.

    `expected` is the identity of this capture (commit, config, inputs, freeze, layer,
    condition and attempt). A bundle from another execution is an error, not a result
    to reuse. Technical failures written before the freeze checksum was added to failure
    records lack that one key; every other key must still match.
    """
    verify_manifest(bundle)
    run = json.loads((bundle / "run.json").read_text(encoding="utf-8"))
    status = run.get("status")
    if status not in ("completed", "technical_failure"):
        raise ValueError(f"{bundle.name}: unknown status {status!r}")
    differing = [
        key
        for key, value in expected.items()
        if run.get(key) != value
        and not (
            key == "runtime_freeze_sha256" and key not in run and status == "technical_failure"
        )
    ]
    if differing:
        raise ValueError(f"{bundle.name}: provenance differs from this capture: {differing}")
    return status


def attempt_identity(capture: dict, freeze: dict, layer: int, condition_id: str) -> dict:
    """Recorded fields every attempt of one receiver-layer must share with this freeze."""
    return {
        **capture_identity(capture, freeze["git_commit"]),
        "runtime_freeze_sha256": freeze["sha256"],
        "condition_id": condition_id,
        "layer": layer,
    }


def resolve_attempt(runs: Path, base: str, expected: dict) -> dict:
    """Completed attempt, the next attempt ID, or exhaustion (one retry: `-a2`).

    Every existing bundle must verify against `expected` (see `bundle_status`), and no
    later attempt may exist after a completed or absent one.
    """
    run_ids = (base, f"{base}-a2")
    failures: list[str] = []
    for number, run_id in enumerate(run_ids, 1):
        bundle = runs / run_id
        status = None
        if bundle.exists():
            status = bundle_status(bundle, {**expected, "run_id": run_id, "attempt": number})
        if status == "technical_failure":
            failures.append(run_id)
            continue
        later = [name for name in run_ids[number:] if (runs / name).exists()]
        if later:
            raise ValueError(f"unexpected later attempt: {later}")
        if status is None:
            return {"completed": None, "next": run_id, "failures": failures}
        return {"completed": run_id, "next": None, "failures": failures}
    return {"completed": None, "next": None, "failures": failures}


def capture_command(path: Path, freeze_path: Path, lock: Path, *, retry: bool = False) -> list[str]:
    """pt-003 main capture: layers in frozen order, receivers in design order."""
    import torch

    capture = load_capture(path)
    freeze = load_freeze(capture, freeze_path)
    root, settings = capture["root"], capture["settings"]
    runs = root / "artifacts/runs"
    limits = resource_limits(settings)
    storage = settings["resources"]
    todo, done, retries = [], [], []
    for layer in freeze["capture_plan"]["layers"]:
        for receiver in capture["design"]["receivers"]:
            cid = receiver["receiver_condition_id"]
            state = resolve_attempt(
                runs,
                base_run_id(capture, layer, cid),
                attempt_identity(capture, freeze, layer, cid),
            )
            if state["completed"]:
                done.append(state["completed"])
                continue
            if state["next"] is None:
                raise ValueError(f"retry attempts exhausted: {state['failures']}")
            if state["failures"]:
                if not retry:
                    raise ValueError(
                        f"retained failure {state['failures'][-1]}: record the diagnosis, "
                        f"then rerun capture with {RETRY_FLAG}"
                    )
                retries.append(state["next"])
            todo.append((layer, receiver, state["next"], len(state["failures"]) + 1))
    if not todo:
        return done
    total = sum(
        f.stat().st_size for run_id in done for f in (runs / run_id).iterdir() if f.is_file()
    )
    if retries:
        print(f"Retrying retained technical failures as: {', '.join(retries)}", flush=True)
    commit = freeze["git_commit"]
    current: dict[str, Any] = {}
    last_bundle_at = None
    with (
        gpu_lock(lock, f"#7 pointer pt-003 capture {commit[:7]}"),
        ap.limited_cast_warning() as filt,
    ):
        try:
            current["stage"] = "model_load"
            model, tokenizer, names = prepare_model(capture)
            current["stage"] = "prepare"
            items, extras = prepare(capture, capture["design"], tokenizer)
            capture.update(items=items, extra_remainders=extras)
            current["stage"] = "donor_clean"
            normals = {}
            for cid, item in items.items():
                current["condition_id"] = cid
                torch.cuda.reset_peak_memory_stats()
                normals[cid] = ap.clean_condition(model, item, capture["plan"], names)
                ap.check_resources(
                    limits, normals[cid]["elapsed_seconds"], torch.cuda.max_memory_allocated()
                )
                print(
                    f"{datetime.now(UTC).isoformat()} clean {len(normals)}/{len(items)} {cid} "
                    f"{normals[cid]['elapsed_seconds']:.1f}s; "
                    f"{ap.resource_line(ap.host_resources())}",
                    flush=True,
                )
            current["stage"] = "interventions"
            for index, (layer, receiver, run_id, attempt) in enumerate(todo, 1):
                cid = receiver["receiver_condition_id"]
                current.update(layer=layer, condition_id=cid, run_id=run_id, attempt=attempt)
                torch.cuda.reset_peak_memory_stats()
                result = intervene_receiver(
                    model,
                    capture,
                    receiver,
                    layer,
                    normals,
                    names,
                    reference=pt002_reference(capture, cid),
                )
                peak = torch.cuda.max_memory_allocated()
                if not all(result["reproduction"].values()):
                    raise RuntimeError(
                        f"pt-002 reproduction is not bit-exact: {result['reproduction']}"
                    )
                ap.check_resources(limits, result["elapsed_seconds"], peak)
                host = ap.host_resources()
                run = {
                    **capture_identity(capture, commit),
                    "schema_version": 1,
                    "run_id": run_id,
                    "attempt": attempt,
                    "status": "completed",
                    "condition_id": cid,
                    "layer": layer,
                    "split": "train",
                    "runtime_freeze": freeze["path"],
                    "runtime_freeze_sha256": freeze["sha256"],
                    "model": capture["plan"]["config"]["model"],
                    "seed": capture["plan"]["settings"]["patching"]["seed"],
                    "decoding": freeze["decoding"],
                    "elapsed_seconds": result["elapsed_seconds"],
                    "donor_clean_seconds": normals[cid]["elapsed_seconds"],
                    "timing": result["timing"],
                    "peak_gpu_memory_bytes": peak,
                    "host_resources_end": host,
                    "log_filter_cumulative": filt.record(),
                }
                maximum = min(
                    storage["maximum_storage_gib_per_bundle"] * 1024**3,
                    storage["maximum_total_storage_gib"] * 1024**3 - total,
                )
                bundle = write_bundle(
                    root / "artifacts",
                    run_id,
                    bundle_files(capture, receiver, layer, run, result),
                    maximum_bytes=maximum,
                )
                total += sum(f.stat().st_size for f in bundle.iterdir() if f.is_file())
                done.append(run_id)
                last_bundle_at = datetime.now(UTC).isoformat()
                print(
                    f"{last_bundle_at} captured {index}/{len(todo)} {run_id} "
                    f"{result['elapsed_seconds']:.1f}s, {peak / 1024**3:.3f} GiB; "
                    f"{ap.resource_line(host)}",
                    flush=True,
                )
        except Exception as exc:
            if "run_id" not in current:
                raise
            failure = {
                **capture_identity(capture, commit),
                "schema_version": 1,
                "run_id": current["run_id"],
                "attempt": current["attempt"],
                "status": "technical_failure",
                "condition_id": current["condition_id"],
                "layer": current["layer"],
                "runtime_freeze": freeze["path"],
                "runtime_freeze_sha256": freeze["sha256"],
                "failure_stage": current["stage"],
                "exception_type": type(exc).__name__,
                "failure_message": str(exc),
                "diagnostics": {
                    "failed_at": datetime.now(UTC).isoformat(),
                    "last_completed_bundle_at": last_bundle_at,
                    "peak_gpu_memory_bytes": torch.cuda.max_memory_allocated()
                    if torch.cuda.is_initialized()
                    else 0,
                    "host_resources_at_failure": ap.host_resources(),
                    "log_filter_cumulative": filt.record(),
                },
            }
            receiver = next(
                r
                for r in capture["design"]["receivers"]
                if r["receiver_condition_id"] == current["condition_id"]
            )
            write_bundle(
                root / "artifacts",
                current["run_id"],
                bundle_files(capture, receiver, current["layer"], failure),
            )
            raise RuntimeError(f"retained technical failure: {current['run_id']}") from exc
    return done


def collection_manifest(path: Path, freeze_path: Path, output: Path) -> Path:
    """Completed pt-003 bundles with manifest checksums, after every bundle verifies."""
    capture = load_capture(path)
    freeze = load_freeze(capture, freeze_path)
    target = capture["root"] / output
    if target.exists():
        raise FileExistsError(target)
    runs = []
    for layer in freeze["capture_plan"]["layers"]:
        for receiver in capture["design"]["receivers"]:
            cid = receiver["receiver_condition_id"]
            state = resolve_attempt(
                capture["root"] / "artifacts/runs",
                base_run_id(capture, layer, cid),
                attempt_identity(capture, freeze, layer, cid),
            )
            if state["completed"] is None:
                raise ValueError(f"incomplete capture: layer {layer} {cid}")
            bundle = capture["root"] / "artifacts/runs" / state["completed"]
            runs.append(
                {
                    "layer": layer,
                    "condition_id": cid,
                    "run_id": state["completed"],
                    "retained_failures": state["failures"],
                    "manifest_sha256": sha256_file(bundle / "manifest.json"),
                }
            )
    manifest = {
        "schema_version": 1,
        "kind": "pointer_patching_collection",
        **capture_identity(capture, freeze["git_commit"]),
        "runtime_freeze": freeze["path"],
        "runtime_freeze_sha256": freeze["sha256"],
        "created_at": datetime.now(UTC).isoformat(),
        "runs": runs,
    }
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(canonical_json_bytes(manifest))
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    tok = commands.add_parser("tokenizer-preflight")
    tok.add_argument("config", type=Path)
    gpu = commands.add_parser("gpu-preflight")
    gpu.add_argument("config", type=Path)
    gpu.add_argument("--gpu-lock", type=Path, required=True)
    frz = commands.add_parser("freeze")
    frz.add_argument("config", type=Path)
    frz.add_argument("--tokenizer-report", type=Path, required=True)
    frz.add_argument("--gpu-report", type=Path, required=True)
    frz.add_argument("--environment-lock", type=Path, required=True)
    cap = commands.add_parser("capture")
    cap.add_argument("config", type=Path)
    cap.add_argument("--runtime-freeze", type=Path, required=True)
    cap.add_argument("--gpu-lock", type=Path, required=True)
    cap.add_argument(RETRY_FLAG, action="store_true")
    col = commands.add_parser("collection")
    col.add_argument("config", type=Path)
    col.add_argument("--runtime-freeze", type=Path, required=True)
    col.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "tokenizer-preflight":
        print(tokenizer_preflight(args.config)["status"])
    elif args.command == "gpu-preflight":
        print(gpu_preflight(args.config, args.gpu_lock)["status"])
    elif args.command == "freeze":
        print(
            runtime_freeze(
                args.config, args.tokenizer_report, args.gpu_report, args.environment_lock
            )
        )
    elif args.command == "capture":
        done = capture_command(
            args.config, args.runtime_freeze, args.gpu_lock, retry=args.retry_technical_failures
        )
        print(f"completed bundles: {len(done)}")
    else:
        print(collection_manifest(args.config, args.runtime_freeze, args.output))


if __name__ == "__main__":
    main()

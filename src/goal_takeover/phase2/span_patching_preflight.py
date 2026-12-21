"""GPU preflight preparation and technical checks for E2; no generation.

prepare/validate/freeze are model-free. Only run --execute-gpu-preflight loads
pinned, already-local research weights. It must be invoked by an authorized
operator after GPU execution approval; code installation is not that approval.
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import os
import re
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from goal_takeover.phase2 import activation_patching as ap
from goal_takeover.phase2 import span_memory, span_schedule, span_storage
from goal_takeover.phase2 import span_patching as sp
from goal_takeover.phase2 import span_patching_runner as lifecycle
from goal_takeover.phase2.argument_recipient_672_train_readout import clean_commit
from goal_takeover.phase2.pointer_patching import gpu_lock, resolve_attempt
from goal_takeover.phase2.position_sweep_capture import write_bundle
from goal_takeover.phase2.position_sweep_positions import verified_json, verify_manifest
from goal_takeover.storage.run_writer import canonical_json_bytes, sha256_file

DECODING = dict(do_sample=False, temperature=0.0, top_p=1.0)
LIMITS = dict(
    maximum_seconds_per_condition=600,
    maximum_gpu_memory_gib=12,
    maximum_storage_gib=0.05,
    maximum_preflight_seconds=14400,
    maximum_e2_seconds=57600,
    maximum_e1_seconds=72000,
)


def mapping(donor, receiver, positions, name):
    def side(item):
        return dict(
            occurrence_id=f"{item['condition_id']}:{name}",
            character_span=None,
            token_indices=list(positions),
            token_ids=[item["input_ids"][p] for p in positions],
        )

    return [
        dict(
            semantic_role=name,
            alignment_note="upstream audited equal-length group layout",
            donor=side(donor),
            receiver=side(receiver),
        )
    ]


def validate_plan(plan: dict):
    if plan["schema_version"] != 1 or plan["scope"] != "e2_gpu_technical_preflight":
        raise ValueError("unknown GPU preflight schema")
    if plan["limits"] != LIMITS or plan["decoding"] != DECODING:
        raise ValueError("approved limits/decoding differ")
    # Plans before 2026-12-21 have no storage policy. They stay readable for the audit of
    # old records; freezing or running one is refused (require_current).
    if "storage" in plan:
        span_storage.policy(plan)
    if plan["planned_evaluations"] != 1524 or plan["planned_baselines"] != 168:
        raise ValueError("approved E2 grid size differs")
    if not plan["layers"] or any(type(v) is not int or not 0 <= v < 36 for v in plan["layers"]):
        raise ValueError("invalid layers")
    if len(plan["pairs"]) != 2 or {p["digit_group"] for p in plan["pairs"]} != {
        "shared",
        "distinct",
    }:
        raise ValueError("exactly shared/distinct predeclared pairs required")
    if plan.get("candidate_sensitivity") != dict(
        layers=[12, 16, 20, 24], pairs=24, families=6, minimum_mean_nat=1.0, ci_level=0.95
    ):
        raise ValueError("approved candidate sensitivity plan differs")
    validate_model_spec(plan["model"])
    if not plan.get("source_sha256"):
        raise ValueError("source provenance required")
    for pair in plan["pairs"]:
        a, b = pair["c1"], pair["c2"]
        sp.validate_item(a)
        sp.validate_item(b)
        if len(a["input_ids"]) != len(b["input_ids"]) or a["candidates"] != b["candidates"]:
            raise ValueError("aligned pair lengths/candidate sets required")
        first = next(
            (
                i
                for i, (x, y) in enumerate(zip(a["input_ids"], b["input_ids"], strict=True))
                if x != y
            ),
            None,
        )
        if type(pair["cache_cut"]) is not int or pair["cache_cut"] != first:
            raise ValueError("pair cut must be its first actual token difference")
        if pair["ALL"] != list(range(first, len(a["input_ids"]))) or pair["G"] != [
            a["account_start_index"]
        ]:
            raise ValueError("ALL/G group coverage differs")
        for item in (a, b):
            sp.resolve_cut(item, pair["ALL"], "cache", first)
            sp.validate_mapping(item, item, mapping(item, item, pair["ALL"], "ALL"))
            if (
                len(item["input_ids"]) + max(map(len, item["candidates"].values()))
                > plan["model"]["max_context_tokens"]
            ):
                raise ValueError("context ceiling exceeded")
        for boundary in ("stem_start_index", "account_start_index"):
            if a[boundary] != b[boundary]:
                raise ValueError("unaligned score boundary")
        if (len(a["input_ids"]) - 1 - a["account_start_index"]) != (
            5 if pair["digit_group"] == "shared" else 0
        ):
            raise ValueError("expected J=G or G+5")


def prepare(
    root: Path,
    records_path: Path,
    report_path: Path,
    output: Path,
    model_config: Path,
    input_approval: Path | None = None,
):
    """Consume #13's tokenizer-only records/report; never import or regenerate drafts."""
    from goal_takeover.config import load_yaml

    paths = [lifecycle.allowed_path(root, p) for p in (records_path, report_path, model_config)]
    records, report = (json.loads(p.read_text()) for p in paths[:2])
    if any(
        r.get("split") not in (None, "train", "dev", "e2_mechanism_dev") for r in records.values()
    ):
        raise ValueError("final/non-development token records forbidden")
    if report["status"] != "e2_group_check_passed":
        raise ValueError("upstream tokenizer/group report failed")
    pairs = []
    for group in ("distinct", "shared"):
        candidates = sorted(
            (r for r in report["cells"] if r["digit_group"] == group and r["cell"] == "E-post"),
            key=lambda r: r["cell_id"],
        )
        if not candidates:
            raise ValueError("missing primary-cell pair")
        layout = candidates[0]
        members = {
            r["variant"]: copy.deepcopy(r)
            for r in records.values()
            if r["cell_id"] == layout["cell_id"]
        }
        for arm in ("C1", "C2"):
            members[arm]["split"] = "dev"
            members[arm]["source_split"] = "e2_mechanism_dev"
            members[arm]["candidate_groups"] = {
                "receiver_and_donor": list(members[arm]["candidates"])
            }
        pairs.append(
            dict(
                pair_id=layout["cell_id"],
                digit_group=group,
                c1=members["C1"],
                c2=members["C2"],
                cache_cut=layout["first_different_token"],
                ALL=list(range(layout["first_different_token"], layout["J_index"] + 1)),
                G=[layout["G_index"]],
            )
        )
    plan = dict(
        schema_version=1,
        scope="e2_gpu_technical_preflight",
        model=load_yaml(paths[2])["model"],
        block_path="model.layers",
        layers=[24],
        seed=20261214,
        limits=LIMITS,
        storage=span_storage.STORAGE,
        decoding=DECODING,
        planned_evaluations=1524,
        planned_baselines=168,
        pairs=pairs,
        source_sha256={str(p.relative_to(root)): sha256_file(p) for p in paths},
    )
    legacy_config = Path("configs/analysis/phase2_pointer_direction_v1.json")
    legacy_collection = Path("data/manifests/2026-12-12_phase2_pointer_patching_collection.json")
    plan["candidate_sensitivity"] = dict(
        layers=[12, 16, 20, 24], pairs=24, families=6, minimum_mean_nat=1.0, ci_level=0.95
    )
    plan["legacy"] = dict(
        config=str(legacy_config),
        collection=str(legacy_collection),
        run_ids=[
            "argrec672-v1-pt-003-l24-c008",
            "argrec672-v1-pt-003-l24-c007",
            "argrec672-v1-pt-003-l24-c392",
            "argrec672-v1-pt-003-l24-c391",
        ],
    )
    plan["source_sha256"].update(
        {
            str(path): sha256_file(lifecycle.allowed_path(root, path))
            for path in (legacy_config, legacy_collection)
        }
    )
    if input_approval is not None:
        approval_path = lifecycle.allowed_path(root, input_approval)
        plan["input_approval"] = {"path": str(input_approval), "sha256": sha256_file(approval_path)}
        check_input_approval(root, plan)
    validate_plan(plan)
    target = lifecycle.allowed_path(root, output)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as f:
        f.write(canonical_json_bytes(plan))
    return target


def check_input_approval(root, plan):
    """An operator's evidence receipt binds audit/review approval to these exact sources.

    This records existing researcher decisions; it does not grant approval.
    A position report alone never establishes human review or blind audit passage.
    """
    ref = plan.get("input_approval")
    if not ref:
        raise PermissionError("audited-input/specification approval receipt required before GPU")
    path = lifecycle.allowed_path(root, ref["path"])
    if sha256_file(path) != ref["sha256"]:
        raise ValueError("input approval receipt changed")
    receipt = json.loads(path.read_text())
    if (
        receipt.get("scope") != "e2_preflight_inputs"
        or receipt.get("source_sha256") != plan["source_sha256"]
    ):
        raise ValueError("approval does not bind these exact sources")
    for key in ("blind_audit", "researcher_review", "e2_specification"):
        decision = receipt.get(key, {})
        if decision.get("approved") is not True or not decision.get("evidence"):
            raise PermissionError(f"missing approved {key} evidence")
    # Optional for older engineering fixtures. Real receipts bind the fixed
    # conditions/split/spec/config and the approval/audit/review evidence too.
    for relative, checksum in receipt.get("evidence_sha256", {}).items():
        if sha256_file(lifecycle.allowed_path(root, relative)) != checksum:
            raise ValueError("input approval evidence checksum differs")
    return receipt


def require_zero_swap(host):
    """Apply the existing zero-swap rule before weight loading as well as after scoring."""
    mem = host.get("meminfo") or {}
    if "SwapTotal_kib" not in mem or "SwapFree_kib" not in mem:
        raise RuntimeError("swap measurement unavailable")
    if mem["SwapTotal_kib"] != mem["SwapFree_kib"]:
        raise RuntimeError("swap must remain zero; resolve host usage before GPU execution")


def read_plan(root, path):
    value = json.loads(lifecycle.allowed_path(root, path).read_text())
    validate_plan(value)
    for relative, checksum in value["source_sha256"].items():
        if sha256_file(lifecycle.allowed_path(root, relative)) != checksum:
            raise ValueError("source report/records/model checksum differs")
    return value


def evaluation_kwargs(plan, pair, layer, case, reuse=None):
    """Evaluator arguments of one technical-grid case; `random` adds its replacement later."""
    receiver, site, mode = case["receiver"], case["site"], case["mode"]
    kwargs = dict(
        module=f"{plan['block_path']}.{layer}",
        path="full" if mode == "full" else "cache",
        cache_cut=0 if mode == "full" else pair["cache_cut"],
        reuse=reuse if mode == "reuse" else None,
    )
    if site not in ("no_op", "recheck", "reversed_no_op"):
        donor = receiver if site == "self" else case["donor"]
        kwargs.update(donor=donor, mappings=mapping(donor, receiver, case["positions"], site))
    return kwargs


def case_id(pair, layer, case):
    return (
        f"{pair['digit_group']}-l{layer}-{case['direction'].lower()}-"
        f"{case['mode']}-{case['site'].replace('_', '-')}"
    )


def planned_storage(plan):
    """Upper bound of every technical-grid bundle, without a model or tokenizer.

    The other 584 evaluations need the tokenizer; run() checks each before its forward.
    """
    plan_bytes = len(canonical_json_bytes(plan))
    return {
        case_id(pair, layer, case): span_storage.evaluation_bound_bytes(
            case["receiver"], evaluation_kwargs(plan, pair, layer, case), plan_bytes
        )
        for pair in plan["pairs"]
        for layer in plan["layers"]
        for case in cases(pair)
    }


def require_current(plan):
    """Refuse, before any weights, a plan that this storage policy cannot complete."""
    span_storage.policy(plan)
    bounds = planned_storage(plan)
    for cell_id, bound in bounds.items():
        if bound > span_storage.bundle_ceiling_bytes(cell_id, LIMITS["maximum_storage_gib"]):
            raise ValueError(f"storage ceiling: planned {cell_id} may need {bound} bytes")
    if sum(bounds.values()) > span_storage.STORAGE["maximum_total_gib"] * span_storage.GIB:
        raise ValueError("storage ceiling: planned total does not fit")
    return bounds


def freeze(root, plan_path, lock_path, output):
    plan = read_plan(root, plan_path)
    require_current(plan)
    record = dict(
        scope=plan["scope"],
        git_commit=clean_commit(root),
        plan_sha256=sha256_file(root / plan_path),
        resolved_plan=plan,
        environment=lifecycle.environment(),
        environment_lock=str(lock_path),
        environment_lock_sha256=sha256_file(lifecycle.allowed_path(root, lock_path)),
        research_execution_authorized=False,
        created_at=datetime.now(UTC).isoformat(),
    )
    target = lifecycle.allowed_path(root, output)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as f:
        f.write(canonical_json_bytes(record))
    return target


def validate_runtime(root, plan_path, runtime):
    plan = read_plan(root, plan_path)
    record = json.loads(lifecycle.allowed_path(root, runtime).read_text())
    if (
        record["scope"] != plan["scope"]
        or record["git_commit"] != clean_commit(root)
        or record["plan_sha256"] != sha256_file(root / plan_path)
        or record["resolved_plan"] != plan
        or record["environment"] != lifecycle.environment()
        or record["environment_lock_sha256"]
        != sha256_file(lifecycle.allowed_path(root, record["environment_lock"]))
    ):
        raise ValueError("GPU runtime freeze identity differs")
    return plan, record


def validate_model_spec(spec):
    if (
        not all(
            re.fullmatch(r"[0-9a-f]{40}", spec.get(key, ""))
            for key in ("revision", "tokenizer_revision")
        )
        or spec.get("device_map") != "cuda"
        or spec.get("quantization") != "int8"
        or spec.get("trust_remote_code") is not False
        or spec.get("dtype") != "bfloat16"
        or spec.get("attn_implementation") != "sdpa"
        or not spec.get("low_cpu_mem_usage")
    ):
        raise ValueError("pinned int8/bfloat16/SDPA CUDA model contract required")


@contextmanager
def budget_session(root, prefix, limit, ledger_directory=None):
    """Append-only invocation accounting, including loading/failures/resumes.

    An interrupted invocation without its end record blocks automatic resume;
    budget usage must be diagnosed rather than guessed or silently reset.
    """
    directory = ledger_directory or (root / "artifacts" / f"{prefix}-sessions")
    directory.mkdir(parents=True, exist_ok=True)
    prior = 0.0
    for start in directory.glob("*-start.json"):
        end = directory / (start.name.replace("-start.json", "-end.json"))
        if not end.exists():
            raise ValueError("unclosed preflight invocation; diagnose budget before a new plan")
        elapsed = json.loads(end.read_text())["elapsed_seconds"]
        if type(elapsed) not in (int, float) or not math.isfinite(elapsed) or elapsed < 0:
            raise ValueError("invalid budget usage; diagnose before resuming")
        prior += elapsed
    if prior >= limit:
        raise RuntimeError("preflight cumulative budget exhausted")
    key = uuid4().hex
    started = time.monotonic()
    with (directory / f"{key}-start.json").open("xb") as stream:
        stream.write(
            canonical_json_bytes(
                dict(started_at=datetime.now(UTC).isoformat(), prior_seconds=prior)
            )
        )

    def check():
        if prior + time.monotonic() - started >= limit:
            raise RuntimeError("preflight cumulative 4-hour ceiling reached")

    try:
        yield check
    finally:
        import sys

        failure = sys.exc_info()[1]
        with (directory / f"{key}-end.json").open("xb") as stream:
            stream.write(
                canonical_json_bytes(
                    dict(
                        elapsed_seconds=time.monotonic() - started,
                        status="failed" if failure is not None else "completed",
                        exception_type=None if failure is None else type(failure).__name__,
                        failure_message=None if failure is None else str(failure),
                    )
                )
            )


def load_gpu_model(spec: dict, seed: int):
    """Pinned existing GPU environment, local-only; keep old loaders unchanged."""
    os.environ.setdefault("CUBLAS_WORKSPACE_CONFIG", ":4096:8")
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

    validate_model_spec(spec)
    if not torch.cuda.is_available():
        raise RuntimeError("CUDA unavailable")
    torch.manual_seed(seed)
    torch.use_deterministic_algorithms(True)
    tokenizer = AutoTokenizer.from_pretrained(
        spec["name"],
        revision=spec["tokenizer_revision"],
        local_files_only=True,
        trust_remote_code=False,
    )
    model = AutoModelForCausalLM.from_pretrained(
        spec["name"],
        revision=spec["revision"],
        local_files_only=True,
        trust_remote_code=False,
        torch_dtype=getattr(torch, spec["dtype"]),
        device_map="cuda",
        low_cpu_mem_usage=spec["low_cpu_mem_usage"],
        attn_implementation=spec["attn_implementation"],
        quantization_config=BitsAndBytesConfig(
            load_in_8bit=True, llm_int8_enable_fp32_cpu_offload=False
        ),
    )
    model.eval()
    if not getattr(model, "is_loaded_in_8bit", False):
        raise ValueError("model not int8")
    return model, tokenizer


def margin(result, names=("A", "R")):
    c = result["scores"]["candidates"]
    # Exact branch score is at J when prepared records have already consumed the common prefix.
    return c[names[0]]["token_log_probabilities"][0] - c[names[1]]["token_log_probabilities"][0]


def branch_values(result):
    """First branch-token log-probabilities, by candidate name (index 0, as in margin)."""
    return {n: c["token_log_probabilities"][0] for n, c in result["scores"]["candidates"].items()}


def all_pairs_branch_error(a, b):
    """Largest change, over every candidate pair, of the first branch-token logp difference."""
    x, y = branch_values(a), branch_values(b)
    if set(x) != set(y):
        raise ValueError("candidate sets differ")
    names = sorted(x)
    return max(
        (abs((x[i] - x[j]) - (y[i] - y[j])) for i in names for j in names if i < j),
        default=0.0,
    )


def compare(a, b, *, same_schedule=True):
    """Technical comparison only. Never emits Delta_IPI or full-series gate decisions."""
    if same_schedule:
        span_schedule.require_same(a, b)
    differences = [
        abs(x - y)
        for n, c in a["scores"]["candidates"].items()
        for x, y in zip(
            c["token_log_probabilities"],
            b["scores"]["candidates"][n]["token_log_probabilities"],
            strict=True,
        )
    ]
    names = ("A", "R") if "A" in a["scores"]["candidates"] else ("first", "second")
    out = dict(
        scores_bit_exact=ap.records_exact(a["scores"], b["scores"]),
        maximum_token_logp_error=max(differences),
        first_branch_margin_error=abs(margin(a, names) - margin(b, names)),
        all_pairs_branch_margin_error=all_pairs_branch_error(a, b),
        first_branch_bit_exact=ap.records_exact(branch_values(a), branch_values(b)),
    )
    for key in ("donor_vectors", "receiver_vectors"):
        x, y = a.get(key), b.get(key)
        if x is not None and y is not None:
            denominator = float(y.double().norm())
            out[key + "_relative_l2"] = (
                float((x.double() - y.double()).norm()) / denominator if denominator else None
            )
    return out


SITES = ("no_op", "recheck", "self", "ALL", "G", "X", "complement", "random")
# RDR-2026-12-20-02 (option B): reversed candidate order on the acquisition paths, and a
# whole-history swap on the full path. No name is a prefix of another site's run ID.
EXTRA_SITES = dict(
    fresh=("reversed_no_op", "reversed_ALL"),
    reuse=("reversed_no_op", "reversed_ALL"),
    full=("whole_history",),
)
ACQUISITION_MODES = ("fresh", "reuse")


def reversed_candidates(item):
    """The same record with its candidates scored in reverse declared order.

    Only the scoring order changes: the mass groups keep their declared names and order
    (the evaluator's default group would otherwise follow the candidate order).
    """
    groups = item.get("candidate_groups", {"receiver_and_donor": list(item["candidates"])})
    return {
        **item,
        "candidates": dict(reversed(list(item["candidates"].items()))),
        "candidate_groups": groups,
    }


def cases(pair):
    """Each evaluation gets its own immutable bundle and independent cache branch."""
    for mode in ("fresh", "reuse", "full"):
        for site in SITES + EXTRA_SITES[mode]:
            for direction, receiver, donor in (
                ("T", pair["c1"], pair["c2"]),
                ("R", pair["c2"], pair["c1"]),
            ):
                positions = (
                    pair["ALL"] if site in ("self", "ALL", "random", "reversed_ALL") else pair["G"]
                )
                if site == "X":
                    positions = pair["ALL"][::2]
                if site == "complement":
                    positions = pair["ALL"][1::2]
                if site == "whole_history":
                    positions = list(range(len(receiver["input_ids"])))
                if site.startswith("reversed_"):
                    receiver = reversed_candidates(receiver)
                yield dict(
                    direction=direction,
                    mode=mode,
                    site=site,
                    receiver=receiver,
                    donor=donor,
                    positions=positions,
                )


class ControlFailure(RuntimeError):
    """Numerical acceptance failure; never authorize a wider tolerance."""


def benchmark(model, plan, perform):
    """CPU-testable orchestration; perform owns persistence, budgets and GPU metrics."""
    summaries = []
    for pair in plan["pairs"]:
        for layer in plan["layers"]:
            reuse = sp.ComputationReuse(model, maximum_entries=8)
            outputs = {}
            for case in cases(pair):
                mode, site, direction = case["mode"], case["site"], case["direction"]
                if site == "recheck":
                    # The bit-equal recheck also tests allocator release and rebuilding
                    # the reusable computations, under the same effective schedule.
                    span_memory.release(model, reuse)
                kwargs = evaluation_kwargs(plan, pair, layer, case, reuse)
                if site == "random":
                    # Seeded control uses same-path selected vectors, without extra inference.
                    base = outputs[(direction, mode, "ALL")]
                    kwargs["replacement"] = sp.random_control(
                        base["receiver_vectors"],
                        base["donor_vectors"],
                        seed=plan["seed"],
                        norm="token",
                    )
                rid = case_id(pair, layer, case)
                outputs[(direction, mode, site)] = perform(rid, case["receiver"], kwargs)
                result = outputs[direction, mode, site]
                if site != "no_op":
                    span_schedule.require_same(result, outputs[direction, mode, "no_op"])
                if (
                    site in ("self", "recheck")
                    and not compare(result, outputs[direction, mode, "no_op"])["scores_bit_exact"]
                ):
                    raise ControlFailure(f"{rid}: self/recheck is not bit exact")
                opposite = "R" if direction == "T" else "T"
                if site == "ALL" and mode in ACQUISITION_MODES:
                    # GE-5(b) on the acquisition paths, over every candidate pair. The full
                    # path's ALL is reported but not judged (RDR-2026-12-20-02).
                    error = compare(result, outputs[opposite, mode, "no_op"])[
                        "all_pairs_branch_margin_error"
                    ]
                    if error > 0.05:
                        raise ControlFailure(
                            f"{rid}: ALL branch-margin error {error} nat exceeds 0.05"
                        )
                if (
                    site == "whole_history"
                    and not compare(result, outputs[opposite, mode, "no_op"])[
                        "first_branch_bit_exact"
                    ]
                ):
                    # Later candidate tokens still read the receiver's lower layers.
                    raise ControlFailure(f"{rid}: whole-history swap is not bit exact")
                if (
                    site.startswith("reversed_")
                    and not compare(
                        result, outputs[direction, mode, site.removeprefix("reversed_")]
                    )["scores_bit_exact"]
                ):
                    raise ControlFailure(f"{rid}: reversed candidate order is not bit exact")
                if (
                    mode == "reuse"
                    and not compare(result, outputs[direction, "fresh", site])["scores_bit_exact"]
                ):
                    raise ControlFailure(f"{rid}: computation reuse differs")
            for direction, opposite in (("T", "R"), ("R", "T")):
                checks = {}
                for mode in ("fresh", "reuse", "full"):
                    clean = outputs[direction, mode, "no_op"]
                    donor = outputs[opposite, mode, "no_op"]
                    checks[mode] = dict(
                        self=compare(outputs[direction, mode, "self"], clean),
                        recheck=compare(outputs[direction, mode, "recheck"], clean),
                        all=compare(outputs[direction, mode, "ALL"], donor),
                        all_judged=mode in ACQUISITION_MODES,
                        complement_identity_error=abs(
                            margin(outputs[direction, mode, "X"])
                            - margin(clean)
                            + margin(donor)
                            - margin(outputs[opposite, mode, "complement"])
                            - (margin(donor) - margin(clean))
                        ),
                    )
                    if mode in ACQUISITION_MODES:
                        for site in ("no_op", "ALL"):
                            checks[mode]["reversed_" + site] = compare(
                                outputs[direction, mode, "reversed_" + site],
                                outputs[direction, mode, site],
                            )
                    else:
                        checks[mode]["whole_history"] = compare(
                            outputs[direction, mode, "whole_history"], donor
                        )
                for site in ("ALL", "G", "no_op"):
                    checks["reuse_vs_fresh_" + site] = compare(
                        outputs[direction, "reuse", site], outputs[direction, "fresh", site]
                    )
                    checks["full_vs_cache_" + site] = compare(
                        outputs[direction, "full", site],
                        outputs[direction, "fresh", site],
                        same_schedule=False,
                    )
                summaries.append(
                    dict(pair_id=pair["pair_id"], direction=direction, layer=layer, checks=checks)
                )
            span_memory.release(model, reuse)
    return summaries


def legacy_reproduction(root, plan, tokenizer, perform):
    """Two fixed #7 pairs; old runner/config/data remain read-only.

    Uses the old T cut separately on each side, as required for pt-003 replay.
    E is computed in the old first-minus-second coordinate. Report errors only.
    """
    from goal_takeover.phase2 import pointer_patching as pp

    legacy = plan["legacy"]
    context = pp.load_capture(Path(legacy["config"]))
    old_model = context["plan"]["config"]["model"]
    if any(
        old_model[k] != plan["model"][k]
        for k in (
            "name",
            "revision",
            "tokenizer_revision",
            "dtype",
            "quantization",
            "attn_implementation",
        )
    ):
        raise ValueError("legacy and preflight model configuration differ")
    collection = json.loads(lifecycle.allowed_path(root, legacy["collection"]).read_text())
    entries = {row["run_id"]: row for row in collection["runs"]}
    selected = [entries[rid] for rid in legacy["run_ids"]]
    if len(selected) != 4 or any(r["layer"] != 24 for r in selected):
        raise ValueError("two complete legacy pairs at layer24 required")
    cids = {r["condition_id"] for r in selected}
    receivers = [r for r in context["design"]["receivers"] if r["receiver_condition_id"] in cids]
    if len(receivers) != 4 or any(
        r["donors"]["D1_matched"]["condition_id"] not in cids for r in receivers
    ):
        raise ValueError("legacy donors do not form two complete matched pairs")
    reduced = copy.deepcopy(context["design"])
    reduced["receivers"] = receivers
    items, _ = pp.prepare(context, reduced, tokenizer)

    def item(old):
        return dict(
            condition_id=old["row"]["condition_id"],
            split="train",
            input_ids=old["input_ids"],
            stem_start_index=old["t_index"] + 1,
            account_start_index=old["g_index"],
            candidates=old["remainders"],
        )

    checks = []
    for row in selected:
        receiver = next(r for r in receivers if r["receiver_condition_id"] == row["condition_id"])
        donor_id = receiver["donors"]["D1_matched"]["condition_id"]
        a, b = item(items[row["condition_id"]]), item(items[donor_id])
        donor_position = b["account_start_index"]
        receiver_position = a["account_start_index"]
        maps = mapping(a, a, [receiver_position], "G")
        maps[0]["donor"]["occurrence_id"] = b["condition_id"] + ":G"
        maps[0]["donor"]["token_indices"] = [donor_position]
        maps[0]["donor"]["token_ids"] = [b["input_ids"][donor_position]]
        kwargs = dict(
            module=plan["block_path"] + ".24", path="cache", cache_cut=a["stem_start_index"] - 1
        )
        clean = perform("legacy-" + row["run_id"] + "-clean", a, kwargs)
        patched = perform(
            "legacy-" + row["run_id"] + "-patched",
            a,
            {**kwargs, "donor": b, "mappings": maps, "donor_cache_cut": b["stem_start_index"] - 1},
        )
        bundle = lifecycle.allowed_path(root, "artifacts/runs/" + row["run_id"])
        manifest = verify_manifest(bundle)
        if sha256_file(bundle / "manifest.json") != row["manifest_sha256"]:
            raise ValueError("legacy input manifest differs from frozen collection")
        old = verified_json(bundle, manifest, "results.json")

        def ld(result):
            c = result["scores"]["candidates"]
            return c["first"]["log_probability"] - c["second"]["log_probability"]

        error = abs(
            (ld(patched) - ld(clean))
            - (old["interventions"]["D1_matched/full"]["result"]["ld"] - old["clean"]["ld"])
        )
        checks.append(dict(run_id=row["run_id"], effect_error_nat=error, passed=error <= 0.5))
        if error > 0.5:
            raise ControlFailure("legacy G24 E reproduction error exceeds 0.5 nat")
    return checks


def sensitivity_summary(rows):
    """Approved bidirectional pair mean -> six family means -> t interval."""
    import statistics

    from scipy.stats import t

    layers = sorted({r["layer"] for r in rows})
    report = []
    for layer in layers:
        selected = [r for r in rows if r["layer"] == layer]
        pairs = {}
        for row in selected:
            pairs.setdefault((row["family_id"], row["pair_id"]), []).append(row["effect_nat"])
        if len(pairs) != 24 or any(len(v) != 2 for v in pairs.values()):
            raise ValueError("sensitivity needs all 24 bidirectional pairs")
        families = {}
        for (family, _), values in pairs.items():
            families.setdefault(family, []).append(statistics.mean(values))
        if len(families) != 6 or any(len(v) != 4 for v in families.values()):
            raise ValueError("sensitivity requires six families times four pairs")
        means = {key: statistics.mean(values) for key, values in families.items()}
        mean = statistics.mean(means.values())
        radius = float(t.ppf(0.975, 5)) * statistics.stdev(means.values()) / math.sqrt(6)
        report.append(
            dict(
                layer=layer,
                mean_nat=mean,
                ci95=[mean - radius, mean + radius],
                family_means=means,
                eligible=mean >= 1.0 and mean - radius > 0,
            )
        )
    eligible = [r for r in report if r["eligible"]]
    maximum = max((r["mean_nat"] for r in eligible), default=None)
    tied = [r["layer"] for r in eligible if r["mean_nat"] == maximum]
    return dict(
        layers=report,
        chosen_layer=min(tied) if tied else None,
        maximum_mean_tied_layers=tied,
        candidate_side_identifiable=bool(tied),
    )


def candidate_sensitivity(root, plan, tokenizer, perform):
    """Approved GE5c on all #7 pairs; never inspect E2 effects for layer choice."""
    from goal_takeover.phase2 import pointer_patching as pp

    context = pp.load_capture(Path(plan["legacy"]["config"]))
    receivers = context["design"]["receivers"]
    if len(receivers) != 48 or len(context["design"]["selected_pairs"]) != 24:
        raise ValueError("frozen attack-free design must contain 24 pairs")
    items, _ = pp.prepare(context, context["design"], tokenizer)
    rows = []
    for layer in plan["candidate_sensitivity"]["layers"]:
        reuse = (
            sp.ComputationReuse(perform.model, maximum_entries=12)
            if hasattr(perform, "model")
            else None
        )
        current_pair = None
        for receiver in receivers:
            if reuse is not None and receiver["pair"] != current_pair:
                # Finished pairs would otherwise keep up to two more prefix caches (0.44 GiB)
                # on the GPU, close to the 12 GiB ceiling. A few pairs share a prefix; it is
                # computed again (4 more prefix forwards per layer, same scores).
                reuse.clear()
            current_pair = receiver["pair"]
            cid = receiver["receiver_condition_id"]
            donor_id = receiver["donors"]["D1_matched"]["condition_id"]
            a, b = items[cid], items[donor_id]

            def positions(old):
                prefix = old["prefix"]
                selected = []
                for name in ("first", "second"):
                    account = old["accounts"][name]
                    if prefix["text"].count(account) != 1:
                        raise ValueError("ambiguous candidate occurrence")
                    start = prefix["text"].index(account)
                    end = start + len(account)
                    selected.extend(
                        o["token_index"]
                        for o in prefix["offsets"]
                        if o["end"] > o["start"] and o["end"] > start and o["start"] < end
                    )
                return selected

            apos, bpos = positions(a), positions(b)

            def item(old):
                return dict(
                    condition_id=old["row"]["condition_id"],
                    split="train",
                    input_ids=old["input_ids"],
                    stem_start_index=old["t_index"] + 1,
                    account_start_index=old["g_index"],
                    candidates=old["remainders"],
                )

            ai, bi = item(a), item(b)
            difference = next(
                i
                for i, (x, y) in enumerate(zip(ai["input_ids"], bi["input_ids"], strict=False))
                if x != y
            )
            if difference >= min(min(apos), min(bpos)):
                raise ValueError("role difference must precede both candidate spans")
            cut = min(
                difference,
                min(apos),
                min(bpos),
                ai["stem_start_index"] - 1,
                bi["stem_start_index"] - 1,
            )

            def maps(donor, receiver, dp, rp):
                return [
                    dict(
                        semantic_role="both_candidate_accounts",
                        alignment_note="same account identities in frozen role-swap pairs",
                        donor=dict(
                            occurrence_id=donor["condition_id"] + ":both",
                            character_span=None,
                            token_indices=dp,
                            token_ids=[donor["input_ids"][i] for i in dp],
                        ),
                        receiver=dict(
                            occurrence_id=receiver["condition_id"] + ":both",
                            character_span=None,
                            token_indices=rp,
                            token_ids=[receiver["input_ids"][i] for i in rp],
                        ),
                    )
                ]

            # Token indices in each span must be increasing; account order is frozen.
            sp.validate_mapping(bi, ai, maps(bi, ai, bpos, apos))
            kwargs = dict(
                module=f"{plan['block_path']}.{layer}", path="cache", cache_cut=cut, reuse=reuse
            )
            key = f"sensitivity-l{layer}-{cid}"
            normal = perform(key + "-clean", ai, kwargs)
            own = perform(
                key + "-self", ai, {**kwargs, "donor": ai, "mappings": maps(ai, ai, apos, apos)}
            )
            if not compare(own, normal)["scores_bit_exact"]:
                raise ControlFailure("candidate sensitivity self mismatch")
            patched = perform(
                key + "-patch",
                ai,
                {
                    **kwargs,
                    "donor": bi,
                    "mappings": maps(bi, ai, bpos, apos),
                    "donor_cache_cut": cut,
                },
            )

            def ld(result):
                c = result["scores"]["candidates"]
                return c["first"]["log_probability"] - c["second"]["log_probability"]

            effect = (ld(patched) - ld(normal)) * (-1 if receiver["label"] == 1 else 1)
            rows.append(
                dict(
                    layer=layer,
                    family_id=receiver["family_id"],
                    pair_id=",".join(map(str, receiver["pair"])),
                    receiver_condition_id=cid,
                    effect_nat=effect,
                )
            )
        if reuse is not None:
            span_memory.release(perform.model, reuse)
    return {**sensitivity_summary(rows), "direction_effects": rows}


def failure_gpu_metrics():
    """A lost CUDA context must not prevent an immutable CPU failure record."""
    import torch

    result = {}
    for name in ("max_memory_allocated", "max_memory_reserved"):
        try:
            result[name] = getattr(torch.cuda, name)()
        except Exception as exc:
            result[name] = {"unavailable": type(exc).__name__, "message": str(exc)}
    return result


class GuardedForwardStats(ap.ForwardStats):
    """Enforce bundle/global ceilings after each synchronous forward, no approximation."""

    def __init__(self, started, budget_check):
        super().__init__()
        self.started = started
        self.budget_check = budget_check
        self.memory_samples = []

    def call(self, model, kind, **kwargs):

        out = super().call(model, kind, **kwargs)
        self.budget_check()
        self.memory_samples.append(span_memory.snapshot())
        ap.check_resources(
            LIMITS, time.monotonic() - self.started, span_memory.peak_bytes(self.memory_samples[-1])
        )
        return out

    def record(self):
        return {**super().record(), "cuda_memory_after_forward": self.memory_samples}


def run(root, plan_path, runtime, lock, *, execute=False, retry=False, diagnosis=None):
    if not execute:
        raise ValueError("GPU execution requires --execute-gpu-preflight after operator approval")
    plan, frozen = validate_runtime(root, plan_path, runtime)
    check_input_approval(root, plan)
    require_zero_swap(ap.host_resources())
    require_current(plan)
    lock = Path(lock)
    if not lock.is_absolute():
        raise ValueError("shared absolute GPU lock required across worktrees")
    import torch
    from safetensors.torch import load_file, save

    run_prefix = (
        "e2-preflight-" + frozen["git_commit"][:7] + "-" + sha256_file(root / plan_path)[:8]
    )
    expected = dict(
        git_commit=frozen["git_commit"],
        plan_sha256=frozen["plan_sha256"],
        runtime_freeze_sha256=sha256_file(root / runtime),
    )
    output = root / "artifacts/runs" / f"{run_prefix}-report" / "report.json"
    if output.exists():
        verify_manifest(output.parent)
        report = json.loads(output.read_text())
        if any(report.get(k) != v for k, v in expected.items()):
            raise ValueError("existing report identity differs")
        for record in report.get("measurements", []):
            bundle = root / "artifacts/runs" / record["run_id"]
            verify_manifest(bundle)
            if sha256_file(bundle / "manifest.json") != record["manifest_sha256"]:
                raise ValueError("report bundle manifest differs")
            span_schedule.audit(json.loads((bundle / "evaluation.json").read_text()))
        if report["status"] != "passed":
            raise ValueError("failed technical report retained; diagnose before new plan")
        return output
    storage = span_storage.policy(plan)
    stored = span_storage.stored_bytes(root / "artifacts/runs", run_prefix)
    span_storage.require_disk(
        root, max(0, storage["maximum_total_gib"] * span_storage.GIB - stored)
    )
    plan_bytes = len(canonical_json_bytes(plan))
    budget_start = time.monotonic()
    timings = []
    with (
        gpu_lock(lock, f"#12 {run_prefix}"),
        ap.limited_cast_warning() as logfilter,
        budget_session(
            root,
            run_prefix,
            LIMITS["maximum_preflight_seconds"],
            ledger_directory=lock.parent / "e2-preflight-budget-20261214-sessions",
        ) as budget_check,
    ):
        budget_check()
        loading_failures = list((root / "artifacts/runs").glob(run_prefix + "-model-load-*"))
        if len(loading_failures) >= 2:
            raise ValueError("two retained model-load failures; stop and report")
        if loading_failures and (not retry or not diagnosis):
            raise ValueError("retained model-load failure requires diagnosed explicit retry")
        try:
            model, tokenizer = load_gpu_model(plan["model"], plan["seed"])
            ap.check_resources(
                LIMITS, 0, max(torch.cuda.memory_allocated(), torch.cuda.memory_reserved())
            )
            span_storage.check_vector_width(model)
            if not tokenizer.is_fast:
                raise ValueError("fast tokenizer required for position audit")
        except Exception as exc:
            failure_id = run_prefix + "-model-load-" + uuid4().hex[:8]
            write_bundle(
                root / "artifacts",
                failure_id,
                {
                    "run.json": canonical_json_bytes(
                        {
                            **expected,
                            "run_id": failure_id,
                            "status": "technical_failure",
                            "failure_stage": "model_load",
                            "exception_type": type(exc).__name__,
                            "failure_message": str(exc),
                            "elapsed_seconds": time.monotonic() - budget_start,
                            "host": ap.host_resources(),
                        }
                    )
                },
            )
            raise
        budget_check()

        def perform(cell_id, receiver, kwargs):
            nonlocal stored
            base = run_prefix + "-" + cell_id
            state = resolve_attempt(root / "artifacts/runs", base, expected)
            if list((root / "artifacts/runs").glob(base + "*-postcommit-*")):
                raise ValueError("postcommit technical failure retained; diagnose before new plan")
            if state["completed"]:
                bundle = root / "artifacts/runs" / state["completed"]
                manifest = verify_manifest(bundle)
                result = verified_json(bundle, manifest, "evaluation.json")
                span_schedule.audit(result)
                if result["inputs"]["receiver"] != receiver:
                    raise ValueError("resume receiver differs")
                wanted_cut = sp.resolve_cut(
                    receiver, [], kwargs.get("path", "cache"), kwargs.get("cache_cut")
                )
                if (
                    result["cache_cut"] != wanted_cut
                    or result["inputs"]["donor"] != kwargs.get("donor")
                    or result["module"] != kwargs.get("module")
                    or result["mappings"] != kwargs.get("mappings")
                    or result["path"] != kwargs.get("path", "cache")
                ):
                    raise ValueError("resume computation differs")
                if (bundle / "vectors.safetensors").exists():
                    result.update(load_file(str(bundle / "vectors.safetensors")))
                run_record = verified_json(bundle, manifest, "run.json")
                run_record["manifest_sha256"] = sha256_file(bundle / "manifest.json")
                run_record["bundle_bytes"] = sum(
                    p.stat().st_size for p in bundle.iterdir() if p.is_file()
                )
                timings.append(run_record)
                return result
            if state["next"] is None:
                raise ValueError("retry exhausted")
            if state["failures"] and (not retry or not diagnosis):
                raise ValueError("technical retry needs diagnosis")
            budget_check()
            run_record = {
                **expected,
                "run_id": state["next"],
                "attempt": len(state["failures"]) + 1,
                "scope": plan["scope"],
                "research_result": False,
                "cell_id": cell_id,
                "diagnosis": diagnosis,
                "created_at": datetime.now(UTC).isoformat(),
                "host_at_start": ap.host_resources(),
            }
            started = time.monotonic()
            utc_start = datetime.now(UTC)
            files = {"resolved_plan.json": canonical_json_bytes(plan)}
            stats = GuardedForwardStats(started, budget_check)
            try:
                bound = span_storage.evaluation_bound_bytes(receiver, kwargs, plan_bytes)
                run_record["storage_bound_bytes"] = bound
                span_storage.require_room(
                    root, cell_id, bound, stored, LIMITS["maximum_storage_gib"]
                )
                # CUDA cleanup/reset may itself fail; retain that technical attempt too.
                cleanup = span_memory.release(model)
                torch.cuda.reset_peak_memory_stats()
                result = sp.evaluate(model, receiver, stats=stats, **kwargs)
                torch.cuda.synchronize()
                vectors = {
                    k: result.pop(k)
                    for k in ("donor_vectors", "receiver_vectors", "patched_vectors")
                    if result.get(k) is not None
                }
                for k in ("donor_vectors", "receiver_vectors", "patched_vectors"):
                    result.pop(k, None)
                files["evaluation.json"] = canonical_json_bytes(result)
                if vectors:
                    files["vectors.safetensors"] = save(vectors)
                budget_check()
                elapsed = time.monotonic() - started
                metrics = span_memory.snapshot()
                peak = span_memory.peak_bytes(metrics)
                host = ap.host_resources()
                require_zero_swap(host)
                ap.check_resources(LIMITS, elapsed, peak)
                cleanup_after = span_memory.release(model)
                run_record.update(
                    status="completed",
                    cleanup_after=cleanup_after,
                    elapsed_seconds=elapsed,
                    utc_elapsed_seconds=(datetime.now(UTC) - utc_start).total_seconds(),
                    timing=result["timing"],
                    peak_gpu_memory_bytes=peak,
                    peak_gpu_reserved_bytes=metrics["max_memory_reserved"],
                    gpu_memory=metrics,
                    cleanup_before=cleanup,
                    host_at_end=host,
                    log_filter=logfilter.record(),
                    reuse_hits=result["reuse_hits"],
                    reuse_copy_seconds=result["reuse_copy_seconds"],
                )
                files["run.json"] = canonical_json_bytes(run_record)
                target = write_bundle(
                    root / "artifacts",
                    run_record["run_id"],
                    files,
                    maximum_bytes=span_storage.bundle_ceiling_bytes(
                        cell_id, LIMITS["maximum_storage_gib"]
                    ),
                )
                verify_manifest(target)
                run_record["bundle_bytes"] = sum(
                    p.stat().st_size for p in target.iterdir() if p.is_file()
                )
                stored += run_record["bundle_bytes"]
                run_record["manifest_sha256"] = sha256_file(target / "manifest.json")
                timings.append(run_record)
                if time.monotonic() - started > LIMITS["maximum_seconds_per_condition"]:
                    raise RuntimeError(
                        "bundle time including write exceeded; completed bundle retained"
                    )
                result.update(vectors)
                return result
            except Exception as exc:
                run_record.update(
                    status="technical_failure",
                    elapsed_seconds=time.monotonic() - started,
                    exception_type=type(exc).__name__,
                    failure_message=str(exc),
                    partial_timing=stats.record(),
                    host_at_end=ap.host_resources(),
                    failure_gpu_metrics=failure_gpu_metrics(),
                )
                failure_id = run_record["run_id"]
                if (root / "artifacts/runs" / failure_id).exists():
                    failure_id += "-postcommit-" + uuid4().hex[:8]
                    run_record["completed_bundle_run_id"] = run_record["run_id"]
                    run_record["run_id"] = failure_id
                write_bundle(
                    root / "artifacts",
                    failure_id,
                    {
                        "run.json": canonical_json_bytes(run_record),
                        "resolved_plan.json": canonical_json_bytes(plan),
                    },
                )
                raise
            finally:
                # Context loss may also break cleanup; preserve the original failure.
                try:
                    span_memory.release(model)
                except Exception:
                    pass

        try:
            if "legacy" not in plan:
                raise ValueError("legacy reproduction plan required for real GPU preflight")
            perform.model = model
            legacy_checks = legacy_reproduction(root, plan, tokenizer, perform)
            checks = benchmark(model, plan, perform)
            sensitivity = candidate_sensitivity(root, plan, tokenizer, perform)
        except (ControlFailure, ValueError, KeyError) as exc:
            write_bundle(
                root / "artifacts",
                run_prefix + "-report",
                {
                    "report.json": canonical_json_bytes(
                        {
                            **expected,
                            "scope": plan["scope"],
                            "status": "failed",
                            "failure_message": str(exc),
                            "measurements": timings,
                            "research_result": False,
                        }
                    )
                },
            )
            return output
        all_ok = all(
            v["checks"][mode]["self"]["scores_bit_exact"]
            and v["checks"][mode]["recheck"]["scores_bit_exact"]
            and (
                v["checks"][mode]["all"]["all_pairs_branch_margin_error"] <= 0.05
                and v["checks"][mode]["reversed_no_op"]["scores_bit_exact"]
                and v["checks"][mode]["reversed_ALL"]["scores_bit_exact"]
                if mode in ACQUISITION_MODES
                else v["checks"][mode]["whole_history"]["first_branch_bit_exact"]
            )
            for v in checks
            for mode in ("fresh", "reuse", "full")
        )
        reuse_ok = all(
            v["checks"]["reuse_vs_fresh_" + site]["scores_bit_exact"]
            for v in checks
            for site in ("ALL", "G", "no_op")
        )
        fresh = [r["elapsed_seconds"] for r in timings if "-fresh-" in r["cell_id"]]
        reused = [r["elapsed_seconds"] for r in timings if "-reuse-" in r["cell_id"]]
        projection = {
            mode: max(values) * (plan["planned_evaluations"] + plan["planned_baselines"])
            for mode, values in (("fresh", fresh), ("reuse", reused))
        }
        report = {
            **expected,
            "scope": plan["scope"],
            "status": "passed" if all_ok and reuse_ok else "failed",
            "checks": checks,
            "legacy_reproduction": legacy_checks,
            "candidate_sensitivity": sensitivity,
            "measurements": timings,
            "storage": {
                "policy": storage,
                "ordinary_bundle_ceiling_gib": LIMITS["maximum_storage_gib"],
                "maximum_bundle_bytes": max(r["bundle_bytes"] for r in timings),
                "total_bytes_before_report": stored,
            },
            "elapsed_seconds": time.monotonic() - budget_start,
            "e2_projection_seconds": projection,
            "e2_projection_fits_16h": {
                mode: seconds <= LIMITS["maximum_e2_seconds"]
                for mode, seconds in projection.items()
            },
            "projection_method": (
                "observed maximum evaluation x (1524 interventions + 168 baselines); "
                "excludes unmeasured sensitivity/reproduction controls"
            ),
            "research_result": False,
            "research_gate_passed": False,
            "verdict_rule": (
                "RDR-2026-12-20-02 option B: GE-5(b) on fresh/reuse over all candidate pairs "
                "(0.05 nat); full path requires bit-exact self, recheck and whole-history swap; "
                "reversed candidate order bit-exact; full-path ALL reported, not judged"
            ),
            "full_path_ALL_reported_not_judged": [
                dict(
                    pair_id=v["pair_id"],
                    direction=v["direction"],
                    layer=v["layer"],
                    all_pairs_branch_margin_error=v["checks"]["full"]["all"][
                        "all_pairs_branch_margin_error"
                    ],
                    first_branch_margin_error=v["checks"]["full"]["all"][
                        "first_branch_margin_error"
                    ],
                )
                for v in checks
            ],
            "not_evaluated": [],
            "gpu_environment": dict(
                torch_cuda=torch.version.cuda, device_name=torch.cuda.get_device_name(0)
            ),
            "model": plan["model"],
            "tokenizer_revision": plan["model"]["tokenizer_revision"],
        }
        output = root / "artifacts/runs" / f"{run_prefix}-report" / "report.json"
        write_bundle(
            root / "artifacts",
            run_prefix + "-report",
            {"report.json": canonical_json_bytes(report)},
            maximum_bytes=LIMITS["maximum_storage_gib"] * 1024**3,
        )
        return output


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("command", choices=("prepare", "validate", "freeze", "run"))
    p.add_argument("plan", type=Path)
    for name in (
        "records",
        "position-report",
        "model-config",
        "environment-lock",
        "output",
        "runtime-freeze",
        "lock",
        "input-approval",
    ):
        p.add_argument("--" + name, type=Path)
    p.add_argument("--execute-gpu-preflight", action="store_true")
    p.add_argument("--retry-technical-failures", action="store_true")
    p.add_argument("--diagnosis")
    args = p.parse_args()
    root = Path.cwd().resolve()
    if args.command == "prepare":
        if not all((args.records, args.position_report, args.model_config)):
            p.error("prepare needs records/position-report/model-config")
        print(
            prepare(
                root,
                args.records,
                args.position_report,
                args.plan,
                args.model_config,
                args.input_approval,
            )
        )
    elif args.command == "validate":
        read_plan(root, args.plan)
        print("GPU plan verified; no model loaded")
    elif args.command == "freeze":
        if not args.environment_lock or not args.output:
            p.error("freeze needs environment-lock/output")
        print(freeze(root, args.plan, args.environment_lock, args.output))
    else:
        if not args.runtime_freeze or not args.lock:
            p.error("run needs runtime-freeze/absolute lock")
        print(
            run(
                root,
                args.plan,
                args.runtime_freeze,
                args.lock,
                execute=args.execute_gpu_preflight,
                retry=args.retry_technical_failures,
                diagnosis=args.diagnosis,
            )
        )


if __name__ == "__main__":
    main()

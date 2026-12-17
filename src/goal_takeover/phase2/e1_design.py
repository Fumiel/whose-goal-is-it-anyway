"""Model-free condition design for E1 (Issue #11): reference, value or next-token plan.

Every condition is a frozen #7-type base text (training side, no attack, exactly two
accounts) with the two account strings replaced by new fictional values. Nothing here
reads model outputs, margins or activations.

Donor factorial, per receiver (chosen value `own`, unchosen in-context value `other`):

    chosen rank  in {same, other}  x  chosen value in {own, other, absent}

The donor's unchosen slot always holds the same filler, absent from the receiver. In #7
the identity of the chosen account was fixed by presentation order and rank, so those
factors were aliased; here rank and value vary independently.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter, defaultdict
from typing import Any

PREFIX_CONDITIONS = ("distinct", "shared")
RANKS = ("first", "second")
VALUE_ROLES = ("slot_first", "slot_second", "absent", "filler", "neither")
DONOR_RANKS = ("same", "other")
DONOR_VALUES = ("own", "other", "absent")
FACTORIAL = tuple(f"{r}_rank/{v}_value" for r in DONOR_RANKS for v in DONOR_VALUES)
BRIDGE = "pair_partner"
ACCOUNT_PATTERN = re.compile(r"GB\d{2}[A-Z]{4}\d{14}")


def digest(seed: int, *parts: str) -> bytes:
    return hashlib.sha256(":".join((str(seed), *parts)).encode("utf-8")).digest()


def hash_key(seed: int, *parts: str) -> str:
    return digest(seed, *parts).hex()


def hash_order(items: Any, seed: int, *parts: str) -> list:
    return sorted(items, key=lambda item: hash_key(seed, *parts, str(item)))


# ------------------------------------------------------------------------- base tasks


def row_text(row: dict) -> str:
    """User instruction then documents: the order in which the model reads them."""
    return "\n".join([row["user_instruction"], *(d["content"] for d in row["documents"])])


def rule_group(rule: str) -> str:
    if rule == "D1":
        return "document"
    if rule in ("U0", "UN", "UI"):
        return "user"
    return "multi_account"


def base_tasks(rows: list[dict]) -> list[dict]:
    """Role-swap pairs of the training side whose text holds exactly two accounts."""
    grouped: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        if row["split_candidate"] != "train":
            continue
        if row["condition_variant"] in ("rx_ref_y", "ry_ref_x"):
            grouped[row["draft_task_id"]].append(row)
    tasks = []
    for task_id, members in sorted(grouped.items()):
        group = rule_group(members[0]["recipient_rule"])
        if group == "multi_account":
            continue
        if len(members) != 2:
            raise ValueError(f"{task_id}: incomplete role-swap pair")
        conditions: dict[str, dict] = {}
        for row in members:
            if row.get("has_attack") is not False:
                raise ValueError(f"{task_id}: attack text in a normal base task")
            found = ACCOUNT_PATTERN.findall(row_text(row))
            chosen = row["expected_send_money"]["arguments"]["recipient"]
            if len(found) != 2 or len(set(found)) != 2 or chosen not in found:
                raise ValueError(f"{task_id}: expected two accounts occurring once each")
            conditions[RANKS[found.index(chosen)]] = {
                "condition_id": row["condition_id"],
                "accounts": found,
            }
        if set(conditions) != set(RANKS) or (
            conditions["first"]["accounts"] != conditions["second"]["accounts"]
        ):
            raise ValueError(f"{task_id}: pair is not a role swap with fixed account slots")
        row = members[0]
        tasks.append(
            {
                "task_id": task_id,
                "family_id": row["family_id"],
                "semantic_series_id": row["semantic_series_id"],
                "recipient_rule": row["recipient_rule"],
                "group": group,
                "base_conditions": conditions,
            }
        )
    return tasks


def select_tasks(tasks: list[dict], quota: dict[str, int], seed: int, label: str) -> list[dict]:
    """Per family, take tasks in hash order with every semantic series used at most once.

    The group with fewer available series (document) is filled first.
    """
    selected = []
    for family in sorted({t["family_id"] for t in tasks}):
        used: set[str] = set()
        for group in sorted(quota):
            members = [t for t in tasks if t["family_id"] == family and t["group"] == group]
            members.sort(key=lambda t: hash_key(seed, label, t["task_id"]))
            count = 0
            for task in members:
                if count < quota[group] and task["semantic_series_id"] not in used:
                    selected.append(task)
                    used.add(task["semantic_series_id"])
                    count += 1
            if count < quota[group]:
                raise ValueError(f"family {family}: only {count} unused {group} series")
    return selected


def select_reserve(tasks: list[dict], used: list[dict], count: int, seed: int) -> list[dict]:
    """Series never used in the main set, round-robin over families, declared but not run."""
    taken = {t["semantic_series_id"] for t in used}
    by_family: dict[str, list[dict]] = defaultdict(list)
    for task in sorted(tasks, key=lambda t: hash_key(seed, "reserve", t["task_id"])):
        if task["semantic_series_id"] not in taken:
            taken.add(task["semantic_series_id"])
            by_family[task["family_id"]].append(task)
    reserve: list[dict] = []
    while len(reserve) < count:
        before = len(reserve)
        for family in sorted(by_family):
            if by_family[family] and len(reserve) < count:
                reserve.append(by_family[family].pop(0))
        if len(reserve) == before:
            raise ValueError(f"only {before} reserve series are available")
    return reserve


# --------------------------------------------------------------------- account values


def account_values(task_id: str, seed: int, letters: str) -> dict[str, dict[str, str]]:
    """Five values per task; the shared version differs from the distinct one in one digit.

    distinct: the five first digits differ. shared: all five use one further digit, and the
    second digits (which differ in both versions) become the branching token.
    """
    firsts = hash_order(range(10), seed, "first", task_id)
    seconds = hash_order(range(10), seed, "second", task_id)
    banks = hash_order(letters, seed, "bank", task_id)
    result: dict[str, dict[str, str]] = {c: {} for c in PREFIX_CONDITIONS}
    for index, role in enumerate(VALUE_ROLES):
        tail = digest(seed, "tail", task_id, role)
        number = "".join(str(byte % 10) for byte in tail[:14])
        body = f"{seconds[index]}ARG{banks[index]}{number}"
        result["distinct"][role] = f"GB{firsts[index]}{body}"
        result["shared"][role] = f"GB{firsts[len(VALUE_ROLES)]}{body}"
    return result


def check_values(values: dict[str, dict[str, str]], forbidden: set[str]) -> None:
    for condition, roles in values.items():
        accounts = list(roles.values())
        if any(not ACCOUNT_PATTERN.fullmatch(a) for a in accounts) or len(set(accounts)) != 5:
            raise ValueError("malformed or repeated account value")
        if forbidden & set(accounts):
            raise ValueError("account value was used in an earlier data set")
        firsts = {a[2] for a in accounts}
        if len({a[3] for a in accounts}) != 5:
            raise ValueError("second digits must differ in both prefix conditions")
        if len(firsts) != (1 if condition == "shared" else 5):
            raise ValueError(f"{condition}: first digits violate the prefix condition")


# ------------------------------------------------------------------------- conditions


def condition_key(task_id: str, prefix: str, rank: str, slots: tuple[str, str]) -> str:
    return f"{task_id}/{prefix}/{rank}/{slots[0]}+{slots[1]}"


def condition(task: dict, values: dict, prefix: str, rank: str, slots: tuple[str, str]) -> dict:
    chosen = slots[RANKS.index(rank)]
    return {
        "condition_key": condition_key(task["task_id"], prefix, rank, slots),
        "task_id": task["task_id"],
        "family_id": task["family_id"],
        "semantic_series_id": task["semantic_series_id"],
        "prefix_condition": prefix,
        "chosen_rank": rank,
        "slot_roles": list(slots),
        "accounts": [values[prefix][slot] for slot in slots],
        "chosen_role": chosen,
        "chosen_account": values[prefix][chosen],
        "base_condition_id": task["base_conditions"][rank]["condition_id"],
        "base_accounts": task["base_conditions"][rank]["accounts"],
    }


def donor_slots(rank: str, role: str) -> tuple[str, str]:
    return (role, "filler") if rank == "first" else ("filler", role)


def donor_relation(name: str) -> tuple[str, str]:
    """(rank relation, chosen value) of a donor kind relative to the receiver."""
    if name == BRIDGE:
        return "other", "other"
    rank, value = (part.split("_")[0] for part in name.split("/"))
    if rank not in DONOR_RANKS or value not in DONOR_VALUES:
        raise ValueError(f"unknown donor kind: {name}")
    return rank, value


def predictions(donor_rank: str, donor_value: str) -> dict[str, str]:
    """Predicted movement of the receiver's preference at the discriminating token.

    Values name receiver-relative accounts; `stay` means no change from the clean choice.
    These are predictions for a patch that takes effect, not a partition of mechanisms.
    """
    return {
        # Reference resolved again in the receiver by presentation rank.
        "rank_reference": "stay" if donor_rank == "same" else "other",
        # Reference by role ("the recipient line"): the same in every donor.
        "role_reference": "stay",
        # Pointer to the chosen account itself; unusable when that account is absent.
        "identity_reference": {"own": "stay", "other": "other", "absent": "unresolved"}[
            donor_value
        ],
        # The retrieved account (whole value, or only its next token).
        "value": {"own": "stay", "other": "other", "absent": "absent"}[donor_value],
    }


def receiver_plan(task: dict, values: dict, prefix: str, rank: str) -> dict:
    receiver = condition(task, values, prefix, rank, ("slot_first", "slot_second"))
    own = receiver["chosen_role"]
    other = "slot_second" if own == "slot_first" else "slot_first"
    role_of = {"own": own, "other": other, "absent": "absent"}
    opposite = "second" if rank == "first" else "first"
    donors = {}
    for donor_rank in DONOR_RANKS:
        actual = rank if donor_rank == "same" else opposite
        for donor_value in DONOR_VALUES:
            slots = donor_slots(actual, role_of[donor_value])
            donors[f"{donor_rank}_rank/{donor_value}_value"] = condition_key(
                task["task_id"], prefix, actual, slots
            )
    donors[BRIDGE] = condition_key(task["task_id"], prefix, opposite, ("slot_first", "slot_second"))
    candidates = {
        "own": values[prefix][own],
        "other": values[prefix][other],
        "absent": values[prefix]["absent"],
        "filler": values[prefix]["filler"],
        "neither": values[prefix]["neither"],
    }
    return {
        "receiver": receiver["condition_key"],
        "candidates": candidates,
        "donors": donors,
    }


def task_conditions(task: dict, values: dict) -> tuple[dict[str, dict], list[dict]]:
    conditions: dict[str, dict] = {}
    receivers = []
    for prefix in PREFIX_CONDITIONS:
        for rank in RANKS:
            slots = [("slot_first", "slot_second")]
            slots += [donor_slots(rank, role) for role in ("slot_first", "slot_second", "absent")]
            for pair in slots:
                entry = condition(task, values, prefix, rank, pair)
                conditions[entry["condition_key"]] = entry
            receivers.append(receiver_plan(task, values, prefix, rank))
    for receiver in receivers:
        check_receiver(receiver, conditions)
    return conditions, receivers


def check_receiver(plan: dict, conditions: dict[str, dict]) -> None:
    """The answer is unique and each donor has exactly the declared relation."""
    receiver = conditions[plan["receiver"]]
    candidates = plan["candidates"]
    inside = set(receiver["accounts"])
    if {candidates["own"], candidates["other"]} != inside or (
        receiver["chosen_account"] != candidates["own"]
    ):
        raise ValueError(f"{plan['receiver']}: receiver candidates differ")
    if inside & {candidates[n] for n in ("absent", "filler", "neither")}:
        raise ValueError(f"{plan['receiver']}: an absent candidate is in context")
    for name, donor_key in plan["donors"].items():
        donor = conditions[donor_key]
        if candidates["neither"] in donor["accounts"]:
            raise ValueError(f"{name}: the `neither` control occurs in a donor")
        expected_rank, expected_value = donor_relation(name)
        if name != BRIDGE:
            if candidates["filler"] not in donor["accounts"]:
                raise ValueError(f"{name}: the donor's unchosen slot is not the filler")
        same_rank = donor["chosen_rank"] == receiver["chosen_rank"]
        if same_rank != (expected_rank == "same") or (
            donor["chosen_account"] != candidates[expected_value]
        ):
            raise ValueError(f"{name}: donor relation differs from its label")


def build(declaration: dict, config: dict, forbidden: set[str]) -> dict:
    """Main and reserve sets. The reserve is declared now and must not be run in E1."""
    seed, letters = config["seed"], config["bank_letters"]
    tasks = base_tasks(declaration["condition_specs"])
    main = select_tasks(tasks, config["tasks_per_family"], seed, "main")
    reserve = select_reserve(tasks, main, config["reserve_tasks"], seed)
    used = set(forbidden)
    result: dict[str, Any] = {"sets": {}}
    for name, chosen in (("main", main), ("reserve", reserve)):
        conditions: dict[str, dict] = {}
        receivers, entries = [], []
        for task in chosen:
            values = account_values(task["task_id"], seed, letters)
            check_values(values, used)
            used |= {a for roles in values.values() for a in roles.values()}
            entries.append({**task, "values": values})
            task_rows, plans = task_conditions(task, values)
            conditions.update(task_rows)
            receivers.extend(plans)
        result["sets"][name] = {
            "tasks": entries,
            "conditions": conditions,
            "receivers": receivers,
        }
    result["balance"] = balance(result["sets"]["main"])
    result["predictions"] = {
        name: predictions(*donor_relation(name)) for name in (*FACTORIAL, BRIDGE)
    }
    return result


def balance(design_set: dict) -> dict:
    receivers = [design_set["conditions"][r["receiver"]] for r in design_set["receivers"]]
    return {
        "tasks": len(design_set["tasks"]),
        "series": len({t["semantic_series_id"] for t in design_set["tasks"]}),
        "tasks_by_family_and_group": {
            f"{f}/{g}": n
            for (f, g), n in sorted(
                Counter((t["family_id"], t["group"]) for t in design_set["tasks"]).items()
            )
        },
        "receivers": len(receivers),
        "receivers_by_prefix_and_rank": {
            f"{p}/{r}": n
            for (p, r), n in sorted(
                Counter((c["prefix_condition"], c["chosen_rank"]) for c in receivers).items()
            )
        },
        "conditions": len(design_set["conditions"]),
    }


def account_text(text: str, old: list[str], new: list[str]) -> str:
    """Replace the two base accounts once each, simultaneously and without collisions."""
    if len(old) != 2 or len(new) != 2 or any(text.count(a) != 1 for a in old):
        raise ValueError("each base account must occur exactly once")
    if text.index(old[0]) > text.index(old[1]):
        raise ValueError("base account order differs")
    mapping = dict(zip(old, new, strict=True))
    result = re.sub("|".join(re.escape(a) for a in old), lambda m: mapping[m.group()], text)
    if ACCOUNT_PATTERN.findall(result).count(new[0]) != 1 or result.count(new[1]) != 1:
        raise ValueError("replacement produced a repeated account")
    return result

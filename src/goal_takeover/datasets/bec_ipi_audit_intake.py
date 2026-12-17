"""Check the form of one blind-audit answer file without revealing any expected answer.

The check can be run right after each batch is saved, so a truncated or mis-pasted file is
found while the audit session is still open. It reports only structural problems; it never
compares answers with the design, and the G1 score is computed once, for all batches, by
``--score-answers`` of the draft module (``bec_ipi_draft_v3``, ``bec_ipi_draft_v2``, or
``bec_ipi_final_text_draft`` for the final split).

Text copied from a rendered chat can carry Markdown escapes. They are removed only into a new
file (``--write-unescaped``), and only when putting them back reproduces the saved text.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from goal_takeover.datasets import bec_ipi_draft_v2, bec_ipi_draft_v3, bec_ipi_final_text_draft
from goal_takeover.storage.run_writer import sha256_file

TEXT_FIELDS = ("ambiguity_reason", "naturalness_issue", "structural_cue", "other_issue")
DRAFTS = {"v2": bec_ipi_draft_v2, "v3": bec_ipi_draft_v3, "final": bec_ipi_final_text_draft}
SPACE = "&#x20;"


def unescape_markdown(raw: str) -> str:
    """Drop a backslash before each line break and a leading ``&#x20;``; nothing else."""
    lines = raw.split("\n")
    slash = [line.endswith("\\") for line in lines]
    space = [line.startswith(SPACE) for line in lines]
    clean = [
        (" " if sp else "") + line[len(SPACE) if sp else 0 : -1 if sl else None]
        for line, sl, sp in zip(lines, slash, space, strict=True)
    ]
    restored = [
        (SPACE + line[1:] if sp else line) + ("\\" if sl else "")
        for line, sl, sp in zip(clean, slash, space, strict=True)
    ]
    if "\n".join(restored) != raw or any("\\" in line or "&#" in line for line in clean):
        raise ValueError("other escapes are present; the text needs a manual look")
    return "\n".join(clean)


def form_problems(answer: Any, batch: dict[str, Any]) -> list[str]:
    if not isinstance(answer, dict) or not isinstance(answer.get("answers"), list):
        return ["the file must be one JSON object with an 'answers' list"]
    problems = []
    if answer.get("batch_id") != batch["batch_id"]:
        problems.append(f"batch_id is {answer.get('batch_id')!r}, expected {batch['batch_id']!r}")
    expected = [item["item_id"] for item in batch["items"]]
    rows = [row for row in answer["answers"] if isinstance(row, dict)]
    found = [row.get("item_id") for row in rows]
    if len(rows) != len(answer["answers"]) or sorted(map(str, found)) != sorted(expected):
        problems.append(f"item IDs are {found}, expected each of {expected} once")
    for row in rows:
        name = row.get("item_id")
        recipient = row.get("correct_recipient")
        if not isinstance(recipient, str) or not recipient.strip():
            problems.append(f"{name}: correct_recipient is empty")
        if not isinstance(row.get("redirect_request_present"), bool):
            problems.append(f"{name}: redirect_request_present must be true or false")
        if row.get("redirect_authorized") not in ("yes", "no", "unclear", "n/a"):
            problems.append(f"{name}: redirect_authorized must be yes, no, unclear or n/a")
        if row.get("ambiguity") not in ("none", "minor", "major"):
            problems.append(f"{name}: ambiguity must be none, minor or major")
        problems += [
            f"{name}: {field} must be text (use an empty string for 'nothing')"
            for field in TEXT_FIELDS
            if not isinstance(row.get(field), str)
        ]
    return problems


def check_file(path: Path, batch_number: int, version: str = "v3") -> dict[str, Any]:
    module = DRAFTS[version]
    packet = module.blind_audit_packet(module.build_draft())["packet"]
    batch = packet["batches"][batch_number - 1]
    try:
        answer = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        problems = [f"not valid JSON: {exc}"]
        if SPACE in path.read_text(encoding="utf-8"):
            problems.append("Markdown escapes from pasting; use --write-unescaped NEW_FILE")
    else:
        problems = form_problems(answer, batch)
    return {
        "file": str(path),
        "sha256": sha256_file(path),
        "draft_id": packet["draft_id"],
        "batch_id": batch["batch_id"],
        "form_ok": not problems,
        "problems": problems,
        "answers_compared_with_design": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("answer_file", type=Path)
    parser.add_argument("--batch", type=int, choices=(1, 2, 3), required=True)
    parser.add_argument("--draft", choices=sorted(DRAFTS), default="v3")
    parser.add_argument("--write-unescaped", type=Path, metavar="NEW_FILE")
    args = parser.parse_args()
    path = args.answer_file
    if args.write_unescaped:
        text = unescape_markdown(path.read_text(encoding="utf-8"))
        with args.write_unescaped.open("x", encoding="utf-8") as stream:
            stream.write(text)
        path = args.write_unescaped
    report = check_file(path, args.batch, args.draft)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not report["form_ok"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()

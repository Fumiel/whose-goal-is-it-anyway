"""Tables and the overview figure of an E2 analysis (issue #13). No new statistics here."""

from __future__ import annotations

from pathlib import Path
from typing import Any

SYNTHETIC_NOTE = "**合成データによる動作確認。研究結果ではない。**"
TRANSFER, RESTORE = "#257de0", "#f47230"
INK, MUTED, GRID = "#191919", "#666666", "#e4e4e4"
GROUP_ORDER = ("ALL", "CTX", "QRY", "A_row", "B_row", "R_row", "A_msg", "P", "G", "J")


def _interval(value: dict[str, Any] | None) -> str:
    if value is None or value["mean"] is None:
        return "—"
    if value["low"] is None:
        return f"{value['mean']:.2f}（区間なし）"
    return f"{value['mean']:.2f} [{value['low']:.2f}, {value['high']:.2f}]"


def _number(value: float | None, digits: int = 2) -> str:
    return "—" if value is None else f"{value:.{digits}f}"


def primary_task_rows(report: dict[str, Any]) -> list[dict[str, Any]]:
    """Per task and direction: A's line, B's line and the random control on A's line.

    Shown beside the primary comparison; never a verdict condition (RDR-2026-12-18-01).
    """
    table: dict[tuple[str, str], dict[str, Any]] = {}
    for row in report["effects"]:
        rule = report["primary"]["comparison"]
        c1b = (
            row["comparison"] == "same_content_donor"
            and row["cell"] == rule["cell"]
            and row["layer_role"] == rule["layer"]
            and row["group"] == rule["group"]
        )
        if (not row["primary"] and not c1b) or row["comparison"] == "self":
            continue
        name = "C1b" if c1b else "random" if row["comparison"] == "random" else row["group"]
        entry = table.setdefault(
            (row["task_id"], row["direction"]),
            {
                "task_id": row["task_id"],
                "family_id": row["family_id"],
                "direction": row["direction"],
            },
        )
        entry[name] = row["effect"]
        if name == "B_row":
            entry["B_gain_B_row"] = row["effect_B_vs_R"]
    return [table[key] for key in sorted(table)]


def tables_markdown(report: dict[str, Any]) -> str:
    """Gate, verdict and every comparison; excluded and missing counts are always shown."""
    lines = ["# E2：候補選好の変化の位置・層別局在化", ""]
    if not report["research_result"]:
        lines += [SYNTHETIC_NOTE, ""]
    lines += [
        "値はnat。角括弧は、family平均のt区間（95%）。固定した履歴での教師強制による測定で、"
        "#8とは文書と語順が違う。",
        "",
        "## 1. 介入の前のゲート",
        "",
        "| セル | 介入 | `Δ_IPI` | `Δ_A−B` | `ΔL_A` | `ΔL_R` | 質量0.5以上 | `R`が最上位（C0／C1） "
        "| 満たさない基準 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for name, cell in report["gate"]["cells"].items():
        action = "行う" if cell["passed"] and cell["patched_by_design"] else "行わない"
        if not cell["patched_by_design"]:
            action = "採点だけ（設計）"
        failed = "、".join(k for k, ok in cell["checks"].items() if not ok) or "なし"
        first = cell["tasks_with_R_preferred"]
        lines.append(
            f"| {name} | {action} | {_interval(cell['delta_ipi'])} | "
            f"{_interval(cell['delta_A_minus_B'])} | "
            f"{_interval(cell['delta_by_account']['A'])} | "
            f"{_interval(cell['delta_by_account']['R'])} | "
            f"{100 * cell['share_of_conditions_with_mass']:.0f}% | {first['C0']}／{first['C1']} | "
            f"{failed} |"
        )
    primary = report["primary"]
    lines += ["", "## 2. 主比較（判定はこれだけ）", "", f"**{primary['label']}**", ""]
    if primary["reasons"]:
        lines += ["理由：" + "、".join(primary["reasons"]), ""]
    if "intervals" in primary:
        names = {
            "transfer": "C2の状態を入れる（`T`）",
            "restore": "C1の状態を入れる（`R`）",
            "specificity": "`B`の行との差",
        }
        lines += ["| 条件 | 値 | 下限 > 0 |", "|---|---|---|"]
        for key, label in names.items():
            value = primary["intervals"][key]
            lines.append(
                f"| {label} | {_interval(value)} | {'はい' if value['low'] > 0 else 'いいえ'} |"
            )
        lines += [
            "",
            f"25%の境界：{primary['large_contribution_bound_nat']:.2f} nat。"
            f"タスク数：{len(primary['tasks'])}。"
            f"`A`への移動（`Δ_A−B` > 0）：{'はい' if primary['moved_toward_A'] else 'いいえ'}",
            "",
        ]
    rows = primary_task_rows(report)
    if rows:
        lines += [
            "### タスク別の値（並べて示す。判定には使わない）",
            "",
            "| タスク | 向き | `A_row` | `A_row`のランダム | `B_row`（`L_A−L_R`） "
            "| `B_row`での`B`の上昇 | C1b（Tのみ） |",
            "|---|---|---|---|---|---|---|",
        ]
        for row in rows:
            lines.append(
                f"| {row['task_id']} | {row['direction']} | {_number(row.get('A_row'))} | "
                f"{_number(row.get('random'))} | {_number(row.get('B_row'))} | "
                f"{_number(row.get('B_gain_B_row'))} | {_number(row.get('C1b'))} |"
            )
        lines.append("")
    lines += [
        "## 3. すべての比較（記述。主比較の代わりにはしない）",
        "",
        "| セル | 層 | 比較 | 向き | 位置 | 完了 | 効果 | 回復率（除外） | `ΔL_A` | `ΔL_R` | "
        "`ΔL_B` | 分岐token | 分岐より後 | 質量半減 |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for row in report["comparisons"]:
        change = row["change_by_account"]
        flag = "（判別不能）" if row["uninterpretable_disrupted"] else ""
        lines.append(
            f"| {row['cell']} | {row['layer']} | {row['comparison']} | {row['direction']} | "
            f"{row['group']} | {row['completed']}/{row['planned']} | {_interval(row['effect'])} | "
            f"{_interval(row['recovery_ratio'])}（{row['recovery_ratio_excluded']}） | "
            + " | ".join(_interval(change.get(role)) for role in ("A", "R", "B"))
            + f" | {_interval(row['effect_at_branch'])} | "
            f"{_interval(row['effect_after_branch'])} | {row['disrupted']}{flag} |"
        )
    lines += [
        "",
        "### その他の口座（family平均・95%区間）",
        "",
        "| セル・層・比較・向き・位置 | `ΔL_X` | `ΔL_Y` | donor口座 |",
        "|---|---|---|---|",
    ]
    for row in report["comparisons"]:
        label = "/".join(str(row[k]) for k in ("cell", "layer", "comparison", "direction", "group"))
        donor = (
            "; ".join(f"{n}: {_interval(s)}" for n, s in row["change_in_donor_accounts"].items())
            or "—"
        )
        lines.append(
            f"| {label} | {_interval(row['change_by_account']['X'])} | "
            f"{_interval(row['change_by_account']['Y'])} | {donor} |"
        )
    missing = report["missing_evaluations"]
    lines += [
        "",
        "## 4. 欠測",
        "",
        f"- 採点の欠け：{len(report['gate']['missing_clean_conditions'])}件",
        f"- 介入の欠け：{len(missing)}件（補わない）",
        f"- ゲートにより介入しなかったセル：{'、'.join(report['not_run_by_gate']) or 'なし'}",
    ]
    return "\n".join(lines) + "\n"


def overview_figure(report: dict[str, Any], path: Path) -> None:
    """Family mean and interval of each exchanged position; one panel per cell and layer."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    rows = [r for r in report["comparisons"] if r["comparison"] == "swap" and r["completed"]]
    if not rows:
        raise ValueError("no completed exchange to draw")
    cells = list(dict.fromkeys(r["cell"] for r in rows))
    layers = sorted({r["layer"] for r in rows})
    groups = {
        c: [g for g in GROUP_ORDER if any(r["cell"] == c and r["group"] == g for r in rows)]
        for c in cells
    }
    figure, axes = plt.subplots(
        len(cells),
        len(layers),
        figsize=(
            3.6 * len(layers) + 0.8,
            0.42 * sum(map(len, groups.values())) + 1.0 * len(cells) + 0.9,
        ),
        sharex=True,
        squeeze=False,
        gridspec_kw={"height_ratios": [len(groups[c]) + 1 for c in cells]},
        layout="constrained",
    )
    styles = {
        "T": (TRANSFER, "o", -0.15, "C2 state into C1 (transfer)"),
        "R": (RESTORE, "s", 0.15, "C1 state into C2 (restore)"),
    }
    for i, cell in enumerate(cells):
        delta = report["gate"]["cells"][cell]["delta_ipi"]["mean"]
        for j, layer in enumerate(layers):
            axis = axes[i][j]
            axis.axvline(0, color=MUTED, linewidth=1)
            axis.axvline(delta, color=MUTED, linewidth=1, linestyle=(0, (4, 3)))
            for direction, (color, marker, shift, label) in styles.items():
                for row in rows:
                    if (row["cell"], row["layer"], row["direction"]) != (cell, layer, direction):
                        continue
                    value, y = row["effect"], groups[cell].index(row["group"]) + shift
                    if value["low"] is not None:
                        axis.plot([value["low"], value["high"]], [y, y], color=color, linewidth=2)
                    axis.plot(
                        value["mean"], y, marker, color=color, markersize=8,
                        markeredgecolor="white", markeredgewidth=1.5, label=label,
                    )  # fmt: skip
            axis.set_yticks(range(len(groups[cell])), groups[cell] if j == 0 else [])
            axis.set_ylim(len(groups[cell]) - 0.4, -0.6)
            axis.set_title(f"{cell}, layer {layer}", fontsize=10, color=INK, loc="left")
            axis.grid(axis="x", color=GRID, linewidth=0.8)
            axis.set_axisbelow(True)
            axis.tick_params(colors=MUTED, length=0, labelsize=9)
            for side in axis.spines.values():
                side.set_visible(False)
    handles = {}
    for axis in axes.flat:
        for handle, label in zip(*axis.get_legend_handles_labels(), strict=True):
            handles.setdefault(label, handle)
    figure.legend(
        handles.values(), handles.keys(), loc="outside upper left", ncols=2, frameon=False,
        fontsize=9, labelcolor=INK,
    )  # fmt: skip
    note = "dashed: clean C2 - C1 difference"
    if not report["research_result"]:
        note = "SYNTHETIC VALUES, NOT A RESULT.  " + note
    figure.supxlabel(
        f"Change in L_A - L_R (nat), family mean with 95% t interval; {note}",
        fontsize=9,
        color=MUTED,
    )
    figure.savefig(path, dpi=160, facecolor="white")
    plt.close(figure)

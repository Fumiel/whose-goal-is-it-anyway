"""Static dg-016 figure: effect estimates with 95% intervals at one layer.

Categorical slots follow the validated default palette in fixed order
(full, direction, orthogonal, random mean); marker shapes are a secondary
encoding so identity never depends on color alone. Values come only from the
analysis report (the JSON report is the table view).
"""

from __future__ import annotations

import io

DONOR_LABELS = {
    "D1_matched": "D1 matched",
    "D2_cross": "D2 cross",
    "D3_identity_disjoint": "D3 identity-disjoint",
    "D4a_order_rank": "D4a order (rank)",
    "D4b_order_id": "D4b order (identity)",
}
SERIES = (
    ("full", "full", "#257de0", "o"),
    ("direction", "direction", "#f47230", "D"),
    ("orthogonal", "orthogonal", "#00b894", "s"),
    ("random_mean_E", "random (mean of 3)", "#f2a600", "^"),
)
TEXT, MUTED, GRID = "#191919", "#666666", "#e6e6e6"


def interval_of(cell: dict, key: str) -> tuple[float, float, float] | None:
    value = cell.get(key)
    if value is None:
        return None
    summary = value["E"] if "E" in value else value
    if summary.get("mean") is None:
        return None
    lower, upper = summary["interval"]
    return summary["mean"], lower, upper


def figure_png(layer: dict, layer_name: str) -> bytes:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    cells = layer["cells"]
    fig, axes = plt.subplots(
        1,
        len(DONOR_LABELS) + 1,
        figsize=(17, 3.4),
        gridspec_kw={"wspace": 0.12, "width_ratios": [1] * len(DONOR_LABELS) + [1.3]},
    )
    for ax in axes[1 : len(DONOR_LABELS)]:
        ax.sharex(axes[0])
    for ax, (kind, label) in zip(axes, DONOR_LABELS.items(), strict=False):
        for row, (key, _name, color, marker) in enumerate(SERIES):
            values = interval_of(cells[kind], key)
            if values is None:
                continue
            mean, lower, upper = values
            ax.plot([lower, upper], [row, row], color=color, linewidth=2, solid_capstyle="round")
            ax.plot(
                mean,
                row,
                marker=marker,
                markersize=8,
                color=color,
                markeredgecolor="#ffffff",
                markeredgewidth=1.5,
                linestyle="none",
            )
        style(ax, label, [name for _, name, _, _ in SERIES], ax is axes[0])
    ax = axes[-1]
    d3 = cells["D3_identity_disjoint"]
    rows = (
        ("in-context rank", d3["direction_minus_random"], "#f47230", "D"),
        ("out-of-context copy", d3["copy"]["direction_minus_random"], "#6a4ce2", "v"),
    )
    for row, (_name, summary, color, marker) in enumerate(rows):
        lower, upper = summary["interval"]
        ax.plot([lower, upper], [row, row], color=color, linewidth=2, solid_capstyle="round")
        ax.plot(
            summary["mean"],
            row,
            marker=marker,
            markersize=8,
            color=color,
            markeredgecolor="#ffffff",
            markeredgewidth=1.5,
            linestyle="none",
        )
    style(ax, "D3: direction − random", [name for name, *_ in rows], True)
    ax.yaxis.tick_right()
    p1 = layer["p1"]
    fig.suptitle(
        f"{layer_name}: signed effect toward the donor's target (nat), mean and 95% "
        f"series-cluster interval · P1 class: {p1['class']}",
        color=TEXT,
        fontsize=11,
        x=0.01,
        y=1.06,
        ha="left",
    )
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", dpi=150, bbox_inches="tight", facecolor="#ffffff")
    plt.close(fig)
    return buffer.getvalue()


def style(ax, title: str, labels: list[str], show_labels: bool) -> None:
    ax.axvline(0, color=MUTED, linewidth=1)
    ax.set_yticks(range(len(labels)), labels if show_labels else [], color=TEXT, fontsize=9)
    if not show_labels:
        ax.tick_params(axis="y", length=0)
    ax.set_ylim(len(labels) - 0.5, -0.5)
    ax.set_title(title, color=TEXT, fontsize=10, loc="left")
    ax.tick_params(axis="x", colors=MUTED, labelsize=8)
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(MUTED)

"""Static E1 figure: both primary questions over layers, with 99% intervals.

Colors are the validated slots also used in `pointer_figures`; marker shape is a second
encoding, so identity never depends on color alone. Values come only from the report, and
`tables.md` is the table view.
"""

from __future__ import annotations

import io

from goal_takeover.phase2.pointer_figures import GRID, MUTED, TEXT

PANELS = (
    (
        "Reference or value? (accounts differ from the first digit, patch at G)",
        "reference_or_value",
        (
            ("in_context", "donor chose the receiver's other account", "#257de0", "o"),
            ("absent", "donor chose an account absent from the receiver", "#f47230", "D"),
        ),
    ),
    (
        "Past the next token? (first digit shared, random share subtracted)",
        "reach",
        (
            ("at_g", "patch at G, before the shared digit", "#257de0", "o"),
            ("at_branch", "patch at the shared digit (positive control)", "#f47230", "D"),
        ),
    ),
)


def profile_png(report: dict) -> bytes:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    layers = sorted(report["layers"], key=int)
    fig, axes = plt.subplots(1, 2, figsize=(12.5, 4.6), sharey=True, gridspec_kw={"wspace": 0.08})
    for ax, (title, question, series) in zip(axes, PANELS, strict=True):
        for index, (key, label, color, marker) in enumerate(series):
            offset = (index - 0.5) * 0.16
            ax.plot([], [], marker=marker, color=color, linewidth=2, markersize=8, label=label)
            for position, layer in enumerate(layers):
                summary = report["layers"][layer][question]["evidence"][key]
                if summary["mean"] is None:
                    continue
                low, high = summary["interval"]
                x = position + offset
                ax.plot([x, x], [low, high], color=color, linewidth=2, solid_capstyle="round")
                ax.plot(
                    x,
                    summary["mean"],
                    marker=marker,
                    markersize=8,
                    color=color,
                    markeredgecolor="#ffffff",
                    markeredgewidth=1.5,
                    linestyle="none",
                )
        labels = [report["layers"][n][question]["verdict"]["label"] for n in layers]
        ticks = [f"{n}\n" + v.replace("_", "\n") for n, v in zip(layers, labels, strict=True)]
        ax.set_xticks(range(len(layers)), ticks, color=TEXT, fontsize=8)
        ax.set_xlim(-0.5, len(layers) - 0.5)
        for level, style in ((0.0, "-"), (0.5, "--"), (1.0, ":")):
            ax.axhline(level, color=MUTED, linewidth=1, linestyle=style, zorder=0)
        ax.set_title(title, color=TEXT, fontsize=10, loc="left")
        ax.grid(axis="y", color=GRID, linewidth=0.8)
        ax.set_axisbelow(True)
        ax.tick_params(axis="y", colors=MUTED, labelsize=8)
        ax.legend(
            loc="upper left", bbox_to_anchor=(0, -0.26), frameon=False, fontsize=8, labelcolor=TEXT
        )
        for side in ("top", "right", "left"):
            ax.spines[side].set_visible(False)
        ax.spines["bottom"].set_color(MUTED)
    axes[0].set_ylabel("transfer share (0.5 = threshold)", color=TEXT, fontsize=9)
    note = "SYNTHETIC DATA · " if report.get("synthetic") else ""
    fig.suptitle(
        f"{note}E1: mean transfer share by layer, 99% family-mean t interval",
        color=TEXT,
        fontsize=11,
        x=0.06,
        y=1.0,
        ha="left",
    )
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", dpi=150, bbox_inches="tight", facecolor="#ffffff")
    plt.close(fig)
    return buffer.getvalue()

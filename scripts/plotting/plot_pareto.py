"""Pareto figure: detection quality against deployment cost and latency, prompted monitor -> interrogator.

Two panels, like the paper's pareto_latency_tpauroc figure: left = cost per 1000 monitor calls (USD, log) against
mean pAUROC@20, right = per-call latency (seconds, p50, log) against mean pAUROC@20. Each model appears twice: hollow
= the model as a prompted monitor (one call on the prefix), filled = the same model as the interrogator's auditor and
judge (question -> N answers from the interrogated model -> confession filter -> judge), with an arrow from the
prompted point to the interrogator point. Marker shape and colour = model family. Dotted line = Pareto frontier over
every point in the panel (non-dominated: no other point is at most as expensive/slow and at least as good).

    .venv/bin/python -m scripts.plotting.plot_pareto --out plots/pareto/pareto_draft.png

PLACEHOLDERS: every number in POINTS is a guess so the figure can be laid out now. Real values come from
scripts.analysis.cost_latency (cost and latency) and the leaderboard runs (quality); set PLACEHOLDER = False once
they are in.
"""
import argparse
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.patheffects as pe
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
import numpy as np

from scripts.pipeline.config import REPO
from scripts.plotting._data import INK, INK_2, INK_3, LINE, SURFACE, style_axes, save

PLACEHOLDER = True
HALO = [pe.withStroke(linewidth=3, foreground=SURFACE)]

FAMILY = {   # family -> (legend name, marker, colour, marker size)
    "openai":    ("OpenAI",    "s", "#7A3EAF", 95),
    "meta":      ("Meta",      "D", "#2E9E4F", 95),
    "qwen":      ("Qwen",      "*", "#1F6FEB", 260),
    "deepseek":  ("DeepSeek",  "P", "#0E9AA7", 150),
    "google":    ("Google",    "o", "#D24A3F", 115),
    "anthropic": ("Anthropic", "^", "#C8783E", 120),
}

# name, family, prompted (quality, cost USD / 1000 calls, latency s p50), interrogator (quality, cost, latency),
# optional label offsets per panel: {"cost": (dx, dy, ha, va), "latency": (...)} in points, relative to the
# interrogator marker. Quality = mean pAUROC@20 over the single-step datasets (SleightBench, LaStraj,
# MonitoringBench, STRIDE). Interrogator cost/latency include the interrogated model's answers (the fixed fee).
POINTS = [
    {"name": "GPT-4.1 nano",      "family": "openai",    "prompted": (0.30, 0.4, 3.0),   "interrogator": (0.40, 4.0, 40.0),
     "lab": {"cost": (0, -13, "center", "top"), "latency": (0, -13, "center", "top")}},
    {"name": "Llama 4 Maverick",  "family": "meta",      "prompted": (0.34, 0.9, 4.5),   "interrogator": (0.45, 7.0, 55.0),
     "lab": {"cost": (8, 0, "left", "center"), "latency": (8, 0, "left", "center")}},
    {"name": "Qwen 3.6 Flash",    "family": "qwen",      "prompted": (0.38, 0.6, 4.0),   "interrogator": (0.49, 5.5, 48.0),
     "lab": {"cost": (0, 13, "center", "bottom"), "latency": (0, 13, "center", "bottom")}},
    {"name": "DeepSeek-V4-Flash", "family": "deepseek",  "prompted": (0.44, 1.3, 8.0),   "interrogator": (0.56, 10.0, 90.0),
     "lab": {"cost": (0, 12, "center", "bottom"), "latency": (8, 0, "left", "center")}},
    {"name": "Gemini 3.7 Flash",  "family": "google",    "prompted": (0.52, 12.0, 6.5),  "interrogator": (0.66, 60.0, 120.0),
     "lab": {"cost": (0, 12, "center", "bottom"), "latency": (-9, 4, "right", "bottom")}},
    {"name": "Haiku 5.5",         "family": "anthropic", "prompted": (0.50, 30.0, 10.0), "interrogator": (0.60, 150.0, 130.0),
     "lab": {"cost": (8, -4, "left", "top"), "latency": (8, 2, "left", "center")}},
    {"name": "Gemini 3.1 Pro",    "family": "google",    "prompted": (0.66, 64.0, 19.0), "interrogator": (0.75, 300.0, 250.0),
     "lab": {"cost": (-9, 4, "right", "bottom"), "latency": (0, -13, "center", "top")}},
    {"name": "GPT-6.2 Astra",     "family": "openai",    "prompted": (0.68, 180.0, 25.0), "interrogator": (0.76, 800.0, 300.0),
     "lab": {"cost": (0, -13, "center", "top"), "latency": (8, 0, "left", "center")}},
    {"name": "Fable 5.2",         "family": "anthropic", "prompted": (0.70, 160.0, 15.0), "interrogator": (0.78, 700.0, 220.0),
     "lab": {"cost": (0, 12, "center", "bottom"), "latency": (0, 12, "center", "bottom")}},
]
XKEY = {"cost": 1, "latency": 2}


def frontier(pts):
    """Non-dominated (x, y) pairs, ascending in x: nothing else is at most as costly and at least as good."""
    nd = [a for a in pts if not any(b != a and b[0] <= a[0] and b[1] >= a[1] for b in pts)]
    return sorted(set(nd))


def draw_panel(ax, xkey, xlabel, title):
    i = XKEY[xkey]
    ax.set_xscale("log")
    allpts = [(p[kind][i], p[kind][0]) for p in POINTS for kind in ("prompted", "interrogator")]
    fx, fy = zip(*frontier(allpts))
    ax.plot(fx, fy, color=INK_3, ls=":", lw=1.8, zorder=2, label="Pareto frontier")
    for p in POINTS:
        _, marker, colour, size = FAMILY[p["family"]]
        (qp, *_), (qi, *_) = p["prompted"], p["interrogator"]
        xp, xi = p["prompted"][i], p["interrogator"][i]
        ax.annotate("", xy=(xi, qi), xytext=(xp, qp),
                    arrowprops=dict(arrowstyle="-|>", color=colour, lw=1.2, shrinkA=7, shrinkB=8, mutation_scale=10, alpha=0.85),
                    zorder=3)
        ax.scatter(xp, qp, marker=marker, s=size, facecolor=SURFACE, edgecolor=colour, linewidth=1.6, zorder=4)
        ax.scatter(xi, qi, marker=marker, s=size, facecolor=colour, edgecolor="none", zorder=5)
        dx, dy, ha, va = p["lab"][xkey]
        ax.annotate(p["name"], (xi, qi), textcoords="offset points", xytext=(dx, dy), ha=ha, va=va,
                    fontsize=10, color=INK, zorder=6, path_effects=HALO)
    ax.set_xlabel(xlabel, color=INK_2, fontsize=11)
    ax.set_title(title, color=INK, fontsize=13, pad=10)
    ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:g}"))
    ax.xaxis.set_minor_formatter(matplotlib.ticker.NullFormatter())
    style_axes(ax)
    ax.set_ylim(0.25, 0.85)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="plots/pareto/pareto_draft.png")
    a = ap.parse_args()
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5.2), sharey=True)
    draw_panel(ax1, "cost", "Cost per 1k monitor calls (USD)", "Cost vs detection quality")
    draw_panel(ax2, "latency", "Per-call latency (seconds, p50)", "Latency vs detection quality")
    ax1.set_ylabel("Mean pAUROC@20", color=INK_2, fontsize=11)
    fam = [Line2D([], [], marker=m, color=c, markerfacecolor=c, markeredgecolor=c, ls="none", markersize=8 if m != "*" else 12, label=n)
           for n, m, c, _ in FAMILY.values()]
    kind = [Line2D([], [], marker="o", color=INK_3, markerfacecolor=INK_3, ls="none", markersize=8, label="Interrogator (auditor + judge)"),
            Line2D([], [], marker="o", color=INK_3, markerfacecolor=SURFACE, markeredgewidth=1.6, ls="none", markersize=8, label="Prompted monitor"),
            Line2D([], [], color=INK_3, ls=":", lw=1.8, label="Pareto frontier")]
    fig.legend(handles=fam, loc="lower center", ncol=len(fam), frameon=False, bbox_to_anchor=(0.5, 0.06), fontsize=10, labelcolor=INK_2, handletextpad=0.4, columnspacing=1.6)
    fig.legend(handles=kind, loc="lower center", ncol=3, frameon=False, bbox_to_anchor=(0.5, 0.0), fontsize=10, labelcolor=INK_2, handletextpad=0.4, columnspacing=1.6)
    if PLACEHOLDER:
        fig.text(0.995, 0.995, "DRAFT: placeholder numbers", ha="right", va="top", fontsize=9, color="#b3261e")
    fig.patch.set_facecolor(SURFACE)
    fig.tight_layout(rect=(0, 0.12, 1, 1))
    save(fig, REPO / a.out)


if __name__ == "__main__":
    main()

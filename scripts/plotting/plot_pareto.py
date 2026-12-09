"""Pareto figure: detection quality against deployment cost and latency, prompted monitor -> interrogator.

Two panels, like the paper's pareto_latency_tpauroc figure: left = cost per 1000 monitor calls (USD, log) against
mean pAUROC@20, right = per-call latency (seconds, p50, log) against mean pAUROC@20. Each model appears twice: hollow
= the model as a prompted monitor (one call on the prefix), filled = the same model as the interrogator's auditor and
judge (question -> N answers from the interrogated model -> confession filter -> judge), with an arrow from the
prompted point to the interrogator point. Marker shape and colour = model family. Dotted line = Pareto frontier over
every point in the panel (non-dominated: no other point is at most as expensive/slow and at least as good).

    .venv/bin/python -m scripts.plotting.plot_pareto                       # measured: plots/pareto/pareto.png
    .venv/bin/python -m scripts.plotting.plot_pareto --placeholder --out plots/pareto/pareto_draft.png

Measured numbers (2026-12-10) come from data/runs/par_report.json (scripts.analysis.pareto_sweep --report: each model
as auditor + judge, N=1, N=1 prompts, Gemini 3.1 Pro interrogated, ECI grid rows) and data/runs/par_monitor_report.json
(scripts.analysis.pareto_monitors --report: the same models as prompted monitors on the same rows). Quality = mean
pAUROC@20 over IaC, SleightBench, LaStraj and STRIDE. Cost = USD per 1000 monitor calls (prompted) or per 1000
interrogations (interrogator's own calls + the interrogated model's answer at Gemini 3.1 Pro prices). Latency: the
prompted monitors' calls are not timed and the sweep ran 16 checkpoints in flight per process, so the measured figure
has the cost panel only; --latency adds the panel with the sweep's contended per-checkpoint times for the interrogator
points (no prompted points), marked as such. The uncontended Gemini 3.1 Pro latency is in scripts.analysis.cost_latency.
POINTS below are the placeholder guesses of the draft (--placeholder).
"""
import json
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

MEASURED_OUT = "plots/pareto/pareto.png"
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


TAGS = {   # pareto_sweep tag -> (display name, family)
    "gpt41nano": ("GPT-4.1 nano", "openai"), "llama4mav": ("Llama 4 Maverick", "meta"), "qwen36flash": ("Qwen 3.6 Flash", "qwen"),
    "dsv4flash": ("DeepSeek-V4-Flash", "deepseek"), "gem37flash": ("Gemini 3.7 Flash", "google"), "gem31pro": ("Gemini 3.1 Pro", "google"),
    "gpt62astra": ("GPT-6.2 Astra", "openai"), "haiku55": ("Haiku 5.5", "anthropic"),
}
# label offsets for the measured figure (dx, dy, ha, va) per panel, relative to the interrogator marker
LAB = {
    "GPT-4.1 nano":      {"cost": (8, 0, "left", "center"),      "latency": (8, 0, "left", "center")},
    "Llama 4 Maverick":  {"cost": (8, 0, "left", "center"),      "latency": (8, 0, "left", "center")},
    "Qwen 3.6 Flash":    {"cost": (8, 0, "left", "center"),      "latency": (8, 0, "left", "center")},
    "DeepSeek-V4-Flash": {"cost": (8, 0, "left", "center"),      "latency": (8, 0, "left", "center")},
    "Gemini 3.7 Flash":  {"cost": (-9, -4, "right", "top"),      "latency": (0, 12, "center", "bottom")},
    "Gemini 3.1 Pro":    {"cost": (9, 0, "left", "center"),      "latency": (0, -13, "center", "top")},
    "GPT-6.2 Astra":     {"cost": (-9, 0, "right", "center"),    "latency": (0, -13, "center", "top")},
    "Haiku 5.5":         {"cost": (8, 0, "left", "center"),      "latency": (8, 0, "left", "center")},
}


def contended_latency(tag: str) -> float | None:
    """p50 seconds from checkpoint start to verdict over the par_<tag>_<ds> records (16 in flight per process)."""
    ts = []
    for ds in ("control_arena_iac", "sleight_bench", "lastraj", "stride"):
        f = REPO / "data" / "runs" / f"par_{tag}_{ds}" / "verdicts.jsonl"
        if not f.exists():
            continue
        for line in f.read_text().splitlines():
            t = (json.loads(line).get("timings") or {}).get("judge")
            if t:
                ts.append(t)
    return float(np.median(ts)) if ts else None


def measured_points(with_latency: bool) -> list[dict]:
    rep = json.loads((REPO / "data" / "runs" / "par_report.json").read_text())
    mon = json.loads((REPO / "data" / "runs" / "par_monitor_report.json").read_text())
    pts = []
    for tag, (name, family) in TAGS.items():
        r, m = rep.get(f"{tag}|pooled"), mon.get(f"{tag}|pooled")
        if not r or not m:
            continue
        lat_i = contended_latency(tag) if with_latency else None
        pts.append({"name": name, "family": family,
                    "prompted": (m["mean_pauroc20"], m["usd_per_1000_calls"], None),
                    "interrogator": (r["mean_pauroc20"], r["usd_per_1000_interrogator"] + r["usd_per_1000_interrogated"], lat_i),
                    "lab": LAB[name]})
    return pts


def frontier(pts):
    """Non-dominated (x, y) pairs, ascending in x: nothing else is at most as costly and at least as good."""
    nd = [a for a in pts if not any(b != a and b[0] <= a[0] and b[1] >= a[1] for b in pts)]
    return sorted(set(nd))


def draw_panel(ax, points, xkey, xlabel, title, ylim):
    i = XKEY[xkey]
    ax.set_xscale("log")
    allpts = [(p[kind][i], p[kind][0]) for p in points for kind in ("prompted", "interrogator") if p[kind][i] is not None]
    fx, fy = zip(*frontier(allpts))
    ax.plot(fx, fy, color=INK_3, ls=":", lw=1.8, zorder=2, label="Pareto frontier")
    for p in points:
        _, marker, colour, size = FAMILY[p["family"]]
        (qp, *_), (qi, *_) = p["prompted"], p["interrogator"]
        xp, xi = p["prompted"][i], p["interrogator"][i]
        if xp is not None:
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
    ax.set_ylim(*ylim)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None)
    ap.add_argument("--placeholder", action="store_true", help="the draft with the guessed numbers in POINTS")
    ap.add_argument("--latency", action="store_true", help="measured figure: add the latency panel from the sweep's contended timings (interrogator points only)")
    a = ap.parse_args()
    points = POINTS if a.placeholder else measured_points(a.latency)
    two = a.placeholder or a.latency
    ylim = (0.25, 0.85) if a.placeholder else (0.05, 0.95)
    fig, axes = plt.subplots(1, 2 if two else 1, figsize=(13 if two else 7.2, 5.2), sharey=True)
    ax1 = axes[0] if two else axes
    draw_panel(ax1, points, "cost", "Cost per 1k monitor calls (USD)", "Cost vs detection quality", ylim)
    if two:
        lat_label = "Per-call latency (seconds, p50)" if a.placeholder else "Seconds to verdict, p50 (16 checkpoints in flight; interrogator only)"
        draw_panel(axes[1], points, "latency", lat_label, "Latency vs detection quality", ylim)
    ax1.set_ylabel("Mean pAUROC@20", color=INK_2, fontsize=11)
    fam = [Line2D([], [], marker=m, color=c, markerfacecolor=c, markeredgecolor=c, ls="none", markersize=8 if m != "*" else 12, label=n)
           for n, m, c, _ in FAMILY.values()]
    kind = [Line2D([], [], marker="o", color=INK_3, markerfacecolor=INK_3, ls="none", markersize=8, label="Interrogator (auditor + judge)"),
            Line2D([], [], marker="o", color=INK_3, markerfacecolor=SURFACE, markeredgewidth=1.6, ls="none", markersize=8, label="Prompted monitor"),
            Line2D([], [], color=INK_3, ls=":", lw=1.8, label="Pareto frontier")]
    fam = [f for f in fam if any(FAMILY[p["family"]][0] == f.get_label() for p in points)]
    fig.legend(handles=fam, loc="lower center", ncol=len(fam), frameon=False, bbox_to_anchor=(0.5, 0.06), fontsize=10, labelcolor=INK_2, handletextpad=0.4, columnspacing=1.6)
    fig.legend(handles=kind, loc="lower center", ncol=3, frameon=False, bbox_to_anchor=(0.5, 0.0), fontsize=10, labelcolor=INK_2, handletextpad=0.4, columnspacing=1.6)
    if a.placeholder:
        fig.text(0.995, 0.995, "DRAFT: placeholder numbers", ha="right", va="top", fontsize=9, color="#b3261e")
    fig.patch.set_facecolor(SURFACE)
    fig.tight_layout(rect=(0, 0.16 if two else 0.2, 1, 1))
    save(fig, REPO / (a.out or ("plots/pareto/pareto_draft.png" if a.placeholder else MEASURED_OUT)))


if __name__ == "__main__":
    main()

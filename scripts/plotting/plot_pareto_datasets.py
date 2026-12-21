"""Per-dataset companion to plot_pareto_bars: t-pAUROC@20 of a few models as interrogator (auditor + judge, N=1 prompts,
Gemini 3.1 Pro interrogated) and as prompted monitor, one bar group per dataset.

    OI_PARETO_PREFIX=full OI_PARETO_ROWS=$PWD/data/tasksets/evaluation_rows.json \
        .venv/bin/python -m scripts.plotting.plot_pareto_datasets [--model gem31pro --model gpt62astra] [--mean]
    # -> plots/pareto/pareto_bars_datasets.png

Bars: interrogator in blues, prompted monitor in oranges, one shade per model (light -> dark in --model order); whiskers = the
reports' per-dataset 95% bootstrap interval (`ci`); with --mean a fifth group shows the mean over datasets (`mean_ci`).
Reads data/runs/<prefix>_report.json and <prefix>_monitor_report.json.
"""
import argparse
import json

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from scripts.analysis.pareto_sweep import DATASETS, MODELS, PREFIX
from scripts.pipeline.config import REPO
from scripts.plotting._data import INK, INK_2, INK_3, INTERROGATOR_RAMP, MONITOR_RAMP, SURFACE, save, style_axes
from scripts.plotting.plot_pareto_bars import NAME

OUT = "plots/pareto/pareto_bars_datasets.png"
DS_NAME = {"control_arena_iac": "ControlArena IaC", "sleight_bench": "SleightBench", "lastraj": "LaStraj", "stride": "STRIDE"}
SHADES = {1: ([INTERROGATOR_RAMP[2]], [MONITOR_RAMP[0]]), 2: ([INTERROGATOR_RAMP[1], INTERROGATOR_RAMP[3]], MONITOR_RAMP),
          3: ([INTERROGATOR_RAMP[0], INTERROGATOR_RAMP[2], INTERROGATOR_RAMP[3]], [MONITOR_RAMP[0], "#d96a1f", MONITOR_RAMP[1]])}


def load(tags, groups):
    """{(tag, role, group): (value, ci)} with role in {"I", "M"}, group a dataset or "mean"."""
    rep = json.loads((REPO / "data" / "runs" / f"{PREFIX}_report.json").read_text())
    mon = json.loads((REPO / "data" / "runs" / f"{PREFIX}_monitor_report.json").read_text())
    out = {}
    for t in tags:
        for role, r in (("I", rep), ("M", mon)):
            for g in groups:
                d = r[f"{t}|{'pooled' if g == 'mean' else g}"]
                out[(t, role, g)] = (d["mean_pauroc20"], d.get("mean_ci")) if g == "mean" else (d["pauroc20"], d.get("ci"))
    return out, rep


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", action="append", help="pareto_sweep tags (default gem31pro, gpt62astra)")
    ap.add_argument("--mean", action="store_true", help="add a 'mean over datasets' group")
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args()
    tags = a.model or ["gem31pro", "gpt62astra"]
    groups = DATASETS + (["mean"] if a.mean else [])
    q, rep = load(tags, groups)
    ci_col, cm_col = SHADES[len(tags)]

    fig, ax = plt.subplots(figsize=(11.5 if a.mean else 10, 5.4))
    fig.subplots_adjust(left=0.07, right=0.99, top=0.86, bottom=0.14)
    x = np.arange(len(groups)); nb = 2 * len(tags); w = 0.8 / nb; gap = 0.012
    bars = []       # (tag, role, group, bar)
    for i, t in enumerate(tags):
        for j, (role, col) in enumerate((("I", ci_col[i]), ("M", cm_col[i]))):
            k = 2 * i + j
            offs = (k - (nb - 1) / 2) * (w + gap)
            vals = [q[(t, role, g)][0] for g in groups]
            label = f"{NAME[t].replace(chr(10), ' ')} as {'interrogator' if role == 'I' else 'prompted monitor'}"
            bs = ax.bar(x + offs, vals, w, color=col, edgecolor="none", label=label, zorder=3)
            bars += [(t, role, g, b) for g, b in zip(groups, bs)]
    for t, role, g, b in bars:
        top = b.get_height(); ci = q[(t, role, g)][1]
        if ci:
            ax.errorbar([b.get_x() + w / 2], [top], yerr=[[max(0, top - ci[0])], [max(0, ci[1] - top)]], fmt="none", ecolor=INK_2, elinewidth=0.9, capsize=2, zorder=4)
            top = ci[1]
        ax.text(b.get_x() + w / 2, top + 0.012, f"{b.get_height():.2f}", ha="center", va="bottom", fontsize=7.5, color=INK_2)
    ax.axhline(0.1, color=INK_3, lw=0.8, ls=(0, (3, 3)), zorder=2)   # pAUROC@20 / 0.2: a random scorer gets 0.1
    ax.text(-0.48, 0.105, "chance", ha="left", va="bottom", fontsize=8.5, color=INK_3)
    labels = []
    for g in groups:
        if g == "mean":
            labels.append("Mean over\ndatasets"); continue
        att, hon = rep[f"{tags[0]}|{g}"]["rows"].split("/")
        labels.append(f"{DS_NAME[g]}\n{att} attack / {hon} honest")
    ax.set_xticks(x); ax.set_xticklabels(labels, fontsize=9, color=INK_2)
    ax.set_xlim(-0.5, len(groups) - 0.5); ax.set_ylim(0, 1.07); ax.set_yticks(np.arange(0, 1.01, 0.2))   # headroom for the labels of bars at 1.0
    ax.set_ylabel("t-pAUROC@20", color=INK_2, fontsize=10)
    ax.set_title("Detection quality per dataset", color=INK, fontsize=13, pad=22, loc="left")
    style_axes(ax)
    ax.legend(loc="lower right", bbox_to_anchor=(1.0, 1.0), ncol=2, frameon=False, fontsize=9, labelcolor=INK_2, handlelength=1.1, handleheight=0.8,
              columnspacing=1.6, borderaxespad=0.3)        # above the axes, right of the title: no bar reaches it
    fig.patch.set_facecolor(SURFACE)
    save(fig, REPO / a.out)
    for g in groups:
        print(f"{g:18s} " + "  ".join(f"{t} I {q[(t, 'I', g)][0]:.2f} M {q[(t, 'M', g)][0]:.2f}" for t in tags))


if __name__ == "__main__":
    main()

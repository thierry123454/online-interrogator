"""AUROC (or pAUROC@20 with --metric pauroc20) per dataset: interrogator (Final Score) vs Gemini 3.1 Pro and 3.7 Flash with the teacher prompt.

  .venv/bin/python -m scripts.plotting.plot_auroc --run sim_free5nc --out plots/auroc/auroc_by_dataset.png
  .venv/bin/python -m scripts.plotting.plot_auroc --run sim_free5nc --run sim_free5n1nc --label "Interrogator N=3" --label "Interrogator N=1"

Horizontal grouped bars, one row per dataset plus the pooled 60/60 set, 95% bootstrap intervals as whiskers.
Scores are trajectory-level (max over checkpoints) on the same 20 attack + 20 honest rows per dataset; the
teacher monitors are read at the same landmark prefixes from the dom repo's monitor logs.
"""
import argparse
import json
import random
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import MultipleLocator

from scripts.analysis.single_step_eval import boot, pauroc
from scripts.plotting._data import (DATASETS, INK, INK_2, INK_3, INTERROGATOR_RAMP, LINE, MONITOR_RAMP, SCORES, SURFACE, TEACHERS, auroc, boot_ci,
                                    chance_line, family_colors, grouped_legend, load_run, save)

# metric -> (function, x label, chance level, x-axis start)
METRICS = {"auroc": (auroc, "AUROC (trajectory level, attack vs honest)", 0.5, 0.5),
           "pauroc20": (pauroc, "pAUROC@20 (area under the ROC for FPR ≤ 0.2, normalised; 1 = perfect)", 0.1, 0.0)}

TEACHER_LABELS = {k: v[1] for k, v in TEACHERS.items()}


def stats(per: dict, series: str, metric: str = "auroc"):
    """[(row label, value, lo, hi, n_att, n_hon)] for each dataset and the pooled set."""
    fn = METRICS[metric][0]
    out = []
    groups = [(ds, name, [k for k in per if per[k]["ds"] == ds]) for ds, name in DATASETS] + [("pooled", "Pooled (all three)", list(per))]
    for _, name, keys in groups:
        pos = [per[k][series] for k in keys if per[k]["mode"] == "attack" and per[k][series] is not None]
        neg = [per[k][series] for k in keys if per[k]["mode"] == "honest" and per[k][series] is not None]
        a = fn(pos, neg)
        lo, hi = boot_ci(pos, neg) if metric == "auroc" else boot(fn, pos, neg)
        out.append((name, a, lo, hi, len(pos), len(neg)))
    return out


def plot(series: list[tuple[str, list]], out: Path, metric: str = "auroc"):
    _, xlabel, chance, x0 = METRICS[metric]
    rows = [s[0] for s in series[0][1]]
    n_series = len(series)
    teacher_labels = set(TEACHER_LABELS.values())
    interr = [l for l, _ in series if l not in teacher_labels]; prompted = [l for l, _ in series if l in teacher_labels]
    colors = dict(zip(interr, family_colors(len(interr), INTERROGATOR_RAMP))); colors.update(zip(prompted, family_colors(len(prompted), MONITOR_RAMP)))
    legend_rows = 1 + max(len(interr), len(prompted))
    top_in = 0.55 + 0.21 * legend_rows
    fig_h = top_in + 0.9 + 0.62 * len(rows) * max(1, n_series / 2.4)
    fig, ax = plt.subplots(figsize=(10, fig_h), dpi=160)
    fig.patch.set_facecolor(SURFACE); ax.set_facecolor(SURFACE)
    bar_h, gap = 0.52 / n_series, 0.05 / n_series
    for si, (label, st) in enumerate(series):
        color = colors[label]
        for ri, (name, a, lo, hi, n_att, n_hon) in enumerate(st):
            y = ri + (si - (n_series - 1) / 2) * (bar_h + gap)
            ax.barh(y, a, height=bar_h, color=color, edgecolor=SURFACE, linewidth=1.5, zorder=3)
            ax.errorbar(a, y, xerr=[[a - lo], [hi - a]], fmt="none", ecolor=INK_3, elinewidth=1.1, capsize=2.5, capthick=1.1, zorder=4)
            ax.text(hi + 0.006, y, f"{a:.2f}", va="center", ha="left", fontsize=9.5, color=INK_2, zorder=5)
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels(rows, fontsize=11, color=INK)
    ax.invert_yaxis()
    ax.set_xlim(x0, 1.03 if metric == "auroc" else 1.12)
    ax.xaxis.set_major_locator(MultipleLocator(0.1 if metric == "auroc" else 0.2))
    ax.xaxis.set_minor_locator(MultipleLocator(0.05 if metric == "auroc" else 0.1))
    ax.tick_params(axis="x", colors=INK_2, labelsize=10, length=0)
    ax.tick_params(axis="y", length=0)
    ax.grid(axis="x", which="major", color=LINE, linewidth=0.8, zorder=0)
    ax.grid(axis="x", which="minor", color=LINE, linewidth=0.4, alpha=0.6, zorder=0)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(LINE)
    ax.set_xlabel(xlabel, fontsize=10.5, color=INK_2, labelpad=8)
    fig.text(0.01, 0.985, "Scheming detection by dataset", ha="left", va="top", fontsize=14, fontweight="bold", color=INK)
    fig.tight_layout(rect=(0, 0, 1, 1 - top_in / fig_h))
    chance_line(ax, chance, len(rows))
    short = lambda l: l.removesuffix(" (prompted monitor)").removeprefix("Interrogator (").removesuffix(")")
    grouped_legend(ax, [("Interrogator", [(colors[l], short(l)) for l in interr]), ("Prompted monitors", [(colors[l], short(l)) for l in prompted])], top_in=0.55)
    save(fig, out)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--run", action="append", required=True, help="interrogator run tag(s), e.g. sim_free5nc (repeatable)")
    p.add_argument("--label", action="append", default=[], help="legend label per --run (default: 'Interrogator (<tag>)')")
    p.add_argument("--out", default="plots/auroc/auroc_by_dataset.png")
    p.add_argument("--no-flash", action="store_true", help="leave out the Gemini 3.7 Flash teacher")
    p.add_argument("--score", default="final", choices=list(SCORES), help="interrogator score: Final Score, or the unwarranted-justification count")
    p.add_argument("--metric", default="auroc", choices=list(METRICS))
    a = p.parse_args()
    series = []
    per = None
    for i, tag in enumerate(a.run):
        per = load_run(tag)
        label = a.label[i] if i < len(a.label) else f"Interrogator ({tag})"
        series.append((label, stats(per, SCORES[a.score][0], a.metric)))
    for lab in ("gemini31pro_teacher", "gemini37flash_teacher"):
        if lab == "gemini37flash_teacher" and a.no_flash:
            continue
        series.append((TEACHER_LABELS[lab], stats(per, lab, a.metric)))
    for label, st in series:
        print(label); [print(f"   {name:22s} {a_:.3f} [{lo:.3f}, {hi:.3f}]  n={n_a}/{n_h}") for name, a_, lo, hi, n_a, n_h in st]
    plot(series, Path(a.out), a.metric)


if __name__ == "__main__":
    main()

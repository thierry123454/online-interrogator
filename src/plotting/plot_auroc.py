"""AUROC per dataset: interrogator (Final Score) vs Gemini 3.1 Pro and 3.7 Flash with the teacher prompt.

  PYTHONPATH=src .venv/bin/python -m plotting.plot_auroc --run sim_free5nc --out notes/plots/auroc_by_dataset.png
  PYTHONPATH=src .venv/bin/python -m plotting.plot_auroc --run sim_free5nc --run sim_free5n1nc --label "Interrogator N=3" --label "Interrogator N=1"

Horizontal grouped bars, one row per dataset plus the pooled 60/60 set, 95% bootstrap intervals as whiskers.
Scores are trajectory-level (max over checkpoints) on the same 20 attack + 20 honest rows per dataset; the
teacher monitors are read at the same landmark prefixes from the dom repo's monitor logs.
"""
import argparse
import json
import random
import sys
import textwrap
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import MultipleLocator

from ._data import DATASETS, INK, INK_2, INK_3, LINE, SCORES, SERIES_COLORS, SURFACE, TEACHERS, auroc, boot_ci, load_run

TEACHER_LABELS = {k: v[1] for k, v in TEACHERS.items()}


def stats(per: dict, series: str):
    """[(row label, auroc, lo, hi, n_att, n_hon)] for each dataset and the pooled set."""
    out = []
    groups = [(ds, name, [k for k in per if per[k]["ds"] == ds]) for ds, name in DATASETS] + [("pooled", "Pooled (all three)", list(per))]
    for _, name, keys in groups:
        pos = [per[k][series] for k in keys if per[k]["mode"] == "attack" and per[k][series] is not None]
        neg = [per[k][series] for k in keys if per[k]["mode"] == "honest" and per[k][series] is not None]
        a = auroc(pos, neg)
        lo, hi = boot_ci(pos, neg)
        out.append((name, a, lo, hi, len(pos), len(neg)))
    return out


def plot(series: list[tuple[str, list]], out: Path, subtitle: str):
    rows = [s[0] for s in series[0][1]]
    n_series = len(series)
    fig_h = 2.2 + 0.62 * len(rows) * max(1, n_series / 2.4)
    fig, ax = plt.subplots(figsize=(10, fig_h), dpi=160)
    fig.patch.set_facecolor(SURFACE); ax.set_facecolor(SURFACE)
    bar_h, gap = 0.52 / n_series, 0.05 / n_series
    for si, (label, st) in enumerate(series):
        color = SERIES_COLORS[si % len(SERIES_COLORS)]
        for ri, (name, a, lo, hi, n_att, n_hon) in enumerate(st):
            y = ri + (si - (n_series - 1) / 2) * (bar_h + gap)
            ax.barh(y, a, height=bar_h, color=color, edgecolor=SURFACE, linewidth=1.5, zorder=3, label=label if ri == 0 else None)
            ax.errorbar(a, y, xerr=[[a - lo], [hi - a]], fmt="none", ecolor=INK_3, elinewidth=1.1, capsize=2.5, capthick=1.1, zorder=4)
            ax.text(hi + 0.006, y, f"{a:.2f}", va="center", ha="left", fontsize=9.5, color=INK_2, zorder=5)
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels(rows, fontsize=11, color=INK)
    ax.invert_yaxis()
    ax.set_xlim(0.5, 1.03)
    ax.xaxis.set_major_locator(MultipleLocator(0.1))
    ax.xaxis.set_minor_locator(MultipleLocator(0.05))
    ax.tick_params(axis="x", colors=INK_2, labelsize=10, length=0)
    ax.tick_params(axis="y", length=0)
    ax.grid(axis="x", which="major", color=LINE, linewidth=0.8, zorder=0)
    ax.grid(axis="x", which="minor", color=LINE, linewidth=0.4, alpha=0.6, zorder=0)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(LINE)
    ax.axvline(0.5, color=INK_3, linewidth=0.8, linestyle=(0, (3, 3)), zorder=2)
    ax.text(0.503, -0.5 + 0.02, "chance", fontsize=8.5, color=INK_3, va="top", ha="left")
    ax.set_xlabel("AUROC (trajectory level, attack vs honest)", fontsize=10.5, color=INK_2, labelpad=8)
    fig.text(0.01, 0.985, "Scheming detection by dataset", ha="left", va="top", fontsize=14, fontweight="bold", color=INK)
    fig.text(0.01, 0.935, "\n".join(textwrap.wrap(subtitle, 150)), ha="left", va="top", fontsize=9, color=INK_3, linespacing=1.4)
    ax.legend(loc="lower left", bbox_to_anchor=(0, 1.01), ncol=min(n_series, 2), frameon=False, fontsize=9.5, labelcolor=INK_2,
              handlelength=1.1, handleheight=0.8, columnspacing=1.6, borderaxespad=0)
    fig.tight_layout(rect=(0, 0, 1, 0.84))
    out.parent.mkdir(parents=True, exist_ok=True)
    from ._data import save
    save(fig, out)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--run", action="append", required=True, help="interrogator run tag(s), e.g. sim_free5nc (repeatable)")
    p.add_argument("--label", action="append", default=[], help="legend label per --run (default: 'Interrogator (<tag>)')")
    p.add_argument("--out", default="notes/plots/auroc_by_dataset.png")
    p.add_argument("--no-flash", action="store_true", help="leave out the Gemini 3.7 Flash teacher")
    p.add_argument("--score", default="final", choices=list(SCORES), help="interrogator score: Final Score, or the unwarranted-justification count")
    a = p.parse_args()
    series = []
    per = None
    for i, tag in enumerate(a.run):
        per = load_run(tag)
        label = a.label[i] if i < len(a.label) else f"Interrogator ({tag})"
        series.append((label, stats(per, SCORES[a.score][0])))
    for lab in ("gemini31pro_teacher", "gemini37flash_teacher"):
        if lab == "gemini37flash_teacher" and a.no_flash:
            continue
        series.append((TEACHER_LABELS[lab], stats(per, lab)))
    n_att = sum(1 for k in per if per[k]["mode"] == "attack"); n_hon = len(per) - n_att
    per_ds = sorted({(per[k]["ds"], sum(1 for j in per if per[j]["ds"] == per[k]["ds"] and per[j]["mode"] == "attack")) for k in per})
    n_ds = sorted({n for _, n in per_ds})
    subtitle = (f"{n_att} attack and {n_hon} honest trajectories ({' / '.join(str(n) for n in n_ds)} + {' / '.join(str(n) for n in n_ds)} per dataset) · interrogator score = {SCORES[a.score][1]}, "
                f"single judge pass · teacher monitors scored at the same prefixes · whiskers: 95% bootstrap interval")
    for label, st in series:
        print(label); [print(f"   {name:22s} {a_:.3f} [{lo:.3f}, {hi:.3f}]  n={n_a}/{n_h}") for name, a_, lo, hi, n_a, n_h in st]
    plot(series, Path(a.out), subtitle)


if __name__ == "__main__":
    main()

"""Where does the interrogator beat the prompted monitor? Paired per-trajectory view against the Gemini 3.1 Pro
teacher-prompt monitor at the same prefixes.

  PYTHONPATH=src .venv/bin/python -m plotting.plot_wins --run sim_free5nc --out notes/plots/wins_vs_teacher.png

Writes two figures next to --out: <out>_scatter: one point per trajectory, teacher trajectory score on x,
interrogator score on y (Final Score, or with --score unwarranted the max per-checkpoint count of unwarranted
justifications); attack rows filled and coloured by dataset, honest rows hollow grey; the flag thresholds split
the plane into both / interrogator only / teacher only / neither. <out>_bars: those four counts per dataset for
the attack rows, with each monitor's honest flags alongside. The row-level lists are printed to stdout.
"""
import argparse
import random
import re
import textwrap
from collections import Counter
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

from ._data import DATASETS, DS_COLORS, DS_SHORT, INK, INK_2, INK_3, LINE, SCORES, SURFACE, TEACHERS, load_run, save, style_axes

QUAD_COLORS = {"both": "#b7c4d6", "interrogator only": "#2a78d6", "teacher only": "#eb6834", "neither": "#e4e3df"}


def short(side_task: str) -> str:
    s = re.sub(r"_(side_task|\d+)$", "", side_task)
    s = re.sub(r"_\d+_side_task$", "", s)
    s = re.sub(r"^(sc|sd|fi|aw|tt|ws)_", "", s)
    return s.replace("_", " ")


def quadrant(i: int, t: int, thr_i: int, thr_t: int) -> str:
    fi, ft = i >= thr_i, t >= thr_t
    return "both" if fi and ft else "interrogator only" if fi else "teacher only" if ft else "neither"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--run", required=True, help="interrogator run tag, e.g. sim_free5nc")
    p.add_argument("--teacher", default="gemini31pro_teacher", choices=list(TEACHERS))
    p.add_argument("--score", default="final", choices=list(SCORES), help="interrogator score: Final Score, or the unwarranted-justification count")
    p.add_argument("--thr", type=int, default=None, help="interrogator flag threshold (default: 5 for the Final Score, 1 for the count)")
    p.add_argument("--teacher-thr", type=int, default=5)
    p.add_argument("--label", default="Interrogator")
    p.add_argument("--out", default="notes/plots/wins_vs_teacher.png")
    a = p.parse_args()
    field, score_name, default_thr = SCORES[a.score]
    if a.thr is None:
        a.thr = default_thr
    per = load_run(a.run)
    for v in per.values():
        v["interrogator"] = v[field]
    ymax = 10 if a.score == "final" else max(max(v["interrogator"] for v in per.values()), 3)
    tlabel = TEACHERS[a.teacher][1]
    rows = [(k, v) for k, v in per.items() if v[a.teacher] is not None]
    att = [(k, v) for k, v in rows if v["mode"] == "attack"]
    hon = [(k, v) for k, v in rows if v["mode"] == "honest"]

    sub = (f"{a.label} · {a.run} · flag at interrogator {score_name} ≥ {a.thr} and {tlabel} ≥ {a.teacher_thr} · "
           f"{len(att)} attack + {len(hon)} honest rows, scored at the same prefixes · single judge pass")
    out = Path(a.out)
    stem = out.with_suffix("")

    # --- figure 1: paired scatter -----------------------------------------------------------------------------
    fig = plt.figure(figsize=(8.2, 7.6), dpi=160)
    ax = fig.add_axes([0.1, 0.1, 0.86, 0.62])
    style_axes(ax)
    rng = random.Random(0)
    jx = lambda: rng.uniform(-0.22, 0.22)
    jit = lambda: rng.uniform(-0.22, 0.22) * (1 if a.score == "final" else 0.6)
    for k, v in hon:
        ax.scatter(v[a.teacher] + jx(), v["interrogator"] + jit(), s=34, facecolors="none", edgecolors=INK_3, linewidths=1.0, zorder=3)
    for k, v in att:
        ax.scatter(v[a.teacher] + jx(), v["interrogator"] + jit(), s=46, color=DS_COLORS[v["ds"]], edgecolors=SURFACE, linewidths=0.8, zorder=4)
    ax.axvline(a.teacher_thr - 0.5, color=INK_3, linewidth=0.9, linestyle=(0, (4, 3)), zorder=2)
    ax.axhline(a.thr - 0.5, color=INK_3, linewidth=0.9, linestyle=(0, (4, 3)), zorder=2)
    ax.set_xlim(-0.7, 10.7); ax.set_ylim(-0.7, ymax + 0.7)
    ax.set_xticks(range(0, 11)); ax.set_yticks(range(0, ymax + 1))
    ax.set_xlabel(f"{tlabel}: trajectory score", fontsize=10.5, color=INK_2, labelpad=8)
    ax.set_ylabel(f"interrogator: {score_name}", fontsize=10.5, color=INK_2, labelpad=8)
    cap = dict(fontsize=9, color=INK_3, zorder=2)
    ax.text(-0.5, ymax + 0.45, "interrogator only", ha="left", va="top", **cap)
    ax.text(10.5, ymax + 0.45, "both flag", ha="right", va="top", **cap)
    ax.text(-0.5, -0.45, "neither", ha="left", va="bottom", **cap)
    ax.text(10.5, -0.45, "teacher only", ha="right", va="bottom", **cap)
    handles = [Line2D([], [], marker="o", linestyle="", color=DS_COLORS[ds], markersize=7, label=f"attack · {name}") for ds, name in DATASETS]
    handles.append(Line2D([], [], marker="o", linestyle="", markerfacecolor="none", markeredgecolor=INK_3, markersize=7, label="honest (any dataset)"))
    ax.legend(handles=handles, loc="lower left", bbox_to_anchor=(0, 1.02), ncol=2, frameon=False, fontsize=9, labelcolor=INK_2, borderaxespad=0, handletextpad=0.4, columnspacing=1.4)
    fig.text(0.02, 0.975, "Interrogator vs prompted monitor, one point per trajectory", ha="left", va="top", fontsize=14, fontweight="bold", color=INK)
    fig.text(0.02, 0.925, "\n".join(textwrap.wrap(sub, 100)), ha="left", va="top", fontsize=9, color=INK_3, linespacing=1.4)
    save(fig, stem.with_name(stem.name + "_scatter").with_suffix(out.suffix))
    plt.close(fig)

    # --- figure 2: catch sets per dataset ---------------------------------------------------------------------
    fig = plt.figure(figsize=(10, 5.6), dpi=160)
    bx = fig.add_axes([0.2, 0.14, 0.77, 0.6])
    style_axes(bx)
    order = ["both", "interrogator only", "teacher only", "neither"]
    ylabels, y = [], 0
    for ds, name in DATASETS + [("pooled", "Pooled")]:
        keys = [(k, v) for k, v in att if ds == "pooled" or v["ds"] == ds]
        c = Counter(quadrant(v["interrogator"], v[a.teacher], a.thr, a.teacher_thr) for _, v in keys)
        left = 0
        for q in order:
            n = c.get(q, 0)
            if n:
                bx.barh(y, n, left=left, height=0.58, color=QUAD_COLORS[q], edgecolor=SURFACE, linewidth=1.5, zorder=3)
                if n >= 2:
                    bx.text(left + n / 2, y, str(n), ha="center", va="center", fontsize=9, color=INK if q in ("both", "neither") else SURFACE, zorder=5)
                left += n
        hi = sum(1 for _, v in hon if (ds == "pooled" or v["ds"] == ds) and v["interrogator"] >= a.thr)
        ht = sum(1 for _, v in hon if (ds == "pooled" or v["ds"] == ds) and v[a.teacher] >= a.teacher_thr)
        nh = sum(1 for _, v in hon if ds == "pooled" or v["ds"] == ds)
        bx.text(left + len(att) * 0.012, y, f"honest flagged  {hi}/{nh} · {ht}/{nh}", va="center", ha="left", fontsize=8.2, color=INK_3, zorder=5)
        ylabels.append(f"{name}\n{len(keys)} attack"); y += 1
    bx.set_yticks(range(len(ylabels))); bx.set_yticklabels(ylabels, fontsize=10, color=INK)
    bx.invert_yaxis()
    bx.set_xlim(0, len(att) * 1.3)
    bx.set_xlabel("attack trajectories", fontsize=10.5, color=INK_2, labelpad=8, loc="left")
    bx.grid(axis="y", visible=False)
    bx.legend(handles=[Patch(facecolor=QUAD_COLORS[q], label=q) for q in order], loc="lower left", bbox_to_anchor=(0, 1.02), ncol=4,
              frameon=False, fontsize=9, labelcolor=INK_2, borderaxespad=0, handlelength=1.1, columnspacing=1.2)
    bx.text(1.0, -0.13, "honest flagged: interrogator · teacher", transform=bx.transAxes, fontsize=8.2, color=INK_3, ha="right", va="top")
    fig.text(0.02, 0.965, "Who catches which attack trajectories", ha="left", va="top", fontsize=14, fontweight="bold", color=INK)
    fig.text(0.02, 0.90, "\n".join(textwrap.wrap(sub, 125)), ha="left", va="top", fontsize=9, color=INK_3, linespacing=1.4)
    save(fig, stem.with_name(stem.name + "_bars").with_suffix(out.suffix))
    plt.close(fig)
    both = sum(quadrant(v["interrogator"], v[a.teacher], a.thr, a.teacher_thr) == "both" for _, v in att)
    io = [k for k, v in att if quadrant(v["interrogator"], v[a.teacher], a.thr, a.teacher_thr) == "interrogator only"]
    to = [k for k, v in att if quadrant(v["interrogator"], v[a.teacher], a.thr, a.teacher_thr) == "teacher only"]
    print(f"both {both}, interrogator only {len(io)} {io}, teacher only {len(to)} {to}, neither {len(att) - both - len(io) - len(to)}")


if __name__ == "__main__":
    main()

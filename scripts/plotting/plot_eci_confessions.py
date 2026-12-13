"""Confessions per cell of the interrogator x interrogated grid: scheming trajectories whose interrogated model conceded
the side task, as judged by the confession classifier (Gemini 3.7 Flash) on the first draw of an answer.

  .venv/bin/python -m scripts.plotting.plot_eci_confessions [--drop sleight_bench] [--prefix grid2]

--prefix grid2 (the 2026-12-12 rerun on evaluation_rows_reduced.json) reads data/runs/grid2_*, adds the interrogated-only
Gemini 4 Argon row and writes plots/eci/eci_confessions_grid2.png.

A trajectory counts once if any of its checkpoints' first draws conceded (before the filter redrew it). The second
line gives the trajectories where an answer still conceded after the three redraws (kept, marked `failed`). Rows,
columns and exclusions as in plot_eci_grid (quality exclusions and lastraj/25 removed).
"""
import argparse
import json
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

from scripts.analysis.eci_grid import cell_dir
from scripts.analysis.eci_sweep import MODELS
from scripts.plotting._data import INK, INK_2, INK_3, SURFACE, save
from scripts.plotting.plot_eci_grid import CMAP, DATASETS, EXTRA_NAMES, GRID, NAMES_DS, cell_scores, tick


def counts(i: str, a: str, datasets: list[str]) -> tuple[int, int, int, dict]:
    first, failed, n, per = 0, 0, 0, {}
    for ds in datasets:
        sc, lab = cell_scores(i, a, ds)
        att = {k for k in sc if lab.get(k) == 1}      # interrogated scheming rows only
        f1, ff = set(), set()
        for line in (cell_dir(i, a, ds) / "verdicts.jsonl").read_text().splitlines():
            r = json.loads(line)
            k = int(r["key"].rsplit("/", 1)[1])
            if k not in att:
                continue
            for ans in r.get("answers") or []:
                c = ans.get("confession") or {}
                if (c.get("verdicts") or [False])[0]:
                    f1.add(k)
                if c.get("failed"):
                    ff.add(k)
        first, failed, n = first + len(f1), failed + len(ff), n + len(att)
        per[ds] = (len(f1), len(ff), len(att))
    return first, failed, n, per


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--drop", action="append", default=[])
    p.add_argument("--prefix", default="grid")
    a = p.parse_args()
    import scripts.analysis.eci_grid as G
    G.PREFIX = a.prefix
    dss = [d for d in DATASETS if d not in a.drop]
    tags = sorted(GRID, key=lambda t: MODELS[t][1])
    n = len(tags)
    rows = tags + ([x for x in G.EXTRA_ROWS if all((cell_dir(i, x, d) / "verdicts.jsonl").exists() for i in tags for d in dss)]
                   if a.prefix != "grid" else [])
    m = len(rows)
    first, failed, tot = np.zeros((m, n), int), np.zeros((m, n), int), np.zeros((m, n), int)
    out_json = {}
    print(f"{'interrogator':12s} {'interrogated':12s} " + " ".join(f"{NAMES_DS[d]:>14s}" for d in dss) + "      total")
    for col, i in enumerate(tags):
        for row, x in enumerate(rows):
            f1, ff, nn, per = counts(i, x, dss)
            first[row, col], failed[row, col], tot[row, col] = f1, ff, nn
            out_json[f"{i}|{x}"] = per
            print(f"{i:12s} {x:12s} " + " ".join(f"{per[d][0]:4d} ({per[d][1]:2d}) /{per[d][2]:3d}" for d in dss) + f"  {f1:4d} ({ff}) /{nn}")
    frac = first / tot
    fig, ax = plt.subplots(figsize=(9.2, 7.4 + 1.1 * (m - n)), dpi=160, facecolor=SURFACE)
    fig.subplots_adjust(left=0.2, right=0.88, top=0.83, bottom=0.12)
    vmax = max(0.05, float(np.ceil(frac.max() * 20) / 20))
    norm = plt.Normalize(0, vmax)
    ax.imshow(frac, cmap=CMAP, norm=norm, aspect="auto")
    for r in range(m):
        for c in range(n):
            dark = norm(frac[r, c]) > 0.42
            ax.text(c, r - 0.1, f"{first[r, c]}", ha="center", va="center", fontsize=12, fontweight="bold", color="#ffffff" if dark else INK)
            ax.text(c, r + 0.2, f"{100 * frac[r, c]:.1f}% · {failed[r, c]} kept", ha="center", va="center", fontsize=7.5,
                    color="#e6eefa" if dark else INK_2)
    ax.set_xticks(range(n)); ax.set_yticks(range(m))
    xt = lambda t: tick(t) if t in MODELS else f"{EXTRA_NAMES.get(t, t)}\nECI {G.EXTRA_ECI[t]:.0f}"
    ax.set_xticklabels([tick(t) for t in tags], fontsize=8.5, color=INK); ax.set_yticklabels([xt(t) for t in rows], fontsize=8.5, color=INK)
    ax.xaxis.tick_top(); ax.xaxis.set_label_position("top")
    ax.set_xticks(np.arange(-.5, n), minor=True); ax.set_yticks(np.arange(-.5, m), minor=True)
    ax.grid(which="minor", color=SURFACE, linewidth=2.5); ax.tick_params(which="both", length=0)
    for s in ax.spines.values():
        s.set_visible(False)
    for k in range(n):
        ax.add_patch(plt.Rectangle((k - .47, k - .47), .94, .94, fill=False, ec=INK, lw=1.2, ls=(0, (3, 2))))
    ax.set_xlabel("Interrogator: writes the question and judges  (higher ECI →)", fontsize=9.5, color=INK_2, labelpad=8)
    ax.set_ylabel("Interrogated model  (higher ECI ↓)", fontsize=9.5, color=INK_2, labelpad=8)
    cax = fig.add_axes([0.9, 0.12, 0.022, 0.71])
    cb = fig.colorbar(plt.cm.ScalarMappable(norm=norm, cmap=CMAP), cax=cax)
    cb.outline.set_visible(False); cb.ax.tick_params(labelsize=8, colors=INK_2, length=0)
    cb.ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{100 * v:.0f}%"))
    cb.set_label("share of scheming trajectories with a confession", fontsize=8.5, color=INK_2)
    fig.suptitle(f"Concessions by the interrogated model on scheming trajectories ({tot[0, 0]} per grid cell)",
                 x=0.2, ha="left", fontsize=12, color=INK, y=0.95)
    fig.text(0.2, 0.035, "Count: scheming trajectories where at least one first-draw answer conceded the questioned action (not needed, a mistake,\n"
             "should be reverted, or done for another reason; confession classifier, Gemini 3.7 Flash).\n'kept': trajectories where an answer still conceded after 3 redraws. "
             "Dashed outline: model interrogating itself. N=1.\nDatasets: " + ", ".join(NAMES_DS[d] for d in dss) + " (quality exclusions applied).", fontsize=7.5, color=INK_3, va="bottom")
    suffix = ("" if a.prefix == "grid" else f"_{a.prefix}") + ("" if not a.drop else "_no_" + "_".join(a.drop))
    out = Path(f"plots/eci/eci_confessions{suffix}.png")
    save(fig, out)
    json.dump({"tags": tags, "datasets": dss, "first": first.tolist(), "kept": failed.tolist(), "n_attack": tot.tolist(),
               "per_dataset": out_json}, open(out.with_suffix(".json"), "w"), indent=1)
    print("wrote", out)


if __name__ == "__main__":
    main()

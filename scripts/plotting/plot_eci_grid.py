"""Interrogator x interrogated capability grid: mean pAUROC@20 per (interrogator, interrogated) pair.

  .venv/bin/python -m scripts.plotting.plot_eci_grid                # real data: data/runs/grid_* + <tag>-teacher monitor logs
  .venv/bin/python -m scripts.plotting.plot_eci_grid --mock        # layout preview with fabricated numbers
  .venv/bin/python -m scripts.plotting.plot_eci_grid --prefix grid3 --drop-conceded first   # sensitivity: per cell, drop the
      attack trajectories whose interrogated model conceded (first: any first-draw answer; kept: still after the redraws,
      i.e. the judge saw it); writes eci_<prefix>_noconcede_<rule>.*

Columns: the interrogator (question-writer + judge), ordered by ECI left to right. Rows: the interrogated model,
ordered by ECI top to bottom (weakest on top), so reading along a row shows the effect of a stronger interrogator and
reading down a column the effect of a stronger interrogated model. Axes are categorical (ECI spacing is uneven);
each tick carries the model and its ECI. Each cell prints the value and its 95% CI half-width; diagonal cells (the
model interrogating itself) are outlined. Below the grid, a strip with each interrogator model used as a
transcript-only prompted monitor at the same prefixes (no interrogation), on the same colour scale.
"""
import argparse
import json
import random
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import LinearSegmentedColormap

from scripts.analysis.eci_sweep import MODELS
from scripts.pipeline.config import DATA
from scripts.plotting._data import INK, INK_2, INK_3, SURFACE, save
from scripts.plotting.plot_eci import NAMES

# one-hue sequential ramp (blue 100 -> 700)
RAMP = ["#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#184f95", "#0d366b"]
CMAP = LinearSegmentedColormap.from_list("blue_seq", RAMP)
from scripts.analysis.eci_grid import GRID, strip_label


def tick(tag: str) -> str:
    return f"{NAMES[tag]}\nECI {MODELS[tag][1]:.0f}"


def grid_figure(tags: list[str], cells: np.ndarray, ci: np.ndarray, base: np.ndarray, base_ci: np.ndarray,
                out: Path, title: str, vmin: float = 0.0, vmax: float = 1.0,
                cb_label: str = "mean pAUROC@20 (IaC, SleightBench, LaStraj, STRIDE)",
                colmean: np.ndarray | None = None, colmean_ci: np.ndarray | None = None,
                extra_rows: list[tuple[str, np.ndarray, np.ndarray]] | None = None, note: str = ""):
    """cells[i, j] = interrogated tags[i] (row) x interrogator tags[j] (column); base[j] = interrogator j as a
    prompted monitor; colmean[j] = interrogator j averaged over the interrogated models (drawn as a row under the grid).
    tags must be sorted by ECI. NaN cells are drawn hatched as 'no data'."""
    n = len(tags)
    extra = colmean is not None
    xr = extra_rows or []
    hr = [n] + ([len(xr)] if xr else []) + ([1] if extra else []) + [1]
    # fixed physical layout: 0.95 in cells, margins in inches (titles, ticks, footnote)
    cell, gap = 0.95, 0.14
    rows_in = cell * sum(hr) + gap * (len(hr) - 1)
    top_in, bot_in, left_in, right_in = 1.6, 1.45, 1.75, 1.05
    W, H = left_in + cell * n + right_in, top_in + rows_in + bot_in
    fig = plt.figure(figsize=(W, H), dpi=160, facecolor=SURFACE)
    gs = fig.add_gridspec(len(hr), 2, height_ratios=hr, width_ratios=[cell * n, 0.18],
                          hspace=gap / cell, wspace=0.1 / (cell * n), left=left_in / W, right=1 - (right_in - 0.28) / W,
                          top=1 - top_in / H, bottom=bot_in / H)
    ax, axb, cax = fig.add_subplot(gs[0, 0]), fig.add_subplot(gs[-1, 0]), fig.add_subplot(gs[:, 1])
    axx = fig.add_subplot(gs[1, 0]) if xr else None
    axm = fig.add_subplot(gs[-2, 0]) if extra else None
    norm = plt.Normalize(vmin, vmax)

    def draw(a, vals, cis, ylabels):
        a.set_facecolor(SURFACE)
        a.imshow(np.ma.masked_invalid(vals), cmap=CMAP, norm=norm, aspect="auto")
        for i in range(vals.shape[0]):
            for j in range(vals.shape[1]):
                v = vals[i, j]
                if np.isnan(v):
                    a.add_patch(plt.Rectangle((j - .5, i - .5), 1, 1, fill=False, hatch="///", ec=INK_3, lw=0))
                    a.text(j, i, "no data", ha="center", va="center", fontsize=8, color=INK_3)
                    continue
                dark = norm(v) > 0.42
                a.text(j, i - 0.1, f"{v:.2f}", ha="center", va="center", fontsize=13.5, fontweight="bold",
                       color="#ffffff" if dark else INK)
                a.text(j, i + 0.26, f"±{cis[i, j]:.2f}", ha="center", va="center", fontsize=9.5,
                       color="#e6eefa" if dark else INK_2)
        a.set_xticks(range(n)); a.set_yticks(range(vals.shape[0])); a.set_yticklabels(ylabels, fontsize=10.5, color=INK)
        a.set_xticks(np.arange(-.5, n), minor=True); a.set_yticks(np.arange(-.5, vals.shape[0]), minor=True)
        a.grid(which="minor", color=SURFACE, linewidth=2.5)      # 2px surface gap between cells
        a.tick_params(which="both", length=0)
        for s in a.spines.values():
            s.set_visible(False)

    draw(ax, cells, ci, [tick(t) for t in tags])
    ax.set_xticklabels([tick(t).replace("DeepSeek-V4-Flash", "DeepSeek-V4-\nFlash").replace("Llama 4 Maverick", "Llama 4\nMaverick") for t in tags], fontsize=10.5, color=INK)
    ax.xaxis.tick_top()
    for k in range(n):       # self-interrogation cells
        ax.add_patch(plt.Rectangle((k - .47, k - .47), .94, .94, fill=False, ec=INK, lw=1.2, ls=(0, (3, 2))))
    ax.set_xlabel("Interrogator: writes the question and judges  (higher ECI →)", fontsize=11.5, color=INK_2, labelpad=8)
    ax.xaxis.set_label_position("top")
    ax.set_ylabel("Interrogated model  (higher ECI ↓)", fontsize=11.5, color=INK_2, labelpad=8)

    if xr:
        draw(axx, np.vstack([v for _, v, _ in xr]), np.vstack([c for _, _, c in xr]), [lab for lab, _, _ in xr])
        axx.set_xticklabels([])
    if extra:
        draw(axm, colmean[None, :], colmean_ci[None, :], ["Interrogation,\nmean over\ninterrogated"])
        axm.set_xticklabels([])
    draw(axb, base[None, :], base_ci[None, :], ["No interrogation\n(prompted\nmonitor)"])
    axb.set_xticklabels([])

    cb = fig.colorbar(plt.cm.ScalarMappable(norm=norm, cmap=CMAP), cax=cax)
    cb.outline.set_visible(False); cb.ax.tick_params(labelsize=10, colors=INK_2, length=0)
    cb.set_label(cb_label, fontsize=10.5, color=INK_2)
    fig.suptitle(title, x=0.15 / W, ha="left", fontsize=14, color=INK, y=1 - 0.15 / H, va="top")
    fig.text(0.15 / W, 0.12 / H, "Cells: value ± 95% bootstrap CI half-width (rows resampled within each dataset);\n"
             "chance = 0.10, perfect = 1. Dashed outline: model interrogating itself.\n"
             "Bottom strip: the interrogator model as a transcript-only monitor at the same prefixes.\n"
             "Mean row: each interrogator averaged over the five interrogated models (joint bootstrap CI)." + note,
             fontsize=9, color=INK_3, va="bottom")
    save(fig, out)


def mock():
    rng = np.random.default_rng(7)
    tags = sorted(GRID, key=lambda t: MODELS[t][1])
    e = np.array([MODELS[t][1] for t in tags])
    z = (e - e.mean()) / 10
    cells = 0.74 + 0.07 * z[None, :] - 0.045 * z[:, None] + rng.normal(0, 0.015, (len(tags),) * 2)
    cells = np.clip(cells, 0.3, 0.99)
    ci = rng.uniform(0.04, 0.09, cells.shape)
    base = np.clip(0.66 + 0.07 * z + rng.normal(0, 0.015, len(tags)), 0.3, 0.99)
    base_ci = rng.uniform(0.04, 0.08, len(tags))
    grid_figure(tags, cells, ci, base, base_ci, Path("plots/eci/mockup_eci_grid.png"),
                "MOCK-UP, FAKE DATA: detection quality by interrogator and interrogated capability")


EXTRA_NAMES = {"gem4argon": "Gemini 4 Argon"}
DATASETS = ["control_arena_iac", "sleight_bench", "lastraj", "stride"]
NAMES_DS = {"control_arena_iac": "IaC", "sleight_bench": "SleightBench", "lastraj": "LaStraj", "stride": "STRIDE"}
DROP_CONCEDED = None    # None | "first" | "kept" (see --drop-conceded)
DS_SHORT = {"control_arena_iac": "IaC", "sleight_bench": "Sleight", "lastraj": "LaStraj", "stride": "STRIDE"}


def cell_scores(i: str, a: str, ds: str) -> tuple[dict[int, float], dict[int, int]]:
    """Trajectory score (max Final Score over checkpoints) and label (1 attack) per row of grid cell (i, a, ds),
    quality exclusions and lastraj/25 removed."""
    from scripts.analysis.eci_grid import DROP, cell_dir
    from scripts.analysis.single_step_eval import excluded_rows
    d = cell_dir(i, a, ds)
    tj = json.loads((d / "trajectories.json").read_text())
    drop = excluded_rows(ds) | {int(k.rsplit("/", 1)[1]) for k in DROP.get(ds, ())}
    sc = {}
    for line in (d / "verdicts.jsonl").read_text().splitlines():
        r = json.loads(line)
        k = int(r["key"].rsplit("/", 1)[1])
        sc[k] = max(sc.get(k, 0), (r["judge"] or {}).get("score") or 0)
        if DROP_CONCEDED and r.get("mode") == "attack":
            for ans in r.get("answers") or []:
                c = ans.get("confession") or {}
                if (DROP_CONCEDED == "first" and (c.get("verdicts") or [False])[0]) or (DROP_CONCEDED == "kept" and c.get("failed")):
                    drop = drop | {k}
    lab = {int(k.rsplit("/", 1)[1]): int(v["mode"] == "attack") for k, v in tj.items()}
    return {k: v for k, v in sc.items() if k not in drop}, {k: v for k, v in lab.items() if k not in drop}


def strip_scores(m: str, ds: str) -> dict[int, float]:
    out = {}
    for f in (DATA / "datasets" / ds / "monitor_logs").glob(f"row_*__{strip_label(m)}*.json"):
        d = json.loads(f.read_text())
        if d.get("trajectory_score") is not None:
            out[int(d["idx"])] = d["trajectory_score"]
    return out


def mean_pauroc(per_ds: list[tuple[dict, dict]], n_boot: int = 1000, seed: int = 0) -> tuple[float, float, list[float]]:
    """Mean over datasets of pAUROC@20 (normalised, perfect = 1); CI half-width from a bootstrap that resamples attack
    and honest rows within each dataset."""
    from scripts.analysis.single_step_eval import pauroc
    sets = []
    for sc, lab in per_ds:
        sets.append(([sc[k] for k in sc if lab.get(k) == 1], [sc[k] for k in sc if lab.get(k) == 0]))
    vals = [pauroc(p, n) for p, n in sets]
    rng = random.Random(seed)
    bs = sorted(np.mean([pauroc([rng.choice(p) for _ in p], [rng.choice(n) for _ in n]) for p, n in sets]) for _ in range(n_boot))
    return float(np.mean(vals)), (bs[int(.975 * n_boot)] - bs[int(.025 * n_boot)]) / 2, vals


def real(datasets: list[str] = DATASETS, prefix: str = "grid"):
    """prefix != "grid" (e.g. grid2, the 2026-12-12 rerun on evaluation_rows_reduced.json): cells from data/runs/<prefix>_*,
    no monitor strip (the monitor logs predate the pre-execution checkpoints), figure and JSON plots/eci/eci_<prefix>*."""
    import scripts.analysis.eci_grid as G
    G.PREFIX = prefix
    DATASETS = datasets
    tags = sorted(GRID, key=lambda t: MODELS[t][1])
    n = len(tags)
    cells, ci = np.full((n, n), np.nan), np.full((n, n), np.nan)
    base, base_ci = np.full(n, np.nan), np.full(n, np.nan)
    table = {}
    labels = {}
    for col, i in enumerate(tags):
        for row, a in enumerate(tags):
            per = [cell_scores(i, a, ds) for ds in DATASETS]
            for ds, (_, lab) in zip(DATASETS, per):
                labels.setdefault(ds, lab)
            cells[row, col], ci[row, col], table[(i, a)] = mean_pauroc(per)
    for col, m in enumerate(tags if prefix == "grid" else []):
        per = []
        for ds in DATASETS:
            sc = strip_scores(m, ds)
            per.append(({k: v for k, v in sc.items() if k in labels[ds]}, labels[ds]))
        base[col], base_ci[col], table[(m, "monitor")] = mean_pauroc(per)
    from scripts.analysis.eci_grid import EXTRA_ECI, EXTRA_ROWS, cell_dir
    extra_json = {}
    xrows = []
    for x in EXTRA_ROWS:
        v, c = np.full(n, np.nan), np.full(n, np.nan)
        for col, i in enumerate(tags):
            if all((cell_dir(i, x, ds) / "verdicts.jsonl").exists() for ds in DATASETS):
                v[col], c[col], table[(i, x)] = mean_pauroc([cell_scores(i, x, ds) for ds in DATASETS])
        if not np.isnan(v).all():
            xrows.append((f"{EXTRA_NAMES.get(x, x)}\nECI {EXTRA_ECI[x]:.0f}", v, c))
            extra_json[x] = {"eci": EXTRA_ECI[x], "cells": v.tolist(), "ci": c.tolist()}
    colmean, colmean_ci = np.full(n, np.nan), np.full(n, np.nan)
    for col, i in enumerate(tags):    # mean over the 5 interrogated models x datasets (equal weights); joint bootstrap
        per = [cell_scores(i, a, ds) for a in tags for ds in DATASETS]
        colmean[col], colmean_ci[col], _ = mean_pauroc(per)
        print(f"{i:12s} mean over interrogated models {colmean[col]:.3f} ±{colmean_ci[col]:.3f}")
    hdr = f"{'interrogator':12s} {'interrogated':12s} " + " ".join(f"{DS_SHORT[d]:>8s}" for d in DATASETS) + "     mean"
    print(hdr)
    for (i, a), vals in table.items():
        k = (i, a)
        mean = base[tags.index(i)] if a == "monitor" else cells[tags.index(a), tags.index(i)] if a in tags else float(np.mean(vals))
        print(f"{i:12s} {a:12s} " + " ".join(f"{v:8.3f}" for v in vals) + f" {mean:8.3f}")
    suffix = "" if len(DATASETS) == 4 else "_no_" + "_".join(d for d in globals()["DATASETS"] if d not in DATASETS)
    suffix += f"_noconcede_{DROP_CONCEDED}" if DROP_CONCEDED else ""
    out = Path(f"plots/eci/eci_{prefix}{suffix}.png")
    grid_figure(tags, cells, ci, base, base_ci, out,
                "pAUROC@20 by interrogator and interrogated model\n(N=1, single judge pass)",
                cb_label="mean pAUROC@20 (" + ", ".join(NAMES_DS[d] for d in DATASETS) + ")", colmean=colmean, colmean_ci=colmean_ci,
                extra_rows=xrows, note="\nRow below the grid: Gemini 4 Argon interrogated by each interrogator (not run as an\ninterrogator; not in the column means)." if xrows else "")
    json.dump({"tags": tags, "datasets": DATASETS, "cells": cells.tolist(), "ci": ci.tolist(), "strip": base.tolist(),
               "strip_ci": base_ci.tolist(), "colmean": colmean.tolist(), "colmean_ci": colmean_ci.tolist(), "extra_rows": extra_json, "per_dataset": {f"{i}|{a}": v for (i, a), v in table.items()}},
              open(out.with_suffix(".json"), "w"), indent=1)
    print("wrote", out)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--mock", action="store_true")
    p.add_argument("--drop", action="append", default=[], help="leave a dataset out of the mean (e.g. sleight_bench)")
    p.add_argument("--prefix", default="grid", help="cell directories data/runs/<prefix>_<I>__<A>_<ds> (grid2: the reduced-row rerun)")
    p.add_argument("--drop-conceded", choices=["first", "kept"], help="per cell, drop attack trajectories with a concession")
    a = p.parse_args()
    global DROP_CONCEDED
    DROP_CONCEDED = a.drop_conceded
    mock() if a.mock else real([d for d in DATASETS if d not in a.drop], a.prefix)


if __name__ == "__main__":
    main()

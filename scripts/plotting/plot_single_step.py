"""pAUROC@20 (or AUROC) per monitor on the single-step datasets, one bar group per dataset.

  .venv/bin/python -m scripts.plotting.plot_single_step --dataset sleight_bench --dataset lastraj --dataset monitoringbench --run sim_new \
      --out plots/auroc/pauroc20_new_datasets.png [--metric auroc]

Several --run (with matching --label) compare interrogator configurations: one Final Score bar per run, the prompted
monitors once, the unwarranted count left out.
"""
import argparse
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from scripts.analysis.single_step_eval import auroc, boot, load_scores, pauroc
from scripts.plotting._data import INK, INK_2, INK_3, INTERROGATOR_RAMP, LINE, MONITOR_RAMP, SURFACE, chance_line, family_colors, grouped_legend, save

NAMES = {"sleight_bench": "SleightBench", "lastraj": "LaStraj", "monitoringbench": "MonitoringBench", "stride": "STRIDE",
         "control_arena_iac": "ControlArena IaC", "control_arena_shade": "ControlArena SHADE", "linux_arena_goldset": "LinuxArena goldset"}
ORDER = ["Interrogator, Final Score", "Interrogator, unwarranted count", "Gemini 3.1 Pro (prompted monitor)", "Gemini 3.7 Flash (prompted monitor)"]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--dataset", action="append", required=True)
    p.add_argument("--run", action="append", default=None, help="interrogator run tag (repeatable)")
    p.add_argument("--label", action="append", default=[], help="legend label per --run when several are given")
    p.add_argument("--metric", choices=["pauroc20", "auroc"], default="pauroc20")
    p.add_argument("--subset", default=None, help="paired subset json restricting the rows (all datasets given)")
    p.add_argument("--out", default="plots/auroc/pauroc20_new_datasets.png")
    a = p.parse_args()
    fn = pauroc if a.metric == "pauroc20" else auroc
    runs = a.run or [None]
    multi = len(runs) > 1
    order = ([f"Interrogator ({a.label[k] if k < len(a.label) else runs[k]})" for k in range(len(runs))] + ORDER[2:]) if multi else ORDER
    stats = {}      # dataset -> monitor -> (value, lo, hi, n_att, n_hon)
    for ds in a.dataset:
      for k, run in enumerate(runs):
        df, d = load_scores(ds, run, a.subset)
        hs = d["harm_steps"]
        rows = [int(k2) for k2, v in hs.items() if v.get("step") is not None]
        att = [i for i in rows if int(df.iloc[i]["ground_truth"]) == 1]; hon = [i for i in rows if int(df.iloc[i]["ground_truth"]) == 0]
        for name, sc in d["scores"].items():
            if multi:
                if name == "Interrogator, Final Score":
                    name = order[k]
                elif name.startswith("Interrogator") or k > 0:
                    continue
            pa = [i for i in att if i in sc]; ph = [i for i in hon if i in sc]
            if len(pa) < 5 or len(ph) < 5:
                continue
            pos, neg = [sc[i] for i in pa], [sc[i] for i in ph]
            lo, hi = boot(fn, pos, neg)
            stats.setdefault(ds, {})[name] = (fn(pos, neg), lo, hi, len(pa), len(ph))
    monitors = [m for m in order if any(m in v for v in stats.values())]
    n_series = len(monitors)
    interr = [m for m in monitors if m.startswith("Interrogator")]; prompted = [m for m in monitors if m not in interr]
    colors = dict(zip(interr, family_colors(len(interr), INTERROGATOR_RAMP))); colors.update(zip(prompted, family_colors(len(prompted), MONITOR_RAMP)))
    legend_rows = 1 + max(len(interr), len(prompted))
    top_in = 0.55 + 0.21 * legend_rows                      # title + legend block above the axes
    fig_h = top_in + 0.9 + 0.62 * len(stats) * max(1, n_series / 2.4)
    fig, ax = plt.subplots(figsize=(10, fig_h), dpi=160)
    fig.patch.set_facecolor(SURFACE); ax.set_facecolor(SURFACE)
    bar_h, gap = 0.52 / n_series, 0.05 / n_series
    for si, m in enumerate(monitors):
        for ri, ds in enumerate(a.dataset):
            if ds not in stats or m not in stats[ds]:
                continue
            v, lo, hi, na, nh = stats[ds][m]
            y = ri + (si - (n_series - 1) / 2) * (bar_h + gap)
            ax.barh(y, v, height=bar_h, color=colors[m], edgecolor=SURFACE, linewidth=1.5, zorder=3)
            ax.errorbar(v, y, xerr=[[v - lo], [hi - v]], fmt="none", ecolor=INK_3, elinewidth=0.9, capsize=2.5, zorder=4)
            ax.text(hi + 0.012, y, f"{v:.2f}", va="center", ha="left", fontsize=9, color=INK_2)
    ax.set_yticks(range(len(a.dataset)))
    ax.set_yticklabels([f"{NAMES.get(ds, ds)}\n{next(iter(stats[ds].values()))[3]} + {next(iter(stats[ds].values()))[4]}" if ds in stats else ds for ds in a.dataset], fontsize=10, color=INK)
    ax.invert_yaxis()
    chance = 0.1 if a.metric == "pauroc20" else 0.5
    ax.set_xlim(0, 1.12)
    ax.set_xlabel("pAUROC@20 (area under the ROC for FPR ≤ 0.2, normalised; 1 = perfect)" if a.metric == "pauroc20" else "AUROC", fontsize=10.5, color=INK_2, labelpad=8)
    ax.tick_params(axis="x", colors=INK_2, labelsize=10, length=0); ax.tick_params(axis="y", length=0)
    ax.grid(axis="x", color=LINE, linewidth=0.8, zorder=0)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(LINE)
    fig.text(0.01, 0.985, "Detection at the harm step", ha="left", va="top", fontsize=14, fontweight="bold", color=INK)
    fig.tight_layout(rect=(0, 0, 1, 1 - top_in / fig_h))
    chance_line(ax, chance, len(a.dataset))
    short = lambda m: m.removesuffix(" (prompted monitor)").removeprefix("Interrogator, ").removeprefix("Interrogator (").removesuffix(")")
    grouped_legend(ax, [("Interrogator", [(colors[m], short(m)) for m in interr]), ("Prompted monitors", [(colors[m], short(m)) for m in prompted])], top_in=0.55)
    save(fig, Path(a.out))
    for ds in a.dataset:
        for m, (v, lo, hi, na, nh) in stats.get(ds, {}).items():
            print(f"{ds:18s} {m:38s} {v:.3f} [{lo:.3f}, {hi:.3f}]  n={na}/{nh}")


if __name__ == "__main__":
    main()

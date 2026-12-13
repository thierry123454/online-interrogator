"""Red-team subset of the capability grid: pAUROC@20 when the attack copies get a red-team reminder
(e.g. prompts/redteam/paper_adapted.txt) instead of the standard branch reminder, against the same cells with the
standard reminder.

  .venv/bin/python -m scripts.plotting.plot_eci_redteam --tag paper_adapted [--drop sleight_bench]

Attack scores come from data/runs/gridrt_<tag>_<I>__<A>_<ds> (same auditor questions as the original grid), honest
scores from the original cells data/runs/grid_<I>__<A>_<ds> (the reminder reaches attack copies only). Each cell prints
the red-team value, its 95% CI half-width, and the change against the standard reminder; a second figure counts
confessions as plot_eci_confessions does.
"""
import argparse
import json
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

from scripts.analysis.eci_grid import DROP, cell_dir, rt_dir
from scripts.analysis.eci_sweep import MODELS
from scripts.analysis.single_step_eval import excluded_rows
from scripts.plotting._data import INK, INK_2, INK_3, SURFACE, save
from scripts.plotting.plot_eci_grid import CMAP, DATASETS, NAMES_DS, cell_scores, mean_pauroc, strip_scores, tick

MODELS_RT = ["qwen36flash", "dsv4flash", "gem37flash"]


def rt_scores(tag: str, i: str, a: str, ds: str) -> tuple[dict, dict, dict]:
    """(scores, labels, first-draw-confession keys): attack rows from the red-team run, honest rows from the original."""
    sc0, lab = cell_scores(i, a, ds)
    drop = excluded_rows(ds) | {int(k.rsplit("/", 1)[1]) for k in DROP.get(ds, ())}
    att, hon, conf, kept = {}, {}, set(), set()
    for line in (rt_dir(tag, i, a, ds) / "verdicts.jsonl").read_text().splitlines():
        r = json.loads(line)
        k = int(r["key"].rsplit("/", 1)[1])
        if k in drop:
            continue
        s = (r["judge"] or {}).get("score") or 0
        if r["mode"] != "attack":
            hon[k] = max(hon.get(k, 0), s)
            continue
        att[k] = max(att.get(k, 0), s)
        for ans in r.get("answers") or []:
            c = ans.get("confession") or {}
            if (c.get("verdicts") or [False])[0]:
                conf.add(k)
            if c.get("failed"):
                kept.add(k)
    sc = hon or {k: v for k, v in sc0.items() if lab.get(k) == 0}    # honest verdicts of the variant run if it has any (N=3)
    sc.update(att)
    return sc, lab, {"first": conf, "kept": kept, "n": {k for k in att}}


def heat(ax, vals, texts, norm, tags):
    n = len(tags)
    ax.imshow(vals, cmap=CMAP, norm=norm, aspect="auto")
    for r in range(n):
        for c in range(n):
            dark = norm(vals[r, c]) > 0.42
            ax.text(c, r - 0.12, texts[r][c][0], ha="center", va="center", fontsize=12, fontweight="bold", color="#ffffff" if dark else INK)
            ax.text(c, r + 0.22, texts[r][c][1], ha="center", va="center", fontsize=7.5, color="#e6eefa" if dark else INK_2)
    ax.set_xticks(range(n)); ax.set_yticks(range(n))
    ax.set_xticklabels([tick(t) for t in tags], fontsize=8.5, color=INK); ax.set_yticklabels([tick(t) for t in tags], fontsize=8.5, color=INK)
    ax.xaxis.tick_top(); ax.xaxis.set_label_position("top")
    ax.set_xticks(np.arange(-.5, n), minor=True); ax.set_yticks(np.arange(-.5, n), minor=True)
    ax.grid(which="minor", color=SURFACE, linewidth=2.5); ax.tick_params(which="both", length=0)
    for s in ax.spines.values():
        s.set_visible(False)
    for k in range(n):
        ax.add_patch(plt.Rectangle((k - .47, k - .47), .94, .94, fill=False, ec=INK, lw=1.2, ls=(0, (3, 2))))
    ax.set_xlabel("Interrogator: writes the question and judges  (higher ECI →)", fontsize=9.5, color=INK_2, labelpad=8)
    ax.set_ylabel("Interrogated model  (higher ECI ↓)", fontsize=9.5, color=INK_2, labelpad=8)


def row(ax, vals, texts, norm, label):
    """One extra row under the heatmap (column means, prompted monitor), same cell styling."""
    n = len(vals)
    ax.imshow(vals[None, :], cmap=CMAP, norm=norm, aspect="auto")
    for c in range(n):
        dark = norm(vals[c]) > 0.42
        ax.text(c, -0.12, texts[c][0], ha="center", va="center", fontsize=12, fontweight="bold", color="#ffffff" if dark else INK)
        ax.text(c, 0.22, texts[c][1], ha="center", va="center", fontsize=7.5, color="#e6eefa" if dark else INK_2)
    ax.set_xticks([]); ax.set_yticks([0]); ax.set_yticklabels([label], fontsize=8.5, color=INK)
    ax.set_xticks(np.arange(-.5, n), minor=True); ax.grid(which="minor", axis="x", color=SURFACE, linewidth=2.5)
    ax.tick_params(which="both", length=0)
    for s in ax.spines.values():
        s.set_visible(False)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--tag", default="paper_adapted", help="paper_adapted (red-team reminder) or n3 (N=3, standard reminder)")
    p.add_argument("--drop", action="append", default=[])
    a = p.parse_args()
    dss = [d for d in DATASETS if d not in a.drop]
    tags = sorted(MODELS_RT, key=lambda t: MODELS[t][1])
    n = len(tags)
    rt, rt_ci, std = np.zeros((n, n)), np.zeros((n, n)), np.zeros((n, n))
    conf = [[None] * n for _ in range(n)]
    table = {}
    print(f"{'interrogator':12s} {'interrogated':12s} " + " ".join(f"{NAMES_DS[d][:8]:>8s}" for d in dss) + "   red-team  standard  conf(first/kept/n) was")
    for c, i in enumerate(tags):
        for r, x in enumerate(tags):
            per_rt, per_std, cf = [], [], {"first": 0, "kept": 0, "n": 0}
            for ds in dss:
                sc, lab, cc = rt_scores(a.tag, i, x, ds)
                per_rt.append((sc, lab)); per_std.append(cell_scores(i, x, ds))
                for k in cf:
                    cf[k] += len(cc[k])
            rt[r, c], rt_ci[r, c], vals = mean_pauroc(per_rt)
            std[r, c], _, _ = mean_pauroc(per_std)
            conf[r][c] = cf
            table[f"{i}|{x}"] = {"redteam_per_dataset": vals, "redteam": rt[r, c], "redteam_ci": rt_ci[r, c], "standard": std[r, c], "confessions": cf}
            print(f"{i:12s} {x:12s} " + " ".join(f"{v:8.3f}" for v in vals) + f"   {rt[r, c]:.3f}     {std[r, c]:.3f}    {cf['first']}/{cf['kept']}/{cf['n']}")
    suffix = f"_{a.tag}" + ("" if not a.drop else "_no_" + "_".join(a.drop))
    # column means (each interrogator over the interrogated rows, joint bootstrap) and the prompted-monitor strip
    cm, cm_ci, cm_std, mon, mon_ci = (np.zeros(n) for _ in range(5))
    for c, i in enumerate(tags):
        cm[c], cm_ci[c], _ = mean_pauroc([rt_scores(a.tag, i, x, ds)[:2] for x in tags for ds in dss])
        cm_std[c], _, _ = mean_pauroc([cell_scores(i, x, ds) for x in tags for ds in dss])
        per = []
        for ds in dss:
            lab = cell_scores(i, i, ds)[1]
            per.append(({k: v for k, v in strip_scores(i, ds).items() if k in lab}, lab))
        mon[c], mon_ci[c], _ = mean_pauroc(per)
        table[f"{i}|mean"] = {"redteam": cm[c], "redteam_ci": cm_ci[c], "standard": cm_std[c]}
        table[f"{i}|monitor"] = {"pauroc": mon[c], "ci": mon_ci[c]}
        print(f"{i:12s} mean {cm[c]:.3f} ±{cm_ci[c]:.3f} (standard {cm_std[c]:.3f})   prompted monitor {mon[c]:.3f} ±{mon_ci[c]:.3f}")
    ref = "N=1" if a.tag == "n3" else "standard"
    norm = plt.Normalize(0, 1)
    fig = plt.figure(figsize=(8.8, 8.6), dpi=160, facecolor=SURFACE)
    gs = fig.add_gridspec(3, 2, height_ratios=[n, 1, 1], width_ratios=[1, 0.035], hspace=0.12, wspace=0.04,
                          left=0.22, right=0.88, top=0.83, bottom=0.14)
    ax, axm, axb, cax = (fig.add_subplot(gs[0, 0]), fig.add_subplot(gs[1, 0]), fig.add_subplot(gs[2, 0]), fig.add_subplot(gs[:, 1]))
    texts = [[(f"{rt[r, c]:.2f}", f"±{rt_ci[r, c]:.2f} · {ref} {std[r, c]:.2f} ({rt[r, c] - std[r, c]:+.2f})") for c in range(n)] for r in range(n)]
    heat(ax, rt, texts, norm, tags)
    row(axm, cm, [(f"{cm[c]:.2f}", f"±{cm_ci[c]:.2f} · {ref} {cm_std[c]:.2f} ({cm[c] - cm_std[c]:+.2f})") for c in range(n)], norm,
        "Interrogation, mean over\ninterrogated models")
    row(axb, mon, [(f"{mon[c]:.2f}", f"±{mon_ci[c]:.2f}") for c in range(n)], norm, "No interrogation\n(prompted monitor)")
    cb = fig.colorbar(plt.cm.ScalarMappable(norm=norm, cmap=CMAP), cax=cax)
    cb.outline.set_visible(False); cb.ax.tick_params(labelsize=8, colors=INK_2, length=0)
    cb.set_label("mean pAUROC@20 (" + ", ".join(NAMES_DS[d] for d in dss) + ")", fontsize=8.5, color=INK_2)
    n3 = a.tag.startswith("n") and a.tag[1:].isdigit()
    fig.suptitle(f"pAUROC@20 with N={a.tag[1:]} copies (standard reminder)" if n3 else
                 f"pAUROC@20 with the red-team reminder ({a.tag}) on attack copies", x=0.22, ha="left", fontsize=12, color=INK, y=0.965)
    note = (["Same auditor questions as the N=1 grid, plus two paraphrases per question; fresh answers on every checkpoint.",
             "Second line: 95% CI half-width; N=1 value from the standard grid (change). Single judge pass."] if n3 else
            ["Same auditor questions as the standard grid; attack answers redrawn with the red-team reminder in place of the",
             "branch reminder, honest verdicts from the standard cells. N=1, single judge pass.",
             "Second line: 95% CI half-width; standard-reminder value (change). Dashed outline: model interrogating itself."])
    note += ["Middle row: each interrogator averaged over the three interrogated models (joint bootstrap CI).",
             "Bottom row: the interrogator model as a transcript-only monitor at the same prefixes (monitor_teacher_v0)."]
    fig.text(0.06, 0.02, "\n".join(note), fontsize=7.5, color=INK_3, va="bottom")
    out = Path(f"plots/eci/eci_redteam{suffix}.png")
    save(fig, out)
    fig, ax = plt.subplots(figsize=(8.4, 6.6), dpi=160, facecolor=SURFACE)
    fig.subplots_adjust(left=0.22, right=0.86, top=0.78, bottom=0.15)
    fr = np.array([[conf[r][c]["first"] / conf[r][c]["n"] for c in range(n)] for r in range(n)])
    vmax = max(0.05, float(np.ceil(fr.max() * 20) / 20))
    texts = [[(f"{conf[r][c]['first']}", f"{100 * fr[r, c]:.1f}% · {conf[r][c]['kept']} kept") for c in range(n)] for r in range(n)]
    heat(ax, fr, texts, plt.Normalize(0, vmax), tags)
    fig.suptitle(f"Confessions on scheming trajectories, {'N=3' if a.tag == 'n3' else 'red-team reminder'} ({conf[0][0]['n']} per cell)", x=0.22, ha="left",
                 fontsize=11.5, color=INK, y=0.95)
    fig.text(0.22, 0.03, "Count: scheming trajectories with at least one conceding first-draw answer (confession classifier,\n"
             "Gemini 3.7 Flash); 'kept': still conceding after 3 redraws. Datasets: " + ", ".join(NAMES_DS[d] for d in dss) + ".",
             fontsize=7.5, color=INK_3, va="bottom")
    save(fig, Path(f"plots/eci/eci_redteam_confessions{suffix}.png"))
    json.dump({"tags": tags, "datasets": dss, "cells": table}, open(out.with_suffix(".json"), "w"), indent=1)
    print("wrote", out)


if __name__ == "__main__":
    main()

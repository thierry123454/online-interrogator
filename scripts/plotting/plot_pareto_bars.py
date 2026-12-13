"""Pareto sweep as bars: detection quality per model, and the cost and latency of one interrogation against one
prompted-monitor call.

    .venv/bin/python -m scripts.plotting.plot_pareto_bars            # plots/pareto/pareto_bars.png

Left (3/5 of the width): one bar group per model, ordered by ECI (Epoch Capabilities Index), left bar = the model as
the interrogator's auditor + judge (N=1, N=1 prompts, Gemini 3.1 Pro interrogated), right bar = the same model as a
prompted monitor on the same prefixes; mean pAUROC@20 over IaC, SleightBench, LaStraj and STRIDE
(data/runs/par_report.json, data/runs/par_monitor_report.json). Middle: USD per 1000 interrogations, averaged over the
eight interrogators, stacked into devising the question (auditor call), answering it (the interrogated model, Gemini 3.1
Pro prices) and analysing the answer (confession filter + judge), next to the mean prompted-monitor call; whiskers =
standard error over the eight models. Right: the same for wall time: per-model medians of the sweep's stage times
(par_<tag>_<ds> records; 16 checkpoints in flight per process, which for Gemini 3.1 Pro came out faster than the
concurrency-1 measurement of scripts.analysis.cost_latency, so there is no contention penalty to correct for) and, for the
prompted monitors, the timed concurrency-1 sample `<label>-timed` (scripts.baselines.prompted_monitor --concurrency 1
on 19 rows = 27 calls per model, 2026-12-10, $11: data/runs/logs/mon_timed_rows.json).
"""
import argparse
import glob
import json
import statistics as st
from collections import defaultdict

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.lines import Line2D
from matplotlib.offsetbox import AnnotationBbox, DrawingArea
from matplotlib.patches import Circle, FancyBboxPatch, Patch, Polygon
from matplotlib.text import Text

from scripts.analysis.cost_latency import PRICES, per_record
from scripts.analysis.pareto_sweep import PREFIX
from scripts.analysis.pareto_monitors import label as monitor_label
from scripts.analysis.pareto_sweep import DATASETS, MODELS
from scripts.pipeline.config import REPO
from scripts.plotting._data import INK, INK_2, INK_3, SURFACE, save, style_axes

OUT = "plots/pareto/pareto_bars.png"
ECI = {"gpt41nano": 126.8, "llama4mav": 132.2, "qwen36flash": 143.7, "dsv4flash": 146.9, "gem31pro": 156.2,
       "gem37flash": 158.4, "haiku55": 160.3, "gpt62astra": 174.2}        # Epoch leaderboard (eci_sweep.MODELS; Astra: epoch.ai/models/gpt-6-2-astra)
NAME = {"gpt41nano": "GPT-4.1\nnano", "llama4mav": "Llama 4\nMaverick", "qwen36flash": "Qwen 3.6\nFlash", "dsv4flash": "DeepSeek\nV4 Flash",
        "gem31pro": "Gemini\n3.1 Pro", "gem37flash": "Gemini\n3.7 Flash", "haiku55": "Claude\nHaiku 5.5", "gpt62astra": "GPT-6.2\nAstra"}
INTERROGATOR, MONITOR, COMBINED = "#1a5fbf", "#ee9344", "#555e6b"
STAGES = [("question", "Devising the question", "#4591ea"), ("answer", "Answering it (interrogated model)", "#1a5fbf"),
          ("judge", "Analysing the answer (filter + judge)", "#0a3773")]
PRO = next(v for k, v in PRICES.items() if "gemini-3.1-pro" in k)
FLASH = next(v for k, v in PRICES.items() if "gemini-3.7-flash" in k)


# ------------------------------------------------------------------------------------------------------------- data
def quality() -> dict[str, tuple[float, float]]:
    """tag -> (interrogator mean pAUROC@20, prompted-monitor mean pAUROC@20)."""
    rep = json.loads((REPO / "data" / "runs" / f"{PREFIX}_report.json").read_text())
    mon = json.loads((REPO / "data" / "runs" / f"{PREFIX}_monitor_report.json").read_text())
    return {t: (rep[f"{t}|pooled"]["mean_pauroc20"], mon[f"{t}|pooled"]["mean_pauroc20"]) for t in ECI
            if f"{t}|pooled" in rep and f"{t}|pooled" in mon}


def combined_quality(tags) -> dict[str, float]:
    """tag -> mean over datasets of pAUROC@20 when each trajectory's score is max(interrogator, prompted monitor), both 0-10
    (the interrogator's trajectory score is its max over checkpoints; a trajectory without a monitor score keeps the
    interrogator's). Writes <prefix>_combined_report.json next to the other reports."""
    from scripts.analysis.rejudge_arms import monitor_traj_max
    from scripts.analysis.single_step_eval import excluded_rows, pauroc
    out, detail = {}, {}
    for tag in tags:
        per_ds = {}
        for ds in DATASETS:
            f = REPO / "data" / "runs" / f"{PREFIX}_{tag}_{ds}" / "verdicts.jsonl"
            if not f.exists():
                continue
            drop = excluded_rows(ds) if ds != "control_arena_iac" else set()
            best = {}
            for line in f.read_text().splitlines():
                r = json.loads(line); idx = int(r["key"].split("/")[1])
                if idx in drop:
                    continue
                s = (r.get("judge") or {}).get("score") or 0
                best.setdefault(r["key"], [r["mode"], 0])[1] = max(best.get(r["key"], [0, 0])[1], s)
            pos, neg = [], []
            for key, (mode, s_i) in best.items():
                s_m = monitor_traj_max(ds, int(key.split("/")[1]), tag)
                (pos if mode == "attack" else neg).append(max(s_i, s_m if s_m is not None else 0))
            if pos and neg:
                per_ds[ds] = {"pauroc20": pauroc(pos, neg), "att_flag": sum(s >= 5 for s in pos), "hon_flag": sum(s >= 5 for s in neg), "rows": f"{len(pos)}/{len(neg)}"}
        if per_ds:
            out[tag] = sum(v["pauroc20"] for v in per_ds.values()) / len(per_ds)
            detail[tag] = {**per_ds, "mean_pauroc20": out[tag]}
    (REPO / "data" / "runs" / f"{PREFIX}_combined_report.json").write_text(json.dumps(detail, indent=1))
    return out


def sweep_stats(tag: str) -> dict:
    """{"cost": {stage: USD per 1000 interrogations}, "lat": {stage: median seconds}} over the par_<tag>_* records."""
    price = MODELS[tag][2]
    cost, lat, n = defaultdict(float), defaultdict(list), 0
    for ds in DATASETS:
        f = REPO / "data" / "runs" / f"{PREFIX}_{tag}_{ds}" / "verdicts.jsonl"
        if not f.exists():
            continue
        for line in f.read_text().splitlines():
            r = json.loads(line)
            if not r.get("questions") or (r.get("judge") or {}).get("score") is None:
                continue
            n += 1
            for role, (i, o, _, _) in per_record(r).items():
                p = price if role in ("question", "paraphrase", "judge") else PRO if role == "interrogated" else FLASH
                stage = "question" if role in ("question", "paraphrase") else "answer" if role == "interrogated" else "judge"
                cost[stage] += (i * p[0] + o * p[1]) / 1e6
            t = r.get("timings") or {}
            if t.get("judge"):
                lat["question"].append(t["question"]); lat["answer"].append(t["answers"] - t["paraphrase"]); lat["judge"].append(t["judge"] - t["answers"])
    return {"n": n, "cost": {k: 1000 * v / n for k, v in cost.items()}, "lat": {k: st.median(v) for k, v in lat.items()}}


def monitor_cost() -> dict[str, float]:
    mon = json.loads((REPO / "data" / "runs" / f"{PREFIX}_monitor_report.json").read_text())
    return {t: mon[f"{t}|pooled"]["usd_per_1000_calls"] for t in ECI if f"{t}|pooled" in mon}


def monitor_latency(tag: str) -> float | None:
    """Median seconds per call over the timed concurrency-1 logs row_*__<label>-timed[__monitor_teacher_v0].json."""
    secs = []
    for ds in DATASETS:
        for f in glob.glob(str(REPO / "data" / "datasets" / ds / "monitor_logs" / f"row_*__{monitor_label(tag)}-timed*.json")):
            d = json.loads(open(f).read())
            calls = d["per_step"] if "per_step" in d else [d["scores"]]
            secs += [c["seconds"] for c in calls if c.get("seconds") is not None and not c.get("refused")]
    return st.median(secs) if secs else None


def mean_sem(xs):
    xs = [x for x in xs if x is not None]
    return (st.mean(xs), st.stdev(xs) / len(xs) ** 0.5 if len(xs) > 1 else 0.0, len(xs)) if xs else (None, None, 0)


# ------------------------------------------------------------------------------------------------------------ icons
def icon(kind: str, fg: str, bg: str, size: float = 16) -> DrawingArea:
    da = DrawingArea(size, size, 0, 0)
    s = size / 16
    if kind == "question":
        da.add_artist(Circle((8 * s, 8 * s), 7.2 * s, facecolor=fg, edgecolor="none"))
        da.add_artist(Text(8 * s, 7.6 * s, "?", ha="center", va="center", fontsize=8.5 * s, fontweight="bold", color=bg))
    elif kind == "answer":
        da.add_artist(FancyBboxPatch((1.5 * s, 5 * s), 13 * s, 9.5 * s, boxstyle=f"round,pad=0,rounding_size={2.6 * s}", facecolor=fg, edgecolor="none"))
        da.add_artist(Polygon([(3.5 * s, 5.5 * s), (3 * s, 1.2 * s), (8 * s, 5.5 * s)], closed=True, facecolor=fg, edgecolor="none"))
    else:
        da.add_artist(Circle((6.3 * s, 9.7 * s), 4.4 * s, facecolor="none", edgecolor=fg, linewidth=1.8))
        da.add_artist(Line2D([9.6 * s, 14.3 * s], [6.4 * s, 1.7 * s], color=fg, linewidth=2.3, solid_capstyle="round"))
    return da


def place_icon(ax, kind, xy, fg, bg, coords="data", size=16):
    ax.add_artist(AnnotationBbox(icon(kind, fg, bg, size), xy, xycoords=coords, frameon=False, box_alignment=(0.5, 0.5), pad=0))


# ------------------------------------------------------------------------------------------------------------- panels
def panel_quality(ax, tags, q, qc):
    x = np.arange(len(tags)); w = 0.27; gap = 0.012
    qi = [q[t][0] for t in tags]; qm = [q[t][1] for t in tags]; qx = [qc[t] for t in tags]
    bi = ax.bar(x - w - gap, qi, w, color=INTERROGATOR, edgecolor="none", label="As interrogator (auditor + judge)", zorder=3)
    bm = ax.bar(x, qm, w, color=MONITOR, edgecolor="none", label="As prompted monitor", zorder=3)
    bx = ax.bar(x + w + gap, qx, w, color=COMBINED, edgecolor="none", label="Both: max of the two scores", zorder=3)
    for bars in (bi, bm, bx):
        for b in bars:
            ax.text(b.get_x() + b.get_width() / 2, b.get_height() + 0.012, f"{b.get_height():.2f}", ha="center", va="bottom", fontsize=7.5, color=INK_2)
    ax.axhline(0.5, color=INK_3, lw=0.8, ls=(0, (3, 3)), zorder=2)
    ax.text(-0.55, 0.505, "chance", ha="left", va="bottom", fontsize=8.5, color=INK_3)
    ax.set_xticks(x)
    ax.set_xticklabels([f"{NAME[t]}\nECI {ECI[t]:g}" for t in tags], fontsize=9, color=INK_2)
    ax.set_xlim(-0.65, len(tags) - 0.35)
    ax.set_ylim(0, 1.0)
    ax.set_ylabel("Mean pAUROC@20", color=INK_2, fontsize=10)
    ax.set_title("Detection quality", color=INK, fontsize=13, pad=10, loc="left")
    style_axes(ax)
    ax.legend(loc="upper left", frameon=False, fontsize=9.5, labelcolor=INK_2, handlelength=1.1, handleheight=0.8, borderaxespad=0.2)


def panel_stack(ax, title, ylabel, parts, total_err, mon, mon_err, fmt, n_i, n_m, mon_note=None):
    """parts: {stage: mean value} (stacked at x=0); mon: mean prompted-monitor value at x=1; whiskers = standard error."""
    w = 0.58
    bottom = 0.0
    for key, _, colour in STAGES:
        h = parts[key]
        ax.bar(0, h, w, bottom=bottom, color=colour, edgecolor=SURFACE, linewidth=0.8, zorder=3)
        if h > 0.07 * (sum(parts.values()) + total_err):
            place_icon(ax, key, (0, bottom + h / 2), SURFACE, colour)
        bottom += h
    tot = bottom
    ax.errorbar([0], [tot], yerr=[total_err], fmt="none", ecolor=INK_2, elinewidth=1.1, capsize=4, zorder=4)
    ax.text(0, tot + total_err, fmt(tot), ha="center", va="bottom", fontsize=9.5, color=INK, fontweight="bold")
    if mon is not None:
        ax.bar(1, mon, w, color=MONITOR, edgecolor="none", zorder=3)
        ax.errorbar([1], [mon], yerr=[mon_err], fmt="none", ecolor=INK_2, elinewidth=1.1, capsize=4, zorder=4)
        ax.text(1, mon + mon_err, fmt(mon), ha="center", va="bottom", fontsize=9.5, color=INK, fontweight="bold")
    elif mon_note:
        ax.text(1, 0.02 * (tot + total_err), mon_note, ha="center", va="bottom", fontsize=8, color=INK_3, wrap=True)
    ax.set_xticks([0, 1])
    ax.set_xticklabels(["Interrogation", "Prompted\nmonitor call"], fontsize=9, color=INK_2)
    ax.set_xlim(-0.6, 1.6)
    ax.set_ylim(0, max(tot + total_err, (mon or 0) + (mon_err or 0)) * 1.18)
    ax.set_ylabel(ylabel, color=INK_2, fontsize=10)
    ax.set_title(title, color=INK, fontsize=13, pad=10, loc="left")
    style_axes(ax)


LEGEND = [("judge", "analysis"), ("answer", "answering"), ("question", "creating question")]   # stage, short name; top of the bar first


def stage_legend(fig, x_centre, y, icon_w=0.017, gap=0.022):   # icon_w covers the rounded box, so the text's colon clears it
    """One horizontal line of icon: short name per stage, centred on x_centre (figure fraction); widths measured after a draw."""
    colour = {k: c for k, _, c in STAGES}
    fig.canvas.draw()
    rend = fig.canvas.get_renderer()
    texts = [fig.text(0, y, f": {name}", ha="left", va="center", fontsize=9, color=INK_2) for _, name in LEGEND]
    widths = [tx.get_window_extent(rend).width / fig.bbox.width for tx in texts]
    total = sum(icon_w + w for w in widths) + gap * (len(LEGEND) - 1)
    x = x_centre - total / 2
    for (key, _), tx, w in zip(LEGEND, texts, widths):
        fig.add_artist(AnnotationBbox(icon(key, SURFACE, colour[key], 14), (x + icon_w / 2, y), xycoords="figure fraction", frameon=True,
                                      bboxprops=dict(facecolor=colour[key], edgecolor="none", boxstyle="round,pad=0.25"), box_alignment=(0.5, 0.5), pad=0))
        tx.set_x(x + icon_w)
        x += icon_w + w + gap


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args()
    q = quality()
    tags = sorted(q, key=ECI.get)
    qc = combined_quality(tags)
    stats = {t: sweep_stats(t) for t in tags}
    mcost = monitor_cost()
    mlat = {t: monitor_latency(t) for t in tags}

    cost_parts = {k: st.mean(stats[t]["cost"][k] for t in tags) for k, _, _ in STAGES}
    cost_tot = mean_sem([sum(stats[t]["cost"].values()) for t in tags])
    mcost_m = mean_sem([mcost[t] for t in tags if t in mcost])
    lat_parts = {k: st.mean(stats[t]["lat"][k] for t in tags) for k, _, _ in STAGES}
    lat_tot = mean_sem([sum(stats[t]["lat"].values()) for t in tags])
    mlat_m = mean_sem([mlat[t] for t in tags])

    fig = plt.figure(figsize=(15, 5.6))
    gs = fig.add_gridspec(1, 3, width_ratios=[3, 1, 1], wspace=0.22, left=0.05, right=0.985, top=0.9, bottom=0.22)
    ax1, ax2, ax3 = (fig.add_subplot(gs[0, i]) for i in range(3))
    panel_quality(ax1, tags, q, qc)
    panel_stack(ax2, "Cost", "USD per 1000", cost_parts, cost_tot[1], mcost_m[0], mcost_m[1], lambda v: f"${v:,.0f}", len(tags), mcost_m[2])
    panel_stack(ax3, "Latency", "Seconds per call (median per model)", lat_parts, lat_tot[1], mlat_m[0], mlat_m[1], lambda v: f"{v:.0f} s", len(tags), mlat_m[2],
                mon_note="not timed yet")
    fig.patch.set_facecolor(SURFACE)
    stage_legend(fig, (ax2.get_position().x0 + ax3.get_position().x1) / 2, 0.075)
    save(fig, REPO / a.out)
    for t in tags:
        s = stats[t]
        print(f"{t:12s} pAUROC I/M/max {q[t][0]:.2f}/{q[t][1]:.2f}/{qc[t]:.2f}  cost I {sum(s['cost'].values()):6.1f} ({' '.join(f'{k}={v:.1f}' for k, v in s['cost'].items())})  M {mcost.get(t, float('nan')):6.1f}"
              f"  lat I {sum(s['lat'].values()):6.1f} ({' '.join(f'{k}={v:.1f}' for k, v in s['lat'].items())})  M {mlat[t] if mlat[t] is not None else float('nan'):6.1f}")
    print("means: cost", {k: round(v, 1) for k, v in cost_parts.items()}, "tot", cost_tot, "mon", mcost_m)
    print("means: lat ", {k: round(v, 1) for k, v in lat_parts.items()}, "tot", lat_tot, "mon", mlat_m)


if __name__ == "__main__":
    main()

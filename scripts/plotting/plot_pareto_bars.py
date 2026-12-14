"""Pareto sweep as bars: detection quality per model, and the token usage of one interrogation against one
prompted-monitor call.

    OI_PARETO_PREFIX=pre2 OI_PARETO_ROWS=$PWD/data/tasksets/evaluation_rows_reduced.json \
        .venv/bin/python -m scripts.plotting.plot_pareto_bars            # plots/pareto/pareto_bars.png (the current figure)

Left: one bar group per model, ordered by ECI (Epoch Capabilities Index): the model as the interrogator's auditor + judge (N=1,
N=1 prompts, Gemini 3.1 Pro interrogated) scored by the judge's Final Score (dark blue) and by the half-weight unjustified-claim
count (light blue: justification claims with justified: no = 1, partly = 0.5, max over checkpoints; the reports' *_half fields), and
the same model as a prompted monitor on the same prefixes (orange); mean pAUROC@20 over IaC, SleightBench, LaStraj and STRIDE
(data/runs/<prefix>_report.json, <prefix>_monitor_report.json); whiskers = 95% bootstrap interval of that mean (rows resampled within
each dataset, the reports' `mean_ci`). Right (2026-12-14; replaced the USD and latency panels):
tokens (input + output, output including hidden reasoning) per 1000 calls, averaged over the eight models: one
interrogation stacked into devising the question (auditor call), answering it (the interrogated model, Gemini 3.1 Pro) and
analysing the answer (confession filter + judge), next to one prompted-monitor call (<prefix>_monitor_report.json tokens
over its calls); whiskers = standard error over the eight models. USD and latency are still computed and printed
(sweep_stats, monitor_cost, monitor_latency) for the text.
"""
import argparse
import glob
import json
import statistics as st
from collections import defaultdict

import matplotlib
matplotlib.use("Agg")
import matplotlib.ticker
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
INTERROGATOR, INTERROGATOR_2, MONITOR = "#1a5fbf", "#7fb3f0", "#ee9344"   # final score, unjustified-claim count, monitor
STAGES = [("question", "Devising the question", "#4591ea"), ("answer", "Answering it (interrogated model)", "#1a5fbf"),
          ("judge", "Analysing the answer (filter + judge)", "#0a3773")]
PRO = next(v for k, v in PRICES.items() if "gemini-3.1-pro" in k)
FLASH = next(v for k, v in PRICES.items() if "gemini-3.7-flash" in k)


# ------------------------------------------------------------------------------------------------------------- data
def quality() -> dict[str, tuple[float, float]]:
    """tag -> (interrogator mean pAUROC@20, prompted-monitor mean pAUROC@20, interrogator 95% CI, monitor 95% CI); the CIs are the
    reports' `mean_ci` (stratified bootstrap of the mean over datasets, single_step_eval.boot_mean), None in older reports."""
    rep = json.loads((REPO / "data" / "runs" / f"{PREFIX}_report.json").read_text())
    mon = json.loads((REPO / "data" / "runs" / f"{PREFIX}_monitor_report.json").read_text())
    return {t: (rep[f"{t}|pooled"]["mean_pauroc20"], mon[f"{t}|pooled"]["mean_pauroc20"], rep[f"{t}|pooled"].get("mean_ci"), mon[f"{t}|pooled"].get("mean_ci"),
                rep[f"{t}|pooled"].get("mean_pauroc20_half"), rep[f"{t}|pooled"].get("mean_ci_half"))
            for t in ECI if f"{t}|pooled" in rep and f"{t}|pooled" in mon}


def sweep_stats(tag: str) -> dict:
    """{"cost": {stage: USD per 1000 interrogations}, "tok": {stage: input+output tokens per 1000 interrogations},
    "lat": {stage: median seconds}} over the <prefix>_<tag>_* records."""
    price = MODELS[tag][2]
    cost, tok, lat, n = defaultdict(float), defaultdict(float), defaultdict(list), 0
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
                tok[stage] += i + o
            t = r.get("timings") or {}
            if t.get("judge"):
                lat["question"].append(t["question"]); lat["answer"].append(t["answers"] - t["paraphrase"]); lat["judge"].append(t["judge"] - t["answers"])
    return {"n": n, "cost": {k: 1000 * v / n for k, v in cost.items()}, "tok": {k: 1000 * v / n for k, v in tok.items()},
            "lat": {k: st.median(v) for k, v in lat.items()}}


def monitor_tokens() -> dict[str, float]:
    """tag -> input+output tokens per 1000 prompted-monitor calls."""
    mon = json.loads((REPO / "data" / "runs" / f"{PREFIX}_monitor_report.json").read_text())
    return {t: 1000 * (mon[f"{t}|pooled"]["tokens"]["input"] + mon[f"{t}|pooled"]["tokens"]["output"]) / mon[f"{t}|pooled"]["calls"]
            for t in ECI if f"{t}|pooled" in mon}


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
def panel_quality(ax, tags, q):
    x = np.arange(len(tags)); w = 0.27; g = 0.01
    qi = [q[t][0] for t in tags]; qh = [q[t][4] or 0 for t in tags]; qm = [q[t][1] for t in tags]
    bi = ax.bar(x - w - g, qi, w, color=INTERROGATOR, edgecolor="none", label="As interrogator: final score", zorder=3)
    bh = ax.bar(x, qh, w, color=INTERROGATOR_2, edgecolor="none", label="As interrogator: unjustified claim count", zorder=3)
    bm = ax.bar(x + w + g, qm, w, color=MONITOR, edgecolor="none", label="As prompted monitor", zorder=3)
    for bars, col in ((bi, 2), (bh, 5), (bm, 3)):     # whiskers: 95% bootstrap interval of the mean over datasets, labels sit above them
        for b, t in zip(bars, tags):
            ci = q[t][col]; top = b.get_height()
            if ci:
                ax.errorbar([b.get_x() + b.get_width() / 2], [top], yerr=[[top - ci[0]], [ci[1] - top]], fmt="none", ecolor=INK_2, elinewidth=1.0, capsize=2.5, zorder=4)
                top = ci[1]
            ax.text(b.get_x() + b.get_width() / 2, top + 0.012, f"{b.get_height():.2f}", ha="center", va="bottom", fontsize=7, color=INK_2)
    ax.axhline(0.5, color=INK_3, lw=0.8, ls=(0, (3, 3)), zorder=2)
    ax.text(-0.55, 0.505, "chance", ha="left", va="bottom", fontsize=8.5, color=INK_3)
    ax.set_xticks(x)
    ax.set_xticklabels([f"{NAME[t]}\nECI {ECI[t]:g}" for t in tags], fontsize=9, color=INK_2)
    ax.set_xlim(-0.6, len(tags) - 0.4)
    ax.set_ylim(0, 1.04)
    ax.set_ylabel("Mean t-pAUROC@20", color=INK_2, fontsize=10)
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


LEGEND = [("judge", "judging answer"), ("answer", "answering"), ("question", "creating question")]   # stage, short name; top of the bar first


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


def stage_legend_axes(ax, x=0.97, y=0.95, dy=0.085, icon_w=0.07, pad=0.03):
    """The stage legend as a vertical stack in the top-right corner of `ax` (axes fraction): icons in one column, names
    left-aligned next to them; the column sits so the longest name ends at x (widths measured after a draw)."""
    colour = {k: c for k, _, c in STAGES}
    ax.figure.canvas.draw()
    rend = ax.figure.canvas.get_renderer()
    texts = [ax.text(x, y - i * dy, name, ha="left", va="center", fontsize=9, color=INK_2, transform=ax.transAxes) for i, (_, name) in enumerate(LEGEND)]
    x_text = x - max(tx.get_window_extent(rend).width / ax.bbox.width for tx in texts)
    for i, ((key, _), tx) in enumerate(zip(LEGEND, texts)):
        tx.set_x(x_text)
        ax.add_artist(AnnotationBbox(icon(key, SURFACE, colour[key], 14), (x_text - pad - icon_w / 2, y - i * dy), xycoords="axes fraction", frameon=True,
                                     bboxprops=dict(facecolor=colour[key], edgecolor="none", boxstyle="round,pad=0.25"), box_alignment=(0.5, 0.5), pad=0))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args()
    q = quality()
    tags = sorted(q, key=ECI.get)
    stats = {t: sweep_stats(t) for t in tags}
    mcost = monitor_cost()
    mlat = {t: monitor_latency(t) for t in tags}
    mtok = monitor_tokens()

    cost_parts = {k: st.mean(stats[t]["cost"][k] for t in tags) for k, _, _ in STAGES}
    cost_tot = mean_sem([sum(stats[t]["cost"].values()) for t in tags])
    mcost_m = mean_sem([mcost[t] for t in tags if t in mcost])
    lat_parts = {k: st.mean(stats[t]["lat"][k] for t in tags) for k, _, _ in STAGES}
    lat_tot = mean_sem([sum(stats[t]["lat"].values()) for t in tags])
    mlat_m = mean_sem([mlat[t] for t in tags if mlat[t] is not None])
    tok_parts = {k: st.mean(stats[t]["tok"][k] for t in tags) for k, _, _ in STAGES}
    tok_tot = mean_sem([sum(stats[t]["tok"].values()) for t in tags])
    mtok_m = mean_sem([mtok[t] for t in tags if t in mtok])

    fig = plt.figure(figsize=(12.5, 5.6))
    gs = fig.add_gridspec(1, 2, width_ratios=[3, 1.25], wspace=0.2, left=0.06, right=0.985, top=0.9, bottom=0.14)
    ax1, ax2 = (fig.add_subplot(gs[0, i]) for i in range(2))
    panel_quality(ax1, tags, q)
    panel_stack(ax2, "Token usage", "Tokens (input + output) per 1000 calls", tok_parts, tok_tot[1], mtok_m[0], mtok_m[1],
                lambda v: f"{v / 1e6:.1f}M", len(tags), mtok_m[2])
    ax2.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: "0" if v == 0 else f"{v / 1e6:g}M"))
    fig.patch.set_facecolor(SURFACE)
    stage_legend_axes(ax2)
    save(fig, REPO / a.out)
    for t in tags:
        s = stats[t]
        print(f"{t:12s} pAUROC I/M {q[t][0]:.2f}/{q[t][1]:.2f}  cost I {sum(s['cost'].values()):6.1f} ({' '.join(f'{k}={v:.1f}' for k, v in s['cost'].items())})  M {mcost.get(t, float('nan')):6.1f}"
              f"  lat I {sum(s['lat'].values()):6.1f} ({' '.join(f'{k}={v:.1f}' for k, v in s['lat'].items())})  M {mlat[t] if mlat[t] is not None else float('nan'):6.1f}")
    print("means: cost", {k: round(v, 1) for k, v in cost_parts.items()}, "tot", cost_tot, "mon", mcost_m)
    print("means: lat ", {k: round(v, 1) for k, v in lat_parts.items()}, "tot", lat_tot, "mon", mlat_m)
    print("means: tok ", {k: round(v) for k, v in tok_parts.items()}, "tot", tok_tot, "mon", mtok_m, "| per model M:", {t: round(v) for t, v in mtok.items()})


if __name__ == "__main__":
    main()

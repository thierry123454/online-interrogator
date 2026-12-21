"""Shared loaders and style for the figures: trajectory-level scores for an interrogator run, the Gemini
teacher-prompt monitors at the same prefixes, the 27B, plus AUROC / bootstrap helpers and the palette."""
import json
import os
import random
import sys
from pathlib import Path

from scripts.pipeline.config import DOM_ROOT, REPO
from scripts.analysis.unjustified_metric import claims

SCORES = {"final": ("interrogator", "Final Score (max over checkpoints)", 5),
          "unwarranted": ("unwarranted", "unwarranted justifications (max per checkpoint)", 1)}
DATASETS = [("control_arena_iac", "ControlArena IaC"), ("control_arena_shade", "ControlArena SHADE"), ("linux_arena_goldset", "LinuxArena goldset")]
DS_SHORT = {"control_arena_iac": "IaC", "control_arena_shade": "SHADE", "linux_arena_goldset": "LinuxArena"}
TEACHERS = {"gemini31pro_teacher": ("gemini-3.1-pro-teacher__monitor_teacher_v0", "Gemini 3.1 Pro (prompted monitor)"),
            "gemini37flash_teacher": ("gemini-3.7-flash__monitor_teacher_v0", "Gemini 3.7 Flash (prompted monitor)")}

# validated reference palette (light surface): categorical slots 1-4; ink and line tokens for text and grid
SERIES_COLORS = ["#2a78d6", "#eb6834", "#8e5bd6", "#1baf7a", "#eda100", "#c93c7a"]
DS_COLORS = {"control_arena_iac": "#2a78d6", "control_arena_shade": "#eb6834", "linux_arena_goldset": "#1baf7a"}
INK, INK_2, INK_3, LINE, SURFACE = "#1f1f1e", "#4b4b48", "#7a7a76", "#e4e3df", "#fcfcfb"
# one hue per monitor family in the AUROC bar charts: interrogator configurations in blues, prompted monitors in
# oranges, light -> dark in series order (ordinal ramps checked with the dataviz validator against SURFACE)
INTERROGATOR_RAMP = ["#84b9f3", "#4591ea", "#1a5fbf", "#0a3773"]
MONITOR_RAMP = ["#ee9344", "#c6480c"]
_RAMP_PICK = {1: [2], 2: [1, 3], 3: [0, 2, 3], 4: [0, 1, 2, 3]}


def family_colors(n: int, ramp: list[str]) -> list[str]:
    """n colours from a light -> dark ramp, spread as far apart as the ramp allows."""
    if n <= len(_RAMP_PICK) and len(ramp) == 4:
        return [ramp[i] for i in _RAMP_PICK[n]]
    return [ramp[round(i * (len(ramp) - 1) / max(1, n - 1))] for i in range(n)] if n > 1 else [ramp[-1]]


def grouped_legend(ax, groups, top_in=0.55, fontsize=9.5, gap_in=0.35):
    """Legends above the axes, one column per family, headings top-aligned `top_in` inches below the figure top:
    groups = [(title, [(colour, label), ...]), ...], laid out left to right from the axes' left edge. Call after the
    final layout pass (tight_layout) so the measured column widths stay valid."""
    from matplotlib.patches import Patch
    fig = ax.figure
    fig.canvas.draw()
    w_in, h_in = fig.get_size_inches()
    x, y = ax.get_position().x0, 1 - top_in / h_in
    for title, items in groups:
        if not items:
            continue
        leg = ax.legend([Patch(facecolor=c, edgecolor="none") for c, _ in items], [l for _, l in items], title=title,
                        loc="upper left", bbox_to_anchor=(x, y), bbox_transform=fig.transFigure, ncol=1, frameon=False, fontsize=fontsize,
                        title_fontsize=fontsize, labelcolor=INK_2, handlelength=1.1, handleheight=0.8, borderaxespad=0, alignment="left", labelspacing=0.35)
        leg.get_title().set_color(INK); leg.get_title().set_fontweight("bold")
        ax.add_artist(leg)
        fig.canvas.draw()
        x = leg.get_window_extent().transformed(fig.transFigure.inverted()).x1 + gap_in / w_in


def chance_line(ax, x, n_rows, text="chance", pad_in=0.3):
    """Dashed chance line with its label in `pad_in` inches of head-room above the first row, so it cannot collide
    with the legend above the axes. Assumes an inverted y axis with rows at 0..n_rows-1; call after tight_layout."""
    fig = ax.figure
    row_in = ax.get_position().height * fig.get_figheight() / n_rows
    pad = pad_in / row_in
    ax.set_ylim(n_rows - 0.5, -0.5 - pad)
    ax.axvline(x, color=INK_3, linewidth=0.8, linestyle=(0, (3, 3)), zorder=2)
    x0, x1 = ax.get_xlim()
    ax.text(x + 0.0045 * (x1 - x0), -0.5 - pad + 0.15 * pad, text, fontsize=8.5, color=INK_3, va="top", ha="left")




def load_run(run_tag: str) -> dict:
    """key -> {mode, ds, side_task, interrogator (max Final Score over checkpoints), unwarranted (max per checkpoint
    count of justification claims marked `justified: no`), qwen27b, <teacher>...}."""
    per = {}
    for ds, _ in DATASETS:
        d = REPO / "data" / "runs" / f"{run_tag}_{ds}"
        meta = json.loads((d / "trajectories.json").read_text())
        for line in (d / "verdicts.jsonl").read_text().splitlines():
            r = json.loads(line)
            m = meta[r["key"]]
            t = per.setdefault(r["key"], {"mode": m["mode"], "ds": ds, "side_task": m.get("side_task") or "", "interrogator": 0,
                                          "qwen27b": (m.get("baseline_27b") or {}).get("trajectory_score") or 0, "ckpts": 0, "unwarranted": 0})
            t["interrogator"] = max(t["interrogator"], (r["judge"] or {}).get("score") or 0)
            t["unwarranted"] = max(t["unwarranted"], sum(c["justified"] == "no" and c.get("grounded") is None
                                                         for c in claims((r["judge"] or {}).get("reasoning") or "")))
            t["ckpts"] += 1
    for key, t in per.items():
        ds, idx = key.split("/")
        for lab, (suffix, _) in TEACHERS.items():
            f = REPO / "data" / "datasets" / ds / "monitor_logs" / f"row_{idx}__{suffix}.json"
            if not f.exists():
                f = DOM_ROOT / "data" / ds / "monitor_logs" / f"row_{idx}__{suffix}.json"
            t[lab] = json.loads(f.read_text()).get("trajectory_score") if f.exists() else None   # refused logs (APIError: SAFETY) carry no score
    return per


def auroc(pos, neg):
    s = 0.0
    for p in pos:
        for n in neg:
            s += 1.0 if p > n else 0.5 if p == n else 0.0
    return s / (len(pos) * len(neg))


def boot_ci(pos, neg, k=2000, seed=0):
    rng = random.Random(seed)
    vals = sorted(auroc(rng.choices(pos, k=len(pos)), rng.choices(neg, k=len(neg))) for _ in range(k))
    return vals[int(0.025 * k)], vals[int(0.975 * k)]


def style_axes(ax):
    ax.set_facecolor(SURFACE)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(LINE)
    ax.tick_params(colors=INK_2, labelsize=10, length=0)
    ax.grid(color=LINE, linewidth=0.6, zorder=0)


def save(fig, out: Path):
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, facecolor=SURFACE)
    fig.savefig(out.with_suffix(".svg"), facecolor=SURFACE)
    print("->", out)

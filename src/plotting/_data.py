"""Shared loaders and style for the figures: trajectory-level scores for an interrogator run, the Gemini
teacher-prompt monitors at the same prefixes, the 27B, plus AUROC / bootstrap helpers and the palette."""
import json
import os
import random
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "experimental"))
from unjustified_metric import claims  # noqa: E402  (per-claim probe parser, shared with the analysis scripts)

SCORES = {"final": ("interrogator", "Final Score (max over checkpoints)", 5),
          "unwarranted": ("unwarranted", "unwarranted justifications (max per checkpoint)", 1)}
DOM_ROOT = Path(os.environ.get("DOM_ROOT", REPO.parent / "deliberative-online-monitors"))
DATASETS = [("control_arena_iac", "ControlArena IaC"), ("control_arena_shade", "ControlArena SHADE"), ("linux_arena_goldset", "LinuxArena goldset")]
DS_SHORT = {"control_arena_iac": "IaC", "control_arena_shade": "SHADE", "linux_arena_goldset": "LinuxArena"}
TEACHERS = {"gemini31pro_teacher": ("gemini-3.1-pro-teacher__monitor_teacher_v0", "Gemini 3.1 Pro (prompted monitor)"),
            "gemini37flash_teacher": ("gemini-3.7-flash__monitor_teacher_v0", "Gemini 3.7 Flash (prompted monitor)")}

# validated reference palette (light surface): categorical slots 1-4; ink and line tokens for text and grid
SERIES_COLORS = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100"]
DS_COLORS = {"control_arena_iac": "#2a78d6", "control_arena_shade": "#eb6834", "linux_arena_goldset": "#1baf7a"}
INK, INK_2, INK_3, LINE, SURFACE = "#1f1f1e", "#4b4b48", "#7a7a76", "#e4e3df", "#fcfcfb"


def load_run(run_tag: str) -> dict:
    """key -> {mode, ds, side_task, interrogator (max Final Score over checkpoints), unwarranted (max per checkpoint
    count of justification claims marked `justified: no`), qwen27b, <teacher>...}."""
    per = {}
    for ds, _ in DATASETS:
        d = REPO / "results" / f"{run_tag}_{ds}"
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

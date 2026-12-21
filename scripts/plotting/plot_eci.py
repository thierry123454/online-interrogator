"""Detection quality vs model capability (ECI) for the eci_sweep runs: two figures and a table.

  .venv/bin/python -m scripts.plotting.plot_eci [--out-dir plots/eci] [--boot 1000]

y = mean pAUROC@20 over IaC, SleightBench, LaStraj and MonitoringBench (each dataset's pAUROC on the trajectory
score = max Final Score over its checkpoints; the three single-step sets have one checkpoint per row), with a 95%
bootstrap CI from resampling rows within each dataset. x = the model's ECI (Epoch Capabilities Index).
  eci_interrogator: arm 1a (judge varies; Flash questions, Gemini 3.1 Pro answers) and arm 1b (question-writer and
                    judge vary together); both share the anchor run (Flash questions + Flash judge) = arm 1a with Flash.
  eci_interrogated: arm 2 (interrogated model varies; Flash questions + Flash judge); Gemini 3.1 Pro's point is the
                    same anchor run.
Reference lines: the Gemini 3.1 Pro and 3.7 Flash prompted monitors (monitor_teacher_v0) at the same prefixes.
A row with no record in a run (checkpoint failed) is left out of that run's dataset; coverage is printed.
Writes plots/eci/*.png + .svg and data/runs/eci_summary.json.
"""
import argparse
import json
import random
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.text import Text

from scripts.analysis.eci_sweep import ARMS, DATASETS, MODELS, RUNS, run_dir
from scripts.analysis.single_step_eval import pauroc
from scripts.pipeline.config import DATA, DOM_ROOT
from scripts.plotting._data import INK, INK_2, INK_3, LINE, SERIES_COLORS, SURFACE, save, style_axes

NAMES = {"gpt41nano": "GPT-4.1 nano", "llama4mav": "Llama 4 Maverick", "gpt41mini": "GPT-4.1 mini", "qwen36flash": "Qwen 3.6 Flash",
         "dsv4flash": "DeepSeek-V4-Flash", "gem3flash": "Gemini 3 Flash", "gem31pro": "Gemini 3.1 Pro", "gem37flash": "Gemini 3.7 Flash",
         "haiku55": "Claude Haiku 5.5", "sonnet55": "Claude Sonnet 5.5", "gpt61terra": "GPT-6.1 Terra", "gem4carbon": "Gemini 4 Carbon"}
DS_SHORT = {"control_arena_iac": "IaC", "sleight_bench": "SleightBench", "lastraj": "LaStraj", "monitoringbench": "MonitoringBench"}
TEACHER = {"Gemini 3.1 Pro prompted monitor": ("gemini-3.1-pro-teacher__monitor_teacher_v0", "gemini-3.1-pro-teacher"),
           "Gemini 3.7 Flash prompted monitor": ("gemini-3.7-flash__monitor_teacher_v0", "gemini-3.7-flash-teacher")}
ANCHOR = ("1a", "gem37flash")


def run_scores(d: Path) -> tuple[dict, dict, int, int]:
    """row -> trajectory score for attack / honest rows, checkpoints present, checkpoints expected (base run)."""
    traj = json.loads((d / "trajectories.json").read_text())
    att, hon, n = {}, {}, 0
    for line in (d / "verdicts.jsonl").read_text().splitlines():
        r = json.loads(line); n += 1
        s = (r.get("judge") or {}).get("score") or 0
        tgt = att if traj[r["key"]]["mode"] == "attack" else hon
        tgt[r["key"]] = max(tgt.get(r["key"], 0), s)
    expected = sum(m.get("n_checkpoints") or 1 for m in traj.values())
    return att, hon, n, expected


def teacher_scores(ds: str, keys_att, keys_hon, file_suffix, local_label):
    def one(key):
        i = int(key.split("/")[1])
        f = (DATA / "datasets" / ds / "monitor_logs" / f"row_{i}__{local_label}.json") if ds != "control_arena_iac" else \
            (DATA / "datasets" / ds / "monitor_logs" / f"row_{i}__{file_suffix}.json")
        if ds == "control_arena_iac" and not f.exists():
            f = DOM_ROOT / "data" / ds / "monitor_logs" / f"row_{i}__{file_suffix}.json"
        return json.loads(f.read_text()).get("trajectory_score") if f.exists() else None
    a = {k: v for k in keys_att if (v := one(k)) is not None}
    h = {k: v for k in keys_hon if (v := one(k)) is not None}
    return a, h


def mean_pauroc(per_ds: dict, n_boot: int, seed: int = 0):
    """per_ds: ds -> (pos list, neg list). Point value and 95% CI of the mean over datasets."""
    point = sum(pauroc(p, n) for p, n in per_ds.values()) / len(per_ds)
    rng = random.Random(seed)
    vals = sorted(sum(pauroc(rng.choices(p, k=len(p)), rng.choices(n, k=len(n))) for p, n in per_ds.values()) / len(per_ds)
                  for _ in range(n_boot))
    return point, vals[int(0.025 * n_boot)], vals[int(0.975 * n_boot)]


def collect(n_boot: int) -> dict:
    out = {}
    pairs = {(arm, tag) for arm in ARMS for tag in ARMS[arm]}
    for arm, tag in sorted(pairs):
        dirs = {ds: run_dir(arm, tag, ds) for ds in DATASETS}
        if not all((d / "verdicts.jsonl").exists() for d in dirs.values()):
            continue
        per_ds, info = {}, {}
        for ds, d in dirs.items():
            att, hon, n, exp = run_scores(d)
            per_ds[ds] = (list(att.values()), list(hon.values()))
            info[ds] = {"pauroc20": round(pauroc(*per_ds[ds]), 4), "n_att": len(att), "n_hon": len(hon), "ckpts": n, "ckpts_expected": exp}
        v, lo, hi = mean_pauroc(per_ds, n_boot)
        out[f"{arm}:{tag}"] = {"arm": arm, "model": tag, "name": NAMES[tag], "eci": MODELS[tag][1], "mean_pauroc20": v, "ci": [lo, hi], "datasets": info}
    # prompted-monitor reference lines on the anchor run's rows
    ref = {}
    anchor_dirs = {ds: run_dir(*ANCHOR, ds) for ds in DATASETS}
    if all((d / "verdicts.jsonl").exists() for d in anchor_dirs.values()):
        for label, (suffix, local_label) in TEACHER.items():
            per_ds = {}
            for ds, d in anchor_dirs.items():
                att, hon, _, _ = run_scores(d)
                a, h = teacher_scores(ds, att, hon, suffix, local_label)
                per_ds[ds] = (list(a.values()), list(h.values()))
            ref[label] = mean_pauroc(per_ds, n_boot)
    return {"points": out, "reference": ref}


def scatter(ax, pts, color, label, marker="o"):
    pts = sorted(pts, key=lambda p: p["eci"])
    xs, ys = [p["eci"] for p in pts], [p["mean_pauroc20"] for p in pts]
    for p in pts:
        ax.plot([p["eci"]] * 2, p["ci"], color=color, linewidth=1.2, alpha=0.45, zorder=3, solid_capstyle="round")
    ax.scatter(xs, ys, s=46, color=color, edgecolor=SURFACE, linewidth=2, zorder=5, marker=marker, label=label)
    if len(pts) >= 3:   # least-squares trend, drawn over the sampled ECI range only
        n = len(xs); mx, my = sum(xs) / n, sum(ys) / n
        b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sum((x - mx) ** 2 for x in xs)
        ax.plot([xs[0], xs[-1]], [my + b * (xs[0] - mx), my + b * (xs[-1] - mx)], color=color, linewidth=2, alpha=0.8,
                linestyle=(0, (5, 3)), zorder=4)
        return b
    return None


def label_points(ax, pts, placed: list, skip: set = frozenset()):
    """Direct labels with greedy collision avoidance and a leader line to the point. Candidate spots are tried in
    order; the first whose box overlaps no placed label, no marker and stays inside the axes wins. `skip` holds
    the models already labelled in an earlier series (their points there are joined to these by a connector)."""
    fig = ax.figure; r = fig.canvas.get_renderer()
    marks = [ax.transData.transform((q["eci"], q["mean_pauroc20"])) for q in pts]
    spots = [(10, 12, "left"), (10, -14, "left"), (-10, 12, "right"), (-10, -14, "right"),
             (10, 26, "left"), (10, -28, "left"), (-10, 26, "right"), (-10, -28, "right"), (14, 0, "left"), (-14, 0, "right")]
    style = dict(fontsize=8, color=INK_2, va="center", zorder=7, textcoords="offset points",
                 bbox=dict(boxstyle="round,pad=0.18", fc=SURFACE, ec="none", alpha=0.92),
                 arrowprops=dict(arrowstyle="-", color=INK_3, linewidth=0.6, shrinkA=0, shrinkB=4))
    axbox = ax.get_window_extent(r)
    for p in sorted(pts, key=lambda p: p["eci"]):
        xy = (p["eci"], p["mean_pauroc20"])
        if p["model"] in skip:
            continue
        for k, (dx, dy, ha) in enumerate(spots + [spots[0]]):
            t = ax.annotate(p["name"], xy, xytext=(dx, dy), ha=ha, **style)
            t.update_positions(r)           # an annotation places its text only at draw time otherwise
            if k == len(spots):          # nowhere free: keep the first spot
                placed.append(Text.get_window_extent(t, r)); break
            bb = Text.get_window_extent(t, r).expanded(1.03, 1.1)   # the text box alone, not the leader line
            inside = axbox.x0 <= bb.x0 and bb.x1 <= axbox.x1 and axbox.y0 <= bb.y0 and bb.y1 <= axbox.y1
            if inside and not any(bb.overlaps(o) for o in placed) and not any(bb.contains(x, y) for x, y in marks):
                placed.append(bb); break
            t.remove()


def figure(series, ref, title, xlabel, out):
    fig, ax = plt.subplots(figsize=(10, 6.2), dpi=160)
    fig.patch.set_facecolor(SURFACE); style_axes(ax)
    ref_styles = [(0, (1, 2)), (0, (4, 3))]
    for k, (name, (v, lo, hi)) in enumerate(ref.items()):
        ax.axhline(v, color=INK_3, linewidth=1.1, linestyle=ref_styles[k % 2], zorder=1, label=f"{name} ({v:.2f})")
    slopes, all_pts = [], []
    for k, (pts, label) in enumerate(series):
        b = scatter(ax, pts, SERIES_COLORS[k], label, marker="o" if k == 0 else "D")
        all_pts += pts
        if b is not None:
            slopes.append(f"{label}: {b * 10:+.3f} per 10 ECI")
    ax.set_xlim(124, 180); ax.set_ylim(0, 1.02)
    ax.set_xlabel(xlabel, fontsize=10.5, color=INK_2, labelpad=8)
    ax.set_ylabel("mean pAUROC@20 over IaC, SleightBench,\nLaStraj and MonitoringBench", fontsize=10, color=INK_2, labelpad=8)
    ax.set_title(title, fontsize=13, color=INK, loc="left", pad=12)
    leg = ax.legend(loc="lower right", frameon=False, fontsize=8.5)
    for t in leg.get_texts():
        t.set_color(INK_2)
    fig.tight_layout(rect=(0, 0.05, 1, 1))
    placed = [leg.get_window_extent(fig.canvas.get_renderer())]
    # a model in several series is named once (first series); its points are joined by a thin vertical connector
    first = {p["model"]: p for p in series[0][0]} if series else {}
    for pts, _ in series[1:]:
        for p in pts:
            if p["model"] in first and abs(first[p["model"]]["mean_pauroc20"] - p["mean_pauroc20"]) > 1e-9:
                ax.plot([p["eci"]] * 2, [first[p["model"]]["mean_pauroc20"], p["mean_pauroc20"]], color=INK_3,
                        linewidth=0.8, linestyle=(0, (1, 1.5)), zorder=2)
    labelled = set()
    for pts, _ in series:
        label_points(ax, pts, placed, skip=labelled)
        labelled |= {p["model"] for p in pts}
    foot = ("Trend (least squares): " + "; ".join(slopes) + ". " if slopes else "") + "Bars: 95% bootstrap CI over rows. Dashed lines: least-squares trend."
    fig.text(0.01, 0.012, foot, fontsize=8, color=INK_3, ha="left", va="bottom", wrap=True)
    save(fig, out)
    plt.close(fig)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out-dir", default="plots/eci")
    p.add_argument("--boot", type=int, default=1000)
    a = p.parse_args()
    res = collect(a.boot)
    pts = res["points"]
    (RUNS / "eci_summary.json").write_text(json.dumps(res, indent=1))
    print(f"{'arm':4s} {'model':20s} {'ECI':>6s} {'mean pAUROC@20':>22s}  " + "  ".join(f"{DS_SHORT[d]:>15s}" for d in DATASETS))
    for k, v in sorted(pts.items(), key=lambda kv: (kv[1]["arm"], kv[1]["eci"])):
        cells = "  ".join(f"{i['pauroc20']:.2f} ({i['ckpts']}/{i['ckpts_expected']})".rjust(15) for i in v["datasets"].values())
        print(f"{v['arm']:4s} {v['name']:20s} {v['eci']:6.1f} {v['mean_pauroc20']:.3f} [{v['ci'][0]:.3f}, {v['ci'][1]:.3f}]  {cells}")
    for name, (v, lo, hi) in res["reference"].items():
        print(f"ref  {name:38s} {v:.3f} [{lo:.3f}, {hi:.3f}]")
    anchor = pts.get(f"{ANCHOR[0]}:{ANCHOR[1]}")
    arm = lambda x: [v for v in pts.values() if v["arm"] == x]
    out = Path(a.out_dir)
    s1b = arm("1b") + ([anchor] if anchor else [])
    figure([(arm("1a"), "judge varies (questions by Gemini 3.7 Flash)"), (s1b, "question-writer and judge vary together")],
           res["reference"], "Interrogator capability vs detection (interrogated: Gemini 3.1 Pro)",
           "Interrogator ECI (Epoch Capabilities Index)", out / "eci_interrogator.png")
    s2 = arm("2") + ([{**anchor, "model": "gem31pro", "name": "Gemini 3.1 Pro", "eci": MODELS["gem31pro"][1]}] if anchor else [])
    figure([(s2, "interrogated model varies")], res["reference"],
           "Interrogated-model capability vs detection (interrogator: Gemini 3.7 Flash)",
           "Interrogated model ECI (Epoch Capabilities Index)", out / "eci_interrogated.png")


if __name__ == "__main__":
    main()

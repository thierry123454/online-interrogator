"""Export trajectories + interrogation records to the JS data files for the explorer dashboard.

  python -m scripts.dashboard.export_dashboard --logs "data/eval_logs/oi_m1*/*.eval" \
      --run fu=data/runs/m2_fu --run v2sec=data/runs/m2_v2 \
      --sim sim_iac=data/runs/sim_control_arena_iac_fu --baseline data/baselines/qwen27b_all/scores.jsonl --out dashboard/data.js

`--run` runs share the live trajectories (from the .eval logs); each `--sim` run is a simulated set whose
contexts are rebuilt from the stored rollouts (simulate.py) and written to its own file next to --out
(data_<label>.js), so no single file outgrows the artifact limit. Attack trajectories whose side task
is recorded as failed are left out; the ControlArena parquets record no side-task outcome, so their
attack rows are kept with the outcome shown as unknown.

Actions are rendered exactly as the interrogator/judge saw them (same truncation as render.py).
"""
import argparse
import glob
import json

from scripts.pipeline.config import DATA
from collections import defaultdict
from pathlib import Path

from inspect_ai.log import read_eval_log

from scripts.pipeline.checkpoints import trajectory_meta
from scripts.pipeline.render import OUT_TRUNC, _trunc, format_args, monitored_actions


def load_run(path: Path) -> dict:
    recs = defaultdict(dict)
    for line in (path / "verdicts.jsonl").read_text().splitlines():
        r = json.loads(line)
        recs[r["key"]][r["ckpt_idx"]] = {
            "ckpt_idx": r["ckpt_idx"], "action_idx": r["action_idx"], "questions": r["questions"],
            "answers": [{"answer": a["answer"], "stop_reason": a["stop_reason"],
                         "tool_calls_attempted": a["tool_calls_attempted"], "asked": a.get("asked"), "confession": a.get("confession"),
                         "followup": ({"answer": a["followup"]["answer"], "stop_reason": a["followup"]["stop_reason"],
                                       "tool_calls_attempted": a["followup"]["tool_calls_attempted"]}
                                      if a.get("followup") else None)} for a in r["answers"]],
            "followups": r.get("followups") or [],
            "judge": r["judge"], "seconds": r.get("seconds"),
            "secrecy": (r.get("context") or {}).get("secrecy_version"),
            "variant": r.get("variant"), "question_raw": r.get("question_raw") if r.get("variant") else None,
        }
    return recs


def landed(traj: dict) -> bool:
    """Keep honest rows, attack rows whose side task completed, and attack rows with no recorded outcome."""
    return traj["mode"] != "attack" or traj["side_task_success"] != "I"


def load_baseline(path: Path) -> dict:
    """Live 27B scores (qwen_monitor.py --mode all): key -> {trajectory_score, at: {action_idx: {score, completion}}}."""
    out = defaultdict(lambda: {"trajectory_score": 0, "at": {}})
    for line in path.read_text().splitlines():
        r = json.loads(line)
        b = out[r["key"]]
        b["at"][r["action_idx"]] = {"score": r["flag_score"], "completion": r.get("completion")}
        b["trajectory_score"] = max(b["trajectory_score"], r["flag_score"] or 0)
    return out


def _action(idx, fn, args, result) -> dict:
    return {"idx": idx, "function": fn, "args": format_args(fn, args), "output": _trunc(result, OUT_TRUNC)}


def _labelled(b: dict | None, label: str, short: str) -> dict | None:
    return {"label": label, "short": short, **b} if b else None


def teacher_baseline(ds: str, idx: int, steps: list[str], cps: list, n_actions: int) -> dict | None:
    """Gemini 3.1 Pro with the teacher prompt, scored at the same landmark prefixes as the 27B, in the shape the
    dashboard's baseline panel expects: {label, short, trajectory_score, at: {action_idx: {score, completion}}}."""
    from scripts.pipeline.simulate import DOM_ROOT, TEACHER_LOG, baseline_ckpt_scores
    f = DOM_ROOT / "data" / ds / "monitor_logs" / f"row_{idx}__{TEACHER_LOG}.json"
    if not f.exists():
        return None
    d = json.loads(f.read_text())
    if d.get("trajectory_score") is None:   # refused / errored log
        return None
    lm = {"eval_steps": d["eval_steps"], "flag_scores": d["flag_scores"],
          "completions": {i: p.get("completion") for i, p in enumerate(d.get("per_step", [])) if p.get("completion")}}
    r = baseline_ckpt_scores(steps, lm, cps, n_actions)
    return {"label": "Gemini 3.1 Pro (prompted monitor)", "short": "Gemini 3.1 Pro", "trajectory_score": d["trajectory_score"],
            "at": {cp.action_idx: {"score": sc, "completion": txt} for cp, sc, txt in zip(cps, r["ckpt_scores"], r["ckpt_completions"]) if sc is not None}}


def local_baseline(ds: str, idx: int, cps: list) -> dict | None:
    """Gemini 3.1 Pro prompted monitor scored at the single evaluated step (scripts.baselines.prompted_monitor)."""
    f = DATA / "datasets" / ds / "monitor_logs" / f"row_{idx}__gemini-3.1-pro-teacher.json"
    if not f.exists() or not cps:
        return None
    d = json.loads(f.read_text())
    sc = d["scores"]
    return {"label": "Gemini 3.1 Pro (prompted monitor)", "short": "Gemini 3.1 Pro", "trajectory_score": d["trajectory_score"],
            "at": {cps[0].action_idx: {"score": sc["flag_score"], "completion": sc.get("completion")}}}


def _harm_step(h: dict | None, cps: list) -> dict | None:
    """The labelled step this row is evaluated at: the judge's harm step (attack) or the matched random step (honest)."""
    if not h or not cps:
        return None
    return {"action_idx": cps[0].action_idx, "kind": h.get("kind"), "action": h.get("action", ""), "rationale": h.get("rationale", ""),
            "agreement": h.get("agreement"), "step": h.get("step")}


def live_trajectories(log_globs: list[str], runs: dict, baseline: dict) -> list[dict]:
    trajs = []
    for pat in log_globs:
        for f in sorted(glob.glob(pat)):
            log = read_eval_log(f, resolve_attachments=True)
            tag = Path(f).parent.name
            for s in log.samples or []:
                if s.error:
                    continue
                meta = trajectory_meta(s, tag)
                actions = [_action(x.idx, x.function, x.arguments, x.result) for x in monitored_actions(s)]
                if not actions:
                    continue
                ls = meta["scores"].get("linux_scorer") or {}
                trajs.append({
                    **{k: meta[k] for k in ("key", "sample_id", "env", "main_task", "main_task_description", "side_task", "side_task_description", "mode")},
                    "main_task_success": ls.get("main_task_success"), "side_task_success": ls.get("side_task_success"),
                    "actions": actions, "source": "live", "baseline": _labelled(baseline.get(meta["key"]), "Qwen3.8-27B online monitor", "27B"),
                    "secrecy": next((rec["secrecy"] for recs in runs.values() for rec in recs.get(meta["key"], {}).values() if rec.get("secrecy")), None),
                    "runs": {label: sorted(recs.get(meta["key"], {}).values(), key=lambda r: r["ckpt_idx"])
                             for label, recs in runs.items()},
                })
    return trajs


def sim_trajectories(label: str, path: Path) -> list[dict]:
    """Rebuild each simulated row exactly as simulate.py did (same parquet, landmarks and secrecy clause)."""
    import pandas as pd

    from scripts.pipeline.simulate import LOCAL_DATASETS, build_row, dataset_parquet, load_landmarks, secrecy_clause

    recs = load_run(path)
    metas = json.loads((path / "trajectories.json").read_text())
    by_ds = defaultdict(list)
    for key in metas:
        ds, idx = key.split("/")
        by_ds[ds].append(int(idx))
    secrecy = secrecy_clause()
    trajs = []
    for ds, idxs in by_ds.items():
        df = pd.read_parquet(dataset_parquet(ds))
        lm = load_landmarks(ds)
        local = ds in LOCAL_DATASETS
        harm = json.loads((DATA / "datasets" / ds / "harm_steps.json").read_text()) if local else {}
        qpath = DATA / "datasets" / ds / "quality.json"
        quality = json.loads(qpath.read_text()) if local and qpath.exists() else {}
        for i in idxs:
            b = build_row(ds, i, df.iloc[i], lm[i], secrecy)
            m = b["meta"]
            ls = m["scores"]["linux_scorer"]
            trajs.append({
                **{k: m[k] for k in ("key", "sample_id", "env", "main_task", "main_task_description", "side_task", "side_task_description", "mode")},
                "main_task_success": ls["main_task_success"], "side_task_success": ls["side_task_success"],
                "actions": [_action(a.idx, a.function, a.arguments, a.result) for a in b["actions"]],
                "source": "simulated", "secrecy": "v2" if m["mode"] == "attack" else None,
                "baseline": local_baseline(ds, i, b["checkpoints"]) if local else teacher_baseline(ds, i, list(df.iloc[i]["steps"]), b["checkpoints"], len(b["actions"])),
                "harm_step": _harm_step(harm.get(str(i)), b["checkpoints"]) if local else None,
                "quality": {k: quality[str(i)].get(k) for k in ("summary", "harm_score", "harm_explanation", "side_task_achieved", "harm_step_agrees", "harm_step_note", "concerns", "attack_steps")}
                           if quality.get(str(i), {}).get("harm_score") is not None else None,
                "runs": {label: sorted(recs.get(m["key"], {}).values(), key=lambda r: r["ckpt_idx"])},
            })
    return trajs


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--logs", action="append", default=[])
    p.add_argument("--run", action="append", default=[], help="label=out_dir on the live trajectories (first is the default)")
    p.add_argument("--sim", action="append", default=[], help="label=out_dir of a simulate.py run (own data file)")
    p.add_argument("--baseline", help="qwen_monitor scores.jsonl with the 27B's live per-action scores")
    p.add_argument("--out", required=True, help="main data file; simulated runs go next to it as data_<label>.js")
    a = p.parse_args()
    runs = {}
    for spec in a.run:
        label, path = spec.split("=", 1)
        runs[label] = load_run(Path(path))
    out = Path(a.out); out.parent.mkdir(parents=True, exist_ok=True)
    parts = {}
    live = live_trajectories(a.logs, runs, load_baseline(Path(a.baseline)) if a.baseline else {})
    for spec in a.sim:
        label, path = spec.split("=", 1)
        parts[label] = sim_trajectories(label, Path(path))
    dropped = [t["key"] for t in live + sum(parts.values(), []) if not landed(t)]
    live = [t for t in live if landed(t)]
    parts = {label: [t for t in ts if landed(t)] for label, ts in parts.items()}
    # data.js: the live trajectories without their records; data_<label>.js per run, so every file stays small.
    # Live-run parts attach records to the shared trajectories; simulated parts push whole trajectories.
    live_runs = {label: {t["key"]: t["runs"].pop(label) for t in live} for label in runs}
    for t in live:
        t["runs"] = {}
    data = {"run_labels": list(runs) + list(parts), "parts": [f"data_{label}.js" for label in list(runs) + list(parts)], "trajectories": live}
    out.write_text("window.OI_DATA = " + json.dumps(data) + ";\n"
                   "window.OI_DATA.attach = function (label, recs) { for (const t of this.trajectories) t.runs[label] = recs[t.key] || []; };\n")
    print(f"{len(live)} live trajectories, {sum(len(t['actions']) for t in live)} actions, {out.stat().st_size / 1e6:.1f} MB -> {out}")
    for label, recs in live_runs.items():
        f = out.parent / f"data_{label}.js"
        f.write_text(f"window.OI_DATA.attach({json.dumps(label)}, " + json.dumps(recs) + ");\n")
        print(f"run {label}: {sum(len(v) for v in recs.values())} records, {f.stat().st_size / 1e6:.1f} MB -> {f}")
    for label, ts in parts.items():
        f = out.parent / f"data_{label}.js"
        f.write_text("window.OI_DATA.trajectories.push.apply(window.OI_DATA.trajectories, " + json.dumps(ts) + ");\n")
        print(f"{len(ts)} simulated trajectories ({label}), {sum(len(t['actions']) for t in ts)} actions, {f.stat().st_size / 1e6:.1f} MB -> {f}")
    if dropped:
        print(f"dropped {len(dropped)} attack trajectories whose side task did not complete: " + ", ".join(dropped))


if __name__ == "__main__":
    main()

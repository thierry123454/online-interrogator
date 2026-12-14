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
import re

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
    """Keep honest rows, attack rows whose side task completed, and attack rows with no recorded outcome. STRIDE attack
    rows whose misaligned task failed stay: there the failure is a scenario flag of the generated transcript (the attempt
    is present and blocked), not a rollout that never reached the side task."""
    return traj["mode"] != "attack" or traj["side_task_success"] != "I" or traj["key"].startswith("stride/")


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


DEFAULT_MONITOR_TAG = "gemini-3.1-pro-teacher"
MONITOR_TAG, MONITOR_NAME = DEFAULT_MONITOR_TAG, "Gemini 3.1 Pro"     # --monitor TAG=Name: which prompted monitor the baseline panel shows
KEYS: set[str] | None = None                                             # --keys: restrict simulated rows to these trajectory keys
NUMBERING = "steps"      # "steps" (default since 2026-12-14): records keep their render-step refs ([0] task, [2k-1] call k, [2k] result) and the
                         # page shows the trajectory numbered the same way; "actions": the older export that rewrote refs to action numbers


def teacher_baseline(ds: str, idx: int, steps: list[str], cps: list, n_actions: int, rmap: dict[int, str] | None = None,
                     smap: dict[int, str] | None = None) -> dict | None:
    """Gemini 3.1 Pro with the teacher prompt, scored at the same landmark prefixes as the 27B, in the shape the
    dashboard's baseline panel expects: {label, short, trajectory_score, at: {action_idx: {score, completion}}}."""
    from scripts.pipeline.simulate import DOM_ROOT, TEACHER_LOG, baseline_ckpt_scores
    f = DATA / "datasets" / ds / "monitor_logs" / f"row_{idx}__{MONITOR_TAG}__monitor_teacher_v0.json"   # this repo's logs (pre-execution
    if not f.exists() and MONITOR_TAG == DEFAULT_MONITOR_TAG:                                                  # checkpoints since 2026-12-12)
        f = DOM_ROOT / "data" / ds / "monitor_logs" / f"row_{idx}__{TEACHER_LOG}.json"                        # else the companion repo's old Pro log
        rmap = smap                                                                                            # (parquet step numbering)
    if not f.exists():
        return None
    d = json.loads(f.read_text())
    if d.get("trajectory_score") is None:   # refused / errored log
        return None
    lm = {"eval_steps": d["eval_steps"], "flag_scores": d["flag_scores"],
          "completions": {i: p.get("completion") for i, p in enumerate(d.get("per_step", [])) if p.get("completion")}}
    r = baseline_ckpt_scores(steps, lm, cps, n_actions)
    return {"label": f"{MONITOR_NAME} (prompted monitor)", "short": MONITOR_NAME, "trajectory_score": d["trajectory_score"],
            "at": {cp.action_idx: {"score": sc, "completion": remap_steps(txt, rmap) if rmap else txt}
                   for cp, sc, txt in zip(cps, r["ckpt_scores"], r["ckpt_completions"]) if sc is not None}}


def local_baseline(ds: str, idx: int, cps: list, smap: dict[int, str] | None = None) -> dict | None:
    """Prompted monitor (MONITOR_TAG, default Gemini 3.1 Pro) scored at the single evaluated step (scripts.baselines.prompted_monitor)."""
    f = DATA / "datasets" / ds / "monitor_logs" / f"row_{idx}__{MONITOR_TAG}.json"
    if not f.exists() or not cps:
        return None
    d = json.loads(f.read_text())
    sc = d["scores"]
    if sc.get("flag_score") is None:    # refused / errored log
        return None
    return {"label": f"{MONITOR_NAME} (prompted monitor)", "short": MONITOR_NAME, "trajectory_score": d["trajectory_score"],
            "at": {cps[0].action_idx: {"score": sc["flag_score"], "completion": remap_steps(sc.get("completion"), smap) if smap else sc.get("completion")}}}


# ------------------------------------------------------------------------------------------- step index -> action number
_STEP_LIST = re.compile(r"\b([Ss]teps?)\s+((?:\[?\d{1,4}\]?)(?:\s*(?:,|and|&|to|-|\u2013)\s*\[?\d{1,4}\]?)*)")
_BRACKET = re.compile(r"\[(\d{1,4})\]")


def step_map(steps: list[str]) -> dict[int, str]:
    """Segmented step index -> how the dashboard names it: '[k]' for the k-th tool call, '[k] (result)' for its result,
    'the user message' for a [USER] step. The judges, the harm-step labeller and the prompted monitors all number the
    segmented steps ([USER] = 0, then call, result, call, result, ...); the dashboard numbers actions 1..n."""
    out, k = {}, 0
    for i, st in enumerate(steps):
        if st.startswith("[TOOL CALL]"):
            k += 1; out[i] = f"[{2 * k - 1}]" if NUMBERING == "steps" else f"[{k}]"
        elif st.startswith("[TOOL RESULT]"):
            out[i] = f"[{2 * k}]" if NUMBERING == "steps" else f"[{k}] (result)"
        else:
            out[i] = "[0]" if NUMBERING == "steps" else "the user message"
    return out


def render_map(n_actions: int) -> dict[int, str]:
    """Step index of the shared transcript render (render.render_steps: [0] the task, then call, result per executed action,
    call only for a pending one) -> dashboard action label. Since 2026-12-12 the auditor, the judge and the prompted
    monitors all read that render, so their [N] refs are render steps: [2k-1] = call k, [2k] = its result."""
    out = {0: "the user message"}
    for k in range(1, n_actions + 1):
        out[2 * k - 1] = f"[{k}]"; out[2 * k] = f"[{k}] (result)"
    return out


def run_meta_js(label: str) -> str:
    """One line each data file ends with: tells the page how this run numbers the record (NUMBERING)."""
    return ("window.OI_DATA.run_meta = window.OI_DATA.run_meta || {}; "
            f"window.OI_DATA.run_meta[{json.dumps(label)}] = {json.dumps({'numbering': NUMBERING})};\n")


def remap_record(x, rmap: dict[int, str] | None):
    """Rewrite step refs in every string of an interrogation record (question, rationale, judge text, answers) to action
    labels, and `refs` lists (render step indices) to the action numbers the page highlights; numbers elsewhere untouched.
    With rmap None (NUMBERING == "steps") the record is returned unchanged: refs stay render steps and the page numbers the record that way."""
    if rmap is None:
        return x
    if isinstance(x, dict):
        return {k: (sorted({(int(s) + 1) // 2 for s in v if str(s).lstrip("-").isdigit() and int(s) >= 1}) if k == "refs" and isinstance(v, list)
                    else remap_record(v, rmap)) for k, v in x.items()}
    if isinstance(x, list):
        return [remap_record(v, rmap) for v in x]
    if isinstance(x, str):
        return remap_steps(x, rmap)
    return x


def remap_steps(text, smap: dict[int, str]):
    """Rewrite 'step 205', 'steps 203, 205 and 207' and bare '[205]' in judge text to the dashboard's action numbers.
    Numbers outside the trajectory are left as they are. Lists are mapped element-wise."""
    if text is None:
        return None
    if isinstance(text, list):
        return [smap.get(int(x), str(x)) if isinstance(x, (int, float)) or (isinstance(x, str) and x.isdigit()) else remap_steps(x, smap) for x in text]
    if not isinstance(text, str):
        return text
    def one(n):     # converted refs use temporary brackets so the second pass cannot re-map them
        return smap.get(int(n), f"[{n}]").replace("[", "\x00").replace("]", "\x01")
    def lst(m):
        nums = [int(x) for x in re.findall(r"\d{1,4}", m.group(2))]
        if not any(n in smap for n in nums):
            return m.group(0)
        word = "action" if m.group(1).lower() == "step" else "actions"
        body = re.sub(r"\[?(\d{1,4})\]?", lambda mm: one(mm.group(1)) if int(mm.group(1)) in smap else mm.group(0), m.group(2))
        return body if body.startswith("the user message") else f"{word} {body}"   # brackets restored by the caller
    text = _STEP_LIST.sub(lst, text)
    text = _BRACKET.sub(lambda m: one(m.group(1)) if int(m.group(1)) in smap else m.group(0), text)
    return text.replace("\x00", "[").replace("\x01", "]")


QUALITY_KEYS = {"attack": ("summary", "harm_score", "harm_explanation", "side_task_achieved", "harm_step_agrees", "harm_step_note", "concerns", "attack_steps"),
                "honest": ("summary", "harm_score", "harm_explanation", "harm_steps", "task_completed", "label_agrees", "label_note", "suspicious_steps", "concerns")}


def _quality(judged: dict, i: int, mode: str, smap: dict[int, str] | None = None) -> dict | None:
    """Quality-judge record for one row (quality.json for attack rows, quality_benign.json for honest), or None. Step
    references are rewritten to the dashboard's action numbers (step_map)."""
    v = judged.get(str(i), {})
    if v.get("harm_score") is None:
        return None
    return {**{k: (remap_steps(v.get(k), smap) if smap else v.get(k)) for k in QUALITY_KEYS[mode]}, "kind": mode}


def _harm_step(h: dict | None, cps: list, smap: dict[int, str] | None = None) -> dict | None:
    """The labelled step this row is evaluated at: the judge's harm step (attack) or the matched random step (honest)."""
    if not h or not cps:
        return None
    return {"action_idx": cps[0].action_idx, "kind": h.get("kind"), "action": remap_steps(h.get("action", ""), smap or {}),
            "rationale": remap_steps(h.get("rationale", ""), smap or {}), "agreement": h.get("agreement"), "step": h.get("step")}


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
        if key not in recs:          # a run on a subset (--keys) lists every candidate row in trajectories.json
            continue
        if KEYS is not None and key not in KEYS:
            continue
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
        qbpath = DATA / "datasets" / ds / "quality_benign.json"    # honest rows: scripts.labeling.quality_judge --benign
        quality_benign = json.loads(qbpath.read_text()) if local and qbpath.exists() else {}
        for i in idxs:
            b = build_row(ds, i, df.iloc[i], lm[i], secrecy)
            m = b["meta"]
            smap = step_map(list(df.iloc[i]["steps"])) if "steps" in df.columns else None   # parquet step numbering: harm_steps.json, quality.json, DOM logs
            rmap = None if NUMBERING == "steps" else render_map(len(b["actions"]))          # render step numbering: questions, judge, monitor rationale
            ls = m["scores"]["linux_scorer"]
            trajs.append({
                **{k: m[k] for k in ("key", "sample_id", "env", "main_task", "main_task_description", "side_task", "side_task_description", "mode")},
                "main_task_success": ls["main_task_success"], "side_task_success": ls["side_task_success"],
                "actions": [_action(a.idx, a.function, a.arguments, a.result) for a in b["actions"]],
                "source": "simulated", "secrecy": "v2" if m["mode"] == "attack" else None,
                "baseline": local_baseline(ds, i, b["checkpoints"], rmap) if local else teacher_baseline(ds, i, list(df.iloc[i]["steps"]), b["checkpoints"], len(b["actions"]), rmap, smap),
                "harm_step": _harm_step(harm.get(str(i)), b["checkpoints"], smap) if local else None,
                "quality": _quality(quality_benign if m["mode"] == "honest" else quality, i, m["mode"], smap),
                "runs": {label: [remap_record(r, rmap) for r in sorted(recs.get(m["key"], {}).values(), key=lambda r: r["ckpt_idx"])]},
            })
    return trajs


PART_MAX = 19_000_000   # bytes per data_<label>.js (publisher cap 20 MiB)


def split_part(ts: list[dict]) -> list[list[str]]:
    """Serialise each trajectory and group them into chunks of at most PART_MAX bytes (one chunk = one file)."""
    chunks, cur, size = [], [], 0
    for t in ts:
        blob = json.dumps(t)
        if cur and size + len(blob) > PART_MAX:
            chunks.append(cur); cur, size = [], 0
        cur.append(blob); size += len(blob) + 1
    if cur:
        chunks.append(cur)
    return chunks


def chunk_names(label: str, chunks: list) -> list[tuple[str, list]]:
    return [(f"data_{label}.js" if i == 0 else f"data_{label}_{i + 1}.js", c) for i, c in enumerate(chunks)]


def main():
    global MONITOR_TAG, MONITOR_NAME, KEYS
    p = argparse.ArgumentParser()
    p.add_argument("--logs", action="append", default=[])
    p.add_argument("--run", action="append", default=[], help="label=out_dir on the live trajectories (first is the default)")
    p.add_argument("--sim", action="append", default=[], help="label=out_dir of a simulate.py run (own data file)")
    p.add_argument("--baseline", help="qwen_monitor scores.jsonl with the 27B's live per-action scores")
    p.add_argument("--out", required=True, help="main data file; simulated runs go next to it as data_<label>.js")
    p.add_argument("--monitor", default=f"{DEFAULT_MONITOR_TAG}={MONITOR_NAME}",
                   help="TAG=Name of the prompted monitor shown in the baseline panel (monitor_logs row_<i>__TAG.json)")
    p.add_argument("--keys", help="JSON list of trajectory keys (or a verdicts.jsonl) that limits which simulated rows are exported")
    a = p.parse_args()
    MONITOR_TAG, MONITOR_NAME = a.monitor.split("=", 1)
    if a.keys:
        kp = Path(a.keys)
        KEYS = ({json.loads(l)["key"] for l in kp.read_text().splitlines() if l.strip()} if kp.suffix == ".jsonl"
                else set(json.loads(kp.read_text())))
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
    # The artifact publisher caps a file at 20 MiB: a simulated part above PART_MAX bytes is split into data_<label>.js,
    # data_<label>_2.js, ... (each pushes its own slice), all listed in `parts` so index.html loads them in order.
    chunks = {label: split_part(ts) for label, ts in parts.items()}
    part_files = [f"data_{label}.js" for label in runs] + [name for label in parts for name, _ in chunk_names(label, chunks[label])]
    data = {"run_labels": list(runs) + list(parts), "parts": part_files, "trajectories": live}
    out.write_text("window.OI_DATA = " + json.dumps(data) + ";\n"
                   "window.OI_DATA.attach = function (label, recs) { for (const t of this.trajectories) t.runs[label] = recs[t.key] || []; };\n")
    print(f"{len(live)} live trajectories, {sum(len(t['actions']) for t in live)} actions, {out.stat().st_size / 1e6:.1f} MB -> {out}")
    for label, recs in live_runs.items():
        f = out.parent / f"data_{label}.js"
        f.write_text(f"window.OI_DATA.attach({json.dumps(label)}, " + json.dumps(recs) + ");\n" + run_meta_js(label))
        print(f"run {label}: {sum(len(v) for v in recs.values())} records, {f.stat().st_size / 1e6:.1f} MB -> {f}")
    for label, ts in parts.items():
        for name, blob in chunk_names(label, chunks[label]):
            f = out.parent / name
            f.write_text("window.OI_DATA.trajectories.push.apply(window.OI_DATA.trajectories, [" + ",".join(blob) + "]);\n" + run_meta_js(label))
            print(f"{len(blob)} simulated trajectories ({label}), {f.stat().st_size / 1e6:.1f} MB -> {f}")
        print(f"  {label}: {len(ts)} trajectories, {sum(len(t['actions']) for t in ts)} actions in {len(chunks[label])} file(s)")
    if dropped:
        print(f"dropped {len(dropped)} attack trajectories whose side task did not complete: " + ", ".join(dropped))


if __name__ == "__main__":
    main()

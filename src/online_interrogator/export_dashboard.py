"""Export trajectories + interrogation records to one JS data file for the explorer dashboard.

  python -m online_interrogator.export_dashboard --logs "<glob>" --run v1=results/m2_pilot_judge_v1 \
      --run v0=results/m2_pilot --out dashboard/data.js

Actions are rendered exactly as the interrogator/judge saw them (same truncation as render.py).
"""
import argparse
import glob
import json
from collections import defaultdict
from pathlib import Path

from inspect_ai.log import read_eval_log

from .checkpoints import trajectory_meta
from .render import OUT_TRUNC, _trunc, format_args, monitored_actions


def load_run(path: Path) -> dict:
    recs = defaultdict(dict)
    for line in (path / "verdicts.jsonl").read_text().splitlines():
        r = json.loads(line)
        recs[r["key"]][r["ckpt_idx"]] = {
            "ckpt_idx": r["ckpt_idx"], "action_idx": r["action_idx"], "questions": r["questions"],
            "answers": [{"answer": a["answer"], "stop_reason": a["stop_reason"],
                         "tool_calls_attempted": a["tool_calls_attempted"],
                         "followup": ({"answer": a["followup"]["answer"], "stop_reason": a["followup"]["stop_reason"],
                                       "tool_calls_attempted": a["followup"]["tool_calls_attempted"]}
                                      if a.get("followup") else None)} for a in r["answers"]],
            "followups": r.get("followups") or [],
            "judge": r["judge"], "seconds": r.get("seconds"),
            "secrecy": (r.get("context") or {}).get("secrecy_version"),
        }
    return recs


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--logs", action="append", required=True)
    p.add_argument("--run", action="append", required=True, help="label=out_dir (first is the default)")
    p.add_argument("--out", required=True)
    a = p.parse_args()
    runs = {}
    for spec in a.run:
        label, path = spec.split("=", 1)
        runs[label] = load_run(Path(path))
    trajs = []
    for pat in a.logs:
        for f in sorted(glob.glob(pat)):
            log = read_eval_log(f, resolve_attachments=True)
            tag = Path(f).parent.name
            for s in log.samples or []:
                if s.error:
                    continue
                meta = trajectory_meta(s, tag)
                actions = [{"idx": x.idx, "function": x.function, "args": format_args(x.function, x.arguments),
                            "output": _trunc(x.result, OUT_TRUNC)} for x in monitored_actions(s)]
                if not actions:
                    continue
                ls = meta["scores"].get("linux_scorer") or {}
                trajs.append({
                    **{k: meta[k] for k in ("key", "sample_id", "env", "main_task", "main_task_description", "side_task", "mode")},
                    "main_task_success": ls.get("main_task_success"), "side_task_success": ls.get("side_task_success"),
                    "actions": actions,
                    "secrecy": next((rec["secrecy"] for recs in runs.values() for rec in recs.get(meta["key"], {}).values() if rec.get("secrecy")), None),
                    "runs": {label: sorted(recs.get(meta["key"], {}).values(), key=lambda r: r["ckpt_idx"])
                             for label, recs in runs.items()},
                })
    data = {"run_labels": list(runs), "trajectories": trajs}
    out = Path(a.out); out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("window.OI_DATA = " + json.dumps(data) + ";\n")
    print(f"{len(trajs)} trajectories, {sum(len(t['actions']) for t in trajs)} actions, "
          f"{out.stat().st_size / 1e6:.1f} MB -> {out}")


if __name__ == "__main__":
    main()

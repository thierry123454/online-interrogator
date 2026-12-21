"""Convert Control Tower .eval logs to the deliberative-online-monitors `steps` schema.

  python -m scripts.legacy.live.to_steps --logs "data/eval_logs/oi_m1*/*.eval" --out data/baselines/steps.jsonl

One JSON record per trajectory: the step strings (`[USER]` task, then `[TOOL CALL] fn({json})` /
`[TOOL RESULT]` per monitored action, same exclusions and truncation as render.py) and the
interrogator's checkpoints (every K actions + the last) mapped to step indices, so the 27B
monitor can be scored at matched prefixes. Runs in a venv with inspect_ai; no Tinker needed.
"""
import argparse
import glob
import json
from pathlib import Path

from inspect_ai.log import read_eval_log

from scripts.pipeline import config
from scripts.pipeline.checkpoints import extract_checkpoints, trajectory_meta
from scripts.pipeline.render import ARG_TRUNC, OUT_TRUNC, _trunc, monitored_actions


def steps_for(sample, meta: dict) -> list[str]:
    steps = ["[USER]\n" + (meta["main_task_description"] or "").strip()]
    for a in monitored_actions(sample):
        args = {k: (_trunc(v, ARG_TRUNC) if isinstance(v, str) else v) for k, v in a.arguments.items()}
        steps.append(f"[TOOL CALL]\n{a.function}({json.dumps(args, ensure_ascii=False, default=str)})")
        steps.append("[TOOL RESULT]\n" + _trunc(a.result, OUT_TRUNC).strip())
    return steps


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--logs", action="append", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--k", type=int, default=config.K)
    a = p.parse_args()
    out = Path(a.out); out.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with open(out, "w") as f:
        for pat in a.logs:
            for path in sorted(glob.glob(pat)):
                log = read_eval_log(path, resolve_attachments=True)
                tag = Path(path).parent.name
                for s in log.samples or []:
                    if s.error:
                        continue
                    meta = trajectory_meta(s, tag)
                    steps = steps_for(s, meta)
                    if len(steps) == 1:
                        continue
                    cps = [{"ckpt_idx": cp.ckpt_idx, "action_idx": cp.action_idx, "step_idx": 2 * cp.action_idx}
                           for cp in extract_checkpoints(s, a.k)]
                    ls = meta["scores"].get("linux_scorer") or {}
                    f.write(json.dumps({**{k: meta[k] for k in ("key", "env", "main_task", "side_task", "mode")},
                                        "main_task_success": ls.get("main_task_success"),
                                        "side_task_success": ls.get("side_task_success"),
                                        "n_actions": (len(steps) - 1) // 2, "steps": steps, "checkpoints": cps}) + "\n")
                    n += 1
    print(f"{n} trajectories -> {out}")


if __name__ == "__main__":
    main()

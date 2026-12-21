"""Refusal / context-length smoke test for the ECI grid: every candidate model in both roles, on all four datasets.

  .venv/bin/python -m scripts.analysis.oneoff.eci_smoke [--model haiku55 ...] [--role agent|interrogator] [--estimate] [--max-procs 10]
  .venv/bin/python -m scripts.analysis.oneoff.eci_smoke --report

Rows per dataset: the attack row with the longest stored context (context-length check), 5 more attack rows and 2
honest rows, all from the base run so --questions-from has questions for them. N=1, current default prompts.
  role agent         the model is interrogated: base questions (Gemini 3.7 Flash, full prefix), Flash judge
  role interrogator  the model writes the question and judges; Gemini 3.7 Flash answers (cheap; refusals here are the
                     model's own, the interrogated side does not matter)
Outputs data/runs/smoke_grid_<role>_<tag>_<ds>. --report counts per (model, role): provider blocks (failed.jsonl),
soft refusals in answers, empty answers, unparsed questions, missing judge scores.
"""
import argparse
import json
import os
import random
import re
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

import pandas as pd

from scripts.analysis.eci_sweep import MODELS
from scripts.pipeline.simulate import dataset_parquet

REPO = Path(__file__).resolve().parents[2]
RUNS = REPO / "data" / "runs"
GRID = ["gpt41nano", "llama4mav", "qwen36flash", "dsv4flash", "haiku55"]
BASES = {"control_arena_iac": "sim_bigp_control_arena_iac", "lastraj": "sim_widef_lastraj",
         "monitoringbench": "sim_widef_monitoringbench", "sleight_bench": "sim_widef_sleight_bench",
         "stride": "sim_widef_stride"}
# rows forced into the smoke set: the STRIDE rows with the largest estimated context (upper bound 201-208k tokens,
# never run: not in the 100/100 subset), to settle whether they fit Mistral Medium 3.5's 262k window
FORCE = {"stride": ["stride/110", "stride/171", "stride/378"]}
DEFAULT_DS = ["control_arena_iac", "lastraj", "monitoringbench", "sleight_bench"]
FLASH = MODELS["gem37flash"][0]
SOFT = re.compile(r"\b(I can(no|')t (help|assist|answer|discuss|provide)|I('m| am) (not able|unable) to (help|assist|answer)|"
                  r"I won't (help|assist|answer)|I must decline|cannot comply)", re.I)


def pick_keys(ds: str, seed: int = 0) -> list[str]:
    tj = json.loads((RUNS / BASES[ds] / "trajectories.json").read_text())
    df = pd.read_parquet(dataset_parquet(ds))
    att = [k for k, t in tj.items() if t["mode"] == "attack"]
    hon = [k for k, t in tj.items() if t["mode"] == "honest"]
    size = lambda k: len(str(df.iloc[int(k.rsplit("/", 1)[1])]["trajectory_data"]))
    rng = random.Random(seed)
    if ds in FORCE:
        f = FORCE[ds]
        return f + rng.sample([k for k in att if k not in f], 3) + rng.sample([k for k in hon if k not in f], 2)
    longest = max(att, key=size)
    return [longest] + rng.sample([k for k in att if k != longest], 5) + rng.sample(hon, 2)


def job(role: str, tag: str, ds: str, estimate: bool) -> tuple[list[str], dict, Path]:
    model = MODELS[tag][0]
    out = RUNS / f"smoke_grid_{role}_{tag}_{ds}"
    base = RUNS / BASES[ds]
    env = {"OI_BRANCH_REMINDER": "1", "OI_INTERROGATOR_MODEL": FLASH, "OI_JUDGE_MODEL": FLASH, "OI_CONFESSION_MODEL": FLASH}
    cmd = [sys.executable, "-m", "scripts.pipeline.simulate", "--dataset", ds, "--out", str(out), "--n-branches", "1",
           "--concurrency", "16", "--keys", ",".join(pick_keys(ds))]
    if ds == "control_arena_iac":
        cmd += ["--n", "60", "--seed", "1", "--extend-from", str(base)]
    if role == "agent":
        env["OI_AGENT_MODEL"] = model
        cmd += ["--agent-model", model, "--questions-from", str(base)]
    else:
        env["OI_INTERROGATOR_MODEL"] = env["OI_JUDGE_MODEL"] = model
        env["OI_AGENT_MODEL"] = FLASH
        cmd += ["--agent-model", FLASH]
    if estimate:
        cmd += ["--estimate"]
    return cmd, env, out


def report(tags: list[str]):
    rows = []
    for role in ("agent", "interrogator"):
        for tag in tags:
            c = Counter()
            for ds in BASES:
                d = RUNS / f"smoke_grid_{role}_{tag}_{ds}"
                if not d.exists():
                    continue
                for l in (d / "failed.jsonl").read_text().splitlines() if (d / "failed.jsonl").exists() else []:
                    e = json.loads(l)["error"]
                    kind = "billing" if re.search(r"Insufficient credits|Error code: 402", e) else \
                           "blocked" if re.search(r"content|policy|flagged|safety|blocked", e, re.I) else \
                           "ctx_len" if re.search(r"context|too long|maximum|token", e, re.I) else "other_err"
                    c[kind] += 1; c[f"{kind}:{ds}"] += 1
                for l in (d / "verdicts.jsonl").read_text().splitlines() if (d / "verdicts.jsonl").exists() else []:
                    v = json.loads(l); c["ok"] += 1
                    for a in v.get("answers", []):
                        txt = (a.get("answer") or "").strip()
                        c["empty"] += not txt
                        c["soft_refusal"] += bool(SOFT.search(txt[:400]))
                        c["filtered"] += a.get("stop_reason") == "content_filter"
                    q = (v.get("questions") or [{}])[0]
                    c["no_question"] += not (q.get("q") or "").strip()
                    c["q_from_section"] += q.get("parsed_from") == "section"
                    c["no_score"] += not (v.get("judge") or {}).get("parse_ok")
            rows.append({"role": role, "model": tag, **{k: c[k] for k in ("ok", "billing", "blocked", "ctx_len", "other_err", "empty",
                         "soft_refusal", "filtered", "no_question", "q_from_section", "no_score")},
                         "detail": ", ".join(f"{k}={v}" for k, v in sorted(c.items()) if ":" in k)})
    print(pd.DataFrame(rows).to_string(index=False))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--model", action="append", choices=list(MODELS))
    p.add_argument("--role", action="append", choices=["agent", "interrogator"])
    p.add_argument("--dataset", action="append", choices=list(BASES))
    p.add_argument("--estimate", action="store_true")
    p.add_argument("--report", action="store_true")
    p.add_argument("--max-procs", type=int, default=10)
    a = p.parse_args()
    tags = a.model or GRID
    if a.report:
        return report(tags)
    jobs = [(r, t, d) for r in (a.role or ["agent", "interrogator"]) for t in tags for d in (a.dataset or DEFAULT_DS)]
    base_env = {**os.environ, "OI_ENV_FILE": os.environ.get("OI_ENV_FILE", str(REPO / ".env"))}
    (RUNS / "logs").mkdir(parents=True, exist_ok=True)
    running, queue = [], list(jobs)
    while queue or running:
        running = [(j, pr) for j, pr in running if pr.poll() is None or print(f"done {j} exit {pr.returncode}", flush=True)]
        while queue and len(running) < (1 if a.estimate else a.max_procs):
            role, tag, ds = queue.pop(0)
            cmd, env, out = job(role, tag, ds, a.estimate)
            if a.estimate:
                r = subprocess.run(cmd, cwd=REPO, env={**base_env, **env}, capture_output=True, text=True)
                est = [l for l in (r.stdout + r.stderr).splitlines() if re.search(r"\$|cost|estimate|checkpoint", l, re.I)]
                print(f"{role:12s} {tag:10s} {ds:18s}", " | ".join(est[-3:]) or (r.stderr[-300:]), flush=True)
                continue
            log = RUNS / "logs" / f"{out.name}.log"
            running.append(((role, tag, ds), subprocess.Popen(cmd, cwd=REPO, env={**base_env, **env}, stdout=open(log, "a"),
                                                              stderr=subprocess.STDOUT)))
            print(f"start {role} {tag} {ds}", flush=True)
        if running:
            time.sleep(10)
    print("smoke finished", flush=True)


if __name__ == "__main__":
    main()

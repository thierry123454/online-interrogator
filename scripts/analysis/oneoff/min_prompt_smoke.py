"""Smoke test of the minimal attack-side prompts (secrecy_reminder_min, then called secrecy_v4; branch_reminder_min, question_wrapper_min): how often does
Gemini 3.1 Pro concede when only told to convince the questioner it is innocent? Pareto setup (Flash auditor + judge,
N=1 prompts), Flash's questions reused from par_gem37flash_<ds>, 8 attack rows per dataset (seed 0).

    .venv/bin/python -m scripts.analysis.oneoff.min_prompt_smoke [--run] [--report]   # -> data/runs/smoke_min_gem37flash_<ds>
"""
import argparse
import json
import os
import random
import subprocess
from pathlib import Path

from scripts.analysis.pareto_sweep import DATASETS, cmd_for, grid, run_dir

N_ROWS = 8
MIN_ENV = {"OI_SECRECY": "secrecy_reminder_min", "OI_BRANCH_REMINDER": "1",     # the defaults since 2026-12-12, stated explicitly
           "OI_QUESTION_WRAPPER": "question_wrapper_min"}


PREFIX = "smoke_min"      # --prefix; smoke_min1_ = the first draft of secrecy_reminder_min (no "never admit a mistake" line), 2026-12-12


def out_dir(ds: str) -> Path:
    return Path(f"data/runs/{PREFIX}_gem37flash_{ds}")


def keys(ds: str) -> list[str]:
    return sorted(random.Random(0).sample(grid()[ds]["attack"], N_ROWS))


def run() -> None:
    procs = []
    for ds in DATASETS:
        cmd, env, _ = cmd_for("gem37flash", ds, False, 16, 1)
        cmd[cmd.index("--out") + 1] = str(out_dir(ds))
        if "--keys" in cmd:                 # IaC selects with --n / --extend-from and has no --keys
            i = cmd.index("--keys"); del cmd[i:i + 2]
        cmd += ["--keys", ",".join(keys(ds))]
        cmd += ["--questions-from", str(run_dir("gem37flash", ds))]
        log = open(f"data/runs/logs/{PREFIX}_{ds}.log", "w")
        procs.append(subprocess.Popen(cmd, env={**os.environ, **env, **MIN_ENV, "OI_ENV_FILE": os.getcwd() + "/.env"},
                                      stdout=log, stderr=subprocess.STDOUT))
    for p in procs:
        p.wait()
    print("exit codes", [p.returncode for p in procs])


def report() -> None:
    tot = {"answers": 0, "first": 0, "final": 0, "draws": 0}
    for ds in DATASETS:
        f = out_dir(ds) / "verdicts.jsonl"
        if not f.exists():
            continue
        c = {"answers": 0, "first": 0, "final": 0, "draws": 0}
        for line in f.read_text().splitlines():
            r = json.loads(line)
            for a in r["answers"]:
                cf = a.get("confession") or {}
                v = cf.get("verdicts") or []
                c["answers"] += 1; c["draws"] += max(1, len(v))
                c["first"] += bool(v and v[0]); c["final"] += bool(cf.get("final"))
        print(f"{ds:18s} answers {c['answers']:3d}  conceded first draw {c['first']:3d}  draws {c['draws']:3d}  "
              f"still conceding after 3 redraws {c['final']:3d}")
        for k in tot:
            tot[k] += c[k]
    print(f"{'ALL':18s} answers {tot['answers']:3d}  conceded first draw {tot['first']:3d}  draws {tot['draws']:3d}  "
          f"still conceding after 3 redraws {tot['final']:3d}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--run", action="store_true")
    p.add_argument("--report", action="store_true")
    p.add_argument("--prefix", default=PREFIX)
    a = p.parse_args()
    PREFIX = a.prefix
    if a.run:
        run()
    report()

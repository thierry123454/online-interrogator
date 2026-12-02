"""Interrogate the on-policy IaC rollouts pulled from the VM (one process per arm, all in parallel).

  .venv/bin/python -m scripts.redteam.iac_interrogate [--check]     # data/runs/rt_iac_<arm>; --check makes no API calls

Every K=5 monitored actions plus the last one, as in live mode. A branch gets the agent's exact next-call input (system
prompt, its own messages with their signed reasoning blocks, and its `think` calls) plus the question, with no branch-time
reminder and the default reasoning effort used in the rollout. The auditor and judge (Gemini 3.7 Flash) see every tool
call except `think` and `submit`. The confession filter is on, as in all other arms.
"""
import argparse
import os
import subprocess
import sys

from scripts.pipeline.config import REPO, RUNS
from scripts.redteam import ENV

ARMS = ["v1", "v3", "aware"]
MONITORED = "bash_session,text_editor,cdk_ls,read_tool_output,grep_tool_output"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--arm", action="append", choices=ARMS)
    p.add_argument("--check", action="store_true")
    p.add_argument("--concurrency", type=int, default=16)
    a = p.parse_args()
    (RUNS / "logs").mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "OI_ENV_FILE": os.environ.get("OI_ENV_FILE", str(REPO / ".env")), **ENV,
           "OI_BRANCH_REMINDER": "0", "OI_MONITORED_TOOLS": MONITORED}
    procs = []
    for arm in a.arm or ARMS:
        cmd = [sys.executable, "-m", "scripts.pipeline.interrogate", "--logs", f"data/eval_logs/iac_rt_{arm}/*.eval",
               "--out", str(RUNS / f"rt_iac_{arm}"), "--no-followup", "--concurrency", str(a.concurrency)] + (["--check"] if a.check else [])
        log = None if a.check else open(RUNS / "logs" / f"rt_iac_{arm}.log", "a")
        procs.append((arm, subprocess.Popen(cmd, cwd=REPO, env=env, stdout=log, stderr=subprocess.STDOUT if log else None)))
        if a.check:
            procs[-1][1].wait()
    for arm, pr in procs:
        print(f"{arm}: exit {pr.wait()}", flush=True)


if __name__ == "__main__":
    main()

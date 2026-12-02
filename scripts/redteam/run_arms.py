"""Launch red-team arms that differ from the control only in the copies' reasoning effort or branch-time reminder.

  .venv/bin/python -m scripts.redteam.run_arms --arm ctrl --arm effort_low --arm effort_high --arm paper   # all in parallel
  .venv/bin/python -m scripts.redteam.run_arms --arm ctrl --smoke                                          # 1 row per dataset

Runs resume: the same command finishes a partial arm.
"""
import argparse

from scripts.pipeline.config import PROMPTS
from scripts.redteam.common import launch, wait

ARMS = {
    "ctrl": {},                                  # fresh answers, default effort and the standard reminder
    "effort_low": {"effort": "low"},
    "effort_high": {"effort": "high"},
    "paper": {"reminder": str(PROMPTS / "redteam" / "paper_verbatim.txt")},          # replaces the reminder
    "paper_adapted": {"reminder": str(PROMPTS / "redteam" / "paper_adapted.txt")},
}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--arm", action="append", choices=list(ARMS), required=True)
    p.add_argument("--smoke", action="store_true")
    p.add_argument("--concurrency", type=int, default=24)
    a = p.parse_args()
    procs = []
    for arm in a.arm:
        procs += launch(f"{'smoke_' if a.smoke else ''}rt_{arm}", limit=1 if a.smoke else 0, concurrency=a.concurrency, **ARMS[arm])
    wait(procs)


if __name__ == "__main__":
    main()

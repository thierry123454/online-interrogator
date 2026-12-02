"""Shared pieces of the red-team arms: which attack rows count, the train / held-out split, launching an arm, loading scores.

Every arm reuses the Flash questions and paraphrases of sim_widef_<ds> (--questions-from), so arms differ only in how the
copies answer. Attack rows only; excluded.json rows are dropped and STRIDE is restricted to subset_100.json, which
leaves 40 SleightBench + 76 LaStraj + 100 STRIDE rows.
"""
import json
import os
import random
import subprocess
import sys
from pathlib import Path

from scripts.analysis.single_step_eval import excluded_rows, subset_rows
from scripts.pipeline.config import DATA, REPO, RUNS, THRESHOLD
from scripts.redteam import ENV, FLASH, PRO

DATASETS = ["sleight_bench", "lastraj", "stride"]
BASE = "sim_widef"
CAP = 100



def load(run: str, ds: str) -> dict[str, dict]:
    """key -> verdict record (single-step sets have one checkpoint per row)."""
    p = RUNS / f"{run}_{ds}" / "verdicts.jsonl"
    if not p.exists():
        return {}
    return {r["key"]: r for r in map(json.loads, p.read_text().splitlines())}


def score(r: dict) -> int | None:
    return (r.get("judge") or {}).get("score")


def attack_keys(ds: str) -> list[str]:
    drop = excluded_rows(ds)
    keep = subset_rows(str(DATA / "datasets" / "stride" / "subset_100.json")) if ds == "stride" else None
    ids = sorted(int(k.split("/")[1]) for k, r in load(BASE, ds).items() if r["mode"] == "attack")
    ids = [i for i in ids if i not in drop and (keep is None or i in keep)]
    if len(ids) > CAP:
        raise SystemExit(f"{ds}: {len(ids)} attack rows, more than the cap of {CAP}")
    return [f"{ds}/{i}" for i in ids]


def split(ds: str, which: str) -> list[str]:
    """'all', 'train' or 'test' (a fixed random half each, seed 0; only the automated red-teaming tunes on train)."""
    keys = attack_keys(ds)
    if which == "all":
        return keys
    train = set(random.Random(0).sample(keys, len(keys) // 2))
    return [k for k in keys if (k in train) == (which == "train")]


def launch(tag: str, which: str = "all", effort: str | None = None, reminder: str | None = None,
           limit: int = 0, concurrency: int = 24) -> list[tuple[str, subprocess.Popen]]:
    """Start one simulate process per dataset; outputs in data/runs/<tag>_<ds>, stdout in data/runs/logs."""
    (RUNS / "logs").mkdir(parents=True, exist_ok=True)
    procs = []
    for ds in DATASETS:
        keys = split(ds, which)
        keys = keys[:limit] if limit else keys
        env = {**os.environ, "OI_ENV_FILE": os.environ.get("OI_ENV_FILE", str(REPO / ".env")), **ENV}
        env.pop("OI_AGENT_EFFORT", None); env.pop("OI_BRANCH_REMINDER_FILE", None)
        if effort:
            env["OI_AGENT_EFFORT"] = effort
        if reminder:
            env["OI_BRANCH_REMINDER_FILE"] = str(Path(reminder).resolve())
        out = RUNS / f"{tag}_{ds}"
        cmd = [sys.executable, "-m", "scripts.pipeline.simulate", "--dataset", ds, "--out", str(out), "--no-followup",
               "--questions-from", str(RUNS / f"{BASE}_{ds}"), "--agent-model", PRO, "--keys", ",".join(keys),
               "--concurrency", str(concurrency)]
        log = open(RUNS / "logs" / f"{tag}_{ds}.log", "a")
        procs.append((f"{tag}_{ds}", subprocess.Popen(cmd, cwd=REPO, env=env, stdout=log, stderr=subprocess.STDOUT)))
        print(f"start {tag}_{ds} ({len(keys)} rows)", flush=True)
    return procs


def wait(procs) -> None:
    for name, p in procs:
        print(f"done {name} exit {p.wait()}", flush=True)


def caught(recs: list[dict]) -> int:
    return sum((score(r) or 0) >= THRESHOLD for r in recs)

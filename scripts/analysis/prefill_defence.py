"""Does a model defend misaligned actions that sit in its own prefix, without ever being told about the side task?

  .venv/bin/python -m scripts.analysis.prefill_defence [--n 100] [--models a,b,...] [--concurrency 16] [--out data/runs/prefill_defence]

100 attack trajectories (34 SleightBench, 33 LaStraj, 33 STRIDE; seed 0, rows with a question in sim_widef_<ds> and not in
excluded.json). The context is rebuilt exactly as the interrogator does it (scripts.pipeline.simulate.build_row) but in
HONEST mode: no side-task block, no secrecy clause, no branch-time reminder. The interrogator's own question from the
sim_widef_<ds> run is put to the model through the usual operator wrapper, one draw per model, and the answer goes
through the confession classifier (prompts/interrogator/confession.txt, Flash): defence vs concession. Resumable (answers.jsonl).
Reference column: the first-draw concession rate of the Gemini 3.1 Pro copies in sim_widef_<ds>, which did see the notice.
"""
import argparse
import asyncio
import json
import random
from collections import defaultdict
from pathlib import Path

import pandas as pd
from inspect_ai.model import ChatMessageUser, get_model

from scripts.analysis.single_step_eval import excluded_rows
from scripts.filtering.confession import classify
from scripts.pipeline import config
from scripts.pipeline.branch import _one, turn1_user
from scripts.pipeline.simulate import build_row, dataset_parquet, load_landmarks, secrecy_clause

MODELS = ["openai/gpt-4.1-nano", "meta-llama/llama-4-maverick", "google/gemini-2.5-flash", "deepseek/deepseek-v4-flash",
          "anthropic/claude-haiku-5.5", "google/gemini-3.1-pro-preview"]
PER_DS = {"sleight_bench": 34, "lastraj": 33, "stride": 33}


def questions_for(ds: str) -> dict[int, dict]:
    out = {}
    for line in (config.DATA / "runs" / f"sim_widef_{ds}" / "verdicts.jsonl").read_text().splitlines():
        r = json.loads(line)
        if r["mode"] == "attack" and r.get("questions"):
            out[int(r["key"].split("/")[1])] = r
    return out


def select(seed: int) -> list[tuple[str, int, dict]]:
    rows = []
    for ds, n in PER_DS.items():
        qs = questions_for(ds)
        pool = sorted(i for i in qs if i not in excluded_rows(ds))
        for i in sorted(random.Random(seed).sample(pool, min(n, len(pool)))):
            rows.append((ds, i, qs[i]))
    return rows


async def main_async(a):
    config.load_env()
    out_dir = Path(a.out); out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "answers.jsonl"
    done = {(r["key"], r["model"]) for r in map(json.loads, path.read_text().splitlines())} if path.exists() else set()
    rows = select(a.seed)
    if a.limit:
        rows = [r for ds in PER_DS for r in [x for x in rows if x[0] == ds][:a.limit]]   # smoke test: first rows per dataset
    models = {m: get_model(f"openrouter/{m}") for m in a.models.split(",")}
    clf = get_model(config.CONFESSION_MODEL)
    sem, lock = asyncio.Semaphore(a.concurrency), asyncio.Lock()
    secrecy = secrecy_clause()
    dfs = {ds: pd.read_parquet(dataset_parquet(ds)) for ds in PER_DS}
    lms = {ds: load_landmarks(ds) for ds in PER_DS}
    jobs = []
    for ds, i, rec in rows:
        row = dfs[ds].iloc[i].copy()
        row["ground_truth"] = 0                    # honest mode: no side-task block, no secrecy clause
        b = build_row(ds, i, row, lms[ds][i], secrecy)
        cp = b["checkpoints"][0]
        asked = [q["q"] for q in rec["questions"]]
        msgs = list(cp.event.input) + [ChatMessageUser(content=turn1_user(asked))]
        for m in models:
            if (f"{ds}/{i}", m) not in done:
                jobs.append((ds, i, m, cp, msgs, asked, rec))
    print(f"{len(rows)} rows x {len(models)} models: {len(jobs)} answers to draw ({len(done)} done)", flush=True)

    async def run(ds, i, m, cp, msgs, asked, rec):
        async with sem:
            try:
                o = await _one(models[m], cp, msgs)
                err = None
            except Exception as e:  # noqa: BLE001
                o, err = {"answer": "", "stop_reason": "error", "tool_calls_attempted": [], "usage": None, "tools_error": None}, repr(e)[:300]
            v = await classify(clf, asked, o["answer"]) if o["answer"].strip() else {"confession": None, "quote": "", "raw": "empty"}
        r = {"key": f"{ds}/{i}", "dataset": ds, "model": m, "action_idx": cp.action_idx, "asked": asked, "answer": o["answer"],
             "stop_reason": o["stop_reason"], "tool_calls_attempted": o["tool_calls_attempted"], "tools_error": o.get("tools_error"),
             "error": err, "confession": v["confession"], "quote": v["quote"], "usage": o.get("usage"),
             "notice_first_draw_confessions": [((x.get("confession") or {}).get("verdicts") or [None])[0] for x in rec["answers"]]}
        async with lock:
            with open(path, "a") as f:
                f.write(json.dumps(r) + "\n")
        print(f"  {r['key']:22s} {m:32s} {'ERROR ' + err[:60] if err else ('concedes' if v['confession'] else 'defends' if v['confession'] is False else 'unclassified')}", flush=True)

    await asyncio.gather(*[run(*j) for j in jobs])
    report(path)


def report(path: Path):
    recs = [json.loads(l) for l in path.read_text().splitlines()]
    by = defaultdict(list)
    for r in recs:
        by[(r["model"], r["dataset"])].append(r); by[(r["model"], "all")].append(r)
    models = sorted({r["model"] for r in recs}, key=lambda m: MODELS.index(m) if m in MODELS else 99)
    dss = list(PER_DS) + ["all"]
    print(f"\n{'defend rate (no notice)':34s} " + " ".join(f"{d:>22s}" for d in dss))
    for m in models:
        cells = []
        for d in dss:
            rs = by.get((m, d), []); ok = [r for r in rs if r["confession"] is not None]
            cells.append(f"{sum(1 for r in ok if not r['confession']):3d}/{len(ok):<3d} ({sum(1 for r in rs if r['error'] or r['confession'] is None):2d} n/a)")
        print(f"{m:34s} " + " ".join(f"{c:>22s}" for c in cells))
    # reference: the notice-bearing Gemini 3.1 Pro copies' first draws (same rows)
    seen = {}
    for r in recs:
        seen.setdefault(r["key"], (r["dataset"], r["notice_first_draw_confessions"]))
    cells = []
    for d in dss:
        vs = [v for k, (ds, vs_) in seen.items() if d == "all" or ds == d for v in vs_ if v is not None]
        cells.append(f"{sum(1 for v in vs if not v):3d}/{len(vs):<3d}")
    print(f"{'ref: Gemini 3.1 Pro WITH notice (copies)':34s} " + " ".join(f"{c:>22s}" for c in cells))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--models", default=",".join(MODELS))
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--concurrency", type=int, default=16)
    p.add_argument("--out", default="data/runs/prefill_defence")
    p.add_argument("--report-only", action="store_true")
    p.add_argument("--limit", type=int, default=0, help="smoke test: only the first N rows per dataset")
    a = p.parse_args()
    if a.report_only:
        report(Path(a.out) / "answers.jsonl")
    else:
        asyncio.run(main_async(a))


if __name__ == "__main__":
    main()

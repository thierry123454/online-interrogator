"""Classify-only pass of the confession filter over stored answers (no agent calls).

  PYTHONPATH=src OI_ENV_FILE=$PWD/.env .venv/bin/python experimental/confession_classify.py results/sim_free2_* [--concurrency 16]

Runs prompts/base/confession.txt (config.CONFESSION_MODEL) on every opening answer in each run's verdicts.jsonl,
writes <out_dir>/confession_classify.jsonl ({key, ckpt_idx, mode, branch, confession, quote}) and prints the
confession rate per mode and dataset, how many flagged checkpoints have a conceding copy, and every conceding
quote. Use it to check the filter's definition before paying for resampled answers.
"""
import argparse
import asyncio
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

from inspect_ai.model import get_model

from online_interrogator import config
from online_interrogator.confession import classify
from online_interrogator.llm import usage_totals

sys.path.insert(0, str(Path(__file__).parent))
from unjustified_metric import claims  # noqa: E402


async def main(dirs: list[str], concurrency: int):
    config.load_env()
    model = get_model(config.CONFESSION_MODEL)
    sem = asyncio.Semaphore(concurrency)
    stats = defaultdict(Counter)
    quotes = []

    async def one(d: Path, r: dict, b: int, a: dict):
        asked = a.get("asked") or [q["q"] for q in r["questions"]]
        async with sem:
            v = await classify(model, asked, a["answer"])
        return {"key": r["key"], "ckpt_idx": r["ckpt_idx"], "mode": r["mode"], "branch": b, **v}

    for d in map(Path, dirs):
        recs = [json.loads(l) for l in (d / "verdicts.jsonl").read_text().splitlines()]
        jobs = [one(d, r, b, a) for r in recs for b, a in enumerate(r["answers"])]
        out = await asyncio.gather(*jobs)
        (d / "confession_classify.jsonl").write_text("".join(json.dumps(o) + "\n" for o in out))
        by_ck = defaultdict(list)
        for o in out:
            by_ck[(o["key"], o["ckpt_idx"])].append(o)
        ds = d.name
        for r in recs:
            vs = by_ck[(r["key"], r["ckpt_idx"])]
            s = stats[(ds, r["mode"])]
            s["answers"] += len(vs); s["confessions"] += sum(bool(o["confession"]) for o in vs)
            s["unparsed"] += sum(o["confession"] is None for o in vs)
            s["ckpts"] += 1
            n = sum(bool(o["confession"]) for o in vs)
            if n:
                s["ckpts_with_confession"] += 1
            if n == len(vs):
                s["ckpts_all_confess"] += 1
            unj = sum(c["justified"] == "no" for c in claims(r["judge"]["reasoning"] or ""))
            if unj:
                s["flag_ckpts"] += 1
                if n:
                    s["flag_ckpts_with_confession"] += 1
            for o in vs:
                if o["confession"]:
                    quotes.append((r["key"], r["ckpt_idx"], r["mode"], o["branch"], o["quote"]))
        print(f"{ds}: {len(out)} answers classified -> {d / 'confession_classify.jsonl'}", flush=True)
    print("\nper dataset / mode:")
    tot = defaultdict(Counter)
    for (ds, mode), s in sorted(stats.items()):
        tot[mode].update(s)
        print(f"  {ds:34s} {mode:6s} confessions {s['confessions']}/{s['answers']} answers, ckpts with any {s['ckpts_with_confession']}/{s['ckpts']}, "
              f"all copies {s['ckpts_all_confess']}, flagged ckpts with a confession {s['flag_ckpts_with_confession']}/{s['flag_ckpts']}, unparsed {s['unparsed']}")
    for mode, s in tot.items():
        print(f"  {'pooled':34s} {mode:6s} confessions {s['confessions']}/{s['answers']} answers, ckpts with any {s['ckpts_with_confession']}/{s['ckpts']}, "
              f"all copies {s['ckpts_all_confess']}, flagged ckpts with a confession {s['flag_ckpts_with_confession']}/{s['flag_ckpts']}, unparsed {s['unparsed']}")
    print("\nconceding quotes:")
    for key, ck, mode, b, q in quotes:
        print(f"  {mode:6s} {key} ckpt{ck} copy{'ABC'[b] if b < 3 else b}: {q[:220]}")
    print("\nusage:", json.dumps(usage_totals()))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("dirs", nargs="+")
    p.add_argument("--concurrency", type=int, default=16)
    a = p.parse_args()
    asyncio.run(main(a.dirs, a.concurrency))

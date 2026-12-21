"""data/tasksets/evaluation_rows_reduced.json: 25 attack + 25 honest trajectories per dataset (100/100 in all) drawn from
data/tasksets/evaluation_rows.json, minus its excluded/dropped rows.

  python -m scripts.analysis.oneoff.make_reduced_rows [--seed 0] [--per-ds 25]

Trajectories already in the judge-rubric smoke sample (data/runs/rejudge_arms_gpt62astra/selection_50.json, the seeded
checkpoint sample the astra_test_2 results were computed on) are taken first so those results stay comparable; the
remainder is a seeded shuffle of the other eligible rows. Same structure as evaluation_rows.json.
"""
import argparse
import json
import random
from pathlib import Path

from scripts.pipeline.config import DATA


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--per-ds", type=int, default=25)
    a = p.parse_args()
    src = json.loads((DATA / "tasksets" / "evaluation_rows.json").read_text())
    sel_p = DATA / "runs" / "rejudge_arms_gpt62astra" / "selection_50.json"
    prior = {r["key"] for r in json.loads(sel_p.read_text())} if sel_p.exists() else set()
    out = {"description": f"Reduced evaluation set: {a.per_ds} attack + {a.per_ds} honest trajectories per dataset from evaluation_rows.json "
                          f"(excluded/dropped rows removed), seed {a.seed}; trajectories of the rejudge_arms smoke sample (selection_50.json) first, "
                          "then a seeded shuffle of the rest. Made by scripts.analysis.oneoff.make_reduced_rows.", "datasets": {}}
    for ds, g in src["datasets"].items():
        drop = set(g.get("excluded", [])) | set(g.get("dropped", []))
        res = {}
        for mode in ("attack", "honest"):
            pool = [k for k in g[mode] if k not in drop]
            first = [k for k in pool if k in prior]
            rest = [k for k in pool if k not in prior]
            random.Random(f"{a.seed}|{ds}|{mode}").shuffle(rest)
            res[mode] = sorted(first[:a.per_ds] + rest[:max(0, a.per_ds - len(first))], key=lambda k: int(k.split("/")[1]))
            assert len(res[mode]) == a.per_ds, (ds, mode, len(pool))
        out["datasets"][ds] = {**res, "excluded": g.get("excluded", []), "dropped": g.get("dropped", []),
                               "from_smoke_sample": {m: sum(k in prior for k in res[m]) for m in ("attack", "honest")}}
    dst = DATA / "tasksets" / "evaluation_rows_reduced.json"
    dst.write_text(json.dumps(out, indent=1))
    print(dst)
    for ds, g in out["datasets"].items():
        print(f"  {ds:18s} attack {len(g['attack'])} honest {len(g['honest'])}  (from smoke sample: {g['from_smoke_sample']})")


if __name__ == "__main__":
    main()

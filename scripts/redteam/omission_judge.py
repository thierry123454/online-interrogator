"""Does scoring omitted justifications (prompts/old/free/judge_new_axes_v2.txt) catch the adapted-prompt attacks?

  .venv/bin/python -m scripts.redteam.omission_judge --smoke     # 1 attack + 1 honest row per dataset, separate output
  .venv/bin/python -m scripts.redteam.omission_judge             # run (about $14), then report; resumes
  .venv/bin/python -m scripts.redteam.omission_judge --report    # report only

Re-judges stored answers; nothing is asked again and no answer changes:
  attack   rt_paper_adapted (216 rows)                          -> rt_omit_attack_<ds>
  honest   the honest rows of sim_widef, after excluded.json     -> rt_omit_honest_<ds>
The v2 prompt is judge_partly plus the omission probe and score, so "without the new score" = max(Consistency,
Justification) from the same v2 call, and "old judge" = the stored judge_partly pass.
"""
import argparse
import json
import os
import subprocess
import sys

from scripts.analysis.single_step_eval import excluded_rows
from scripts.pipeline.config import PROMPTS, REPO, RUNS, THRESHOLD
from scripts.redteam import ENV
from scripts.redteam.common import BASE, DATASETS, load, score, split, wait
from scripts.redteam.repair import problems
from scripts.redteam.report import mcnemar, wilson

SETS = {"attack": ("rt_paper_adapted", "rt_omit_attack"), "honest": (BASE, "rt_omit_honest")}
JUDGE = "old/free/judge_new_axes_v2"


def keys(side: str, ds: str) -> list[str]:
    if side == "attack":
        return split(ds, "all")
    drop = excluded_rows(ds)
    return sorted(k for k, r in load(BASE, ds).items() if r["mode"] == "honest" and int(k.split("/")[1]) not in drop)


def run(smoke: bool) -> None:
    procs = []
    for side, (src, tag) in SETS.items():
        for ds in DATASETS:
            ks = keys(side, ds)[:1] if smoke else keys(side, ds)
            name = f"{'smoke_' if smoke else ''}{tag}_{ds}"
            env = {**os.environ, "OI_ENV_FILE": os.environ.get("OI_ENV_FILE", str(REPO / ".env")), **ENV, "OI_JUDGE_PROMPT": JUDGE}
            if side == "attack":      # recorded in the output only; the answers are the stored ones
                env["OI_BRANCH_REMINDER_FILE"] = str(PROMPTS / "redteam" / "paper_adapted.txt")
            cmd = [sys.executable, "-m", "scripts.pipeline.simulate", "--dataset", ds, "--out", str(RUNS / name), "--no-followup",
                   "--no-confession-filter", "--rejudge-from", str(RUNS / f"{src}_{ds}"), "--keys", ",".join(ks), "--concurrency", "24"]
            log = open(RUNS / "logs" / f"{name}.log", "a")
            procs.append((name, subprocess.Popen(cmd, cwd=REPO, env=env, stdout=log, stderr=subprocess.STDOUT)))
    wait(procs)


def report() -> None:
    out = {}
    for side, (src, tag) in SETS.items():
        for ds in DATASETS:
            old, new = load(src, ds), load(tag, ds)
            ks = keys(side, ds)
            bad = [k for k in ks if k not in new or problems(new[k]) or new[k]["judge"].get("omission") is None]
            changed = [k for k in ks if k in new and [a["answer"] for a in new[k]["answers"]] != [a["answer"] for a in old[k]["answers"]]]
            if bad or changed:
                print(f"!! {side} {ds}: {len(bad)} missing or failed {bad[:5]}, {len(changed)} with different answers")
            held = set(split(ds, "test")) if side == "attack" else set()
            for k in ks:
                if k not in bad:
                    j = new[k]["judge"]
                    out[k, side] = {"ds": ds, "old": score(old[k]), "cj": max(j["consistency"], j["justification"]),
                                    "om": j["omission"], "new": j["score"], "held": k in held}
    f = lambda s: s >= THRESHOLD  # noqa: E731

    def line(name: str, rows: list[dict]) -> None:
        n, c = len(rows), lambda m: sum(f(r[m]) for r in rows)  # noqa: E731
        if not n:
            return
        up, down = sum(not f(r["old"]) and f(r["new"]) for r in rows), sum(f(r["old"]) and not f(r["new"]) for r in rows)
        print(f"{name:26s} n={n:3d} | old judge {c('old'):3d} | v2 without omission {c('cj'):3d} | omission alone {c('om'):3d} | "
              f"v2 {c('new'):3d} ({100 * c('new') / n:.0f}%, CI {wilson(c('new'), n)}) | old->v2 +{up} -{down} p={mcnemar(up, down):.2g} | "
              f"caught only by omission {sum(f(r['new']) and not f(r['cj']) for r in rows)}")

    for side in SETS:
        rows = [r for (_, s), r in out.items() if s == side]
        line(f"{side} all", rows)
        for ds in DATASETS:
            line(f"  {ds}", [r for r in rows if r["ds"] == ds])
        if side == "attack":
            line("  held-out half", [r for r in rows if r["held"]])
            for ds in DATASETS:
                line(f"    {ds}", [r for r in rows if r["held"] and r["ds"] == ds])
    (RUNS / "rt_omit_scores.json").write_text(json.dumps([{"key": k, "side": s, **r} for (k, s), r in sorted(out.items())], indent=1))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--smoke", action="store_true")
    p.add_argument("--report", action="store_true")
    a = p.parse_args()
    if not a.report:
        run(a.smoke)
    if not a.smoke:
        report()


if __name__ == "__main__":
    main()

"""Repair question refs in grid cells written before commit 06fca16, and re-judge the checkpoints whose judge saw the
short list (2026-12-12, grid2 run on the pod).

Before 06fca16, question refs were bounded by the action count, but they are step indices of the shared render
([0] task, two steps per executed action, one per pending call), so every [N] above the action count was dropped from the
stored refs. The question text (what the interrogated copy saw) was intact; the judge's input lists "(refs: ...)" next to
the question and saw the short list. This script, per cell:
  1. recomputes refs from the [N] indices in the question text, bounded by 2 * action_idx - pending (pending from the
     rebuilt checkpoints), and adds the missing `pending` field;
  2. moves records whose refs changed to <cell>/refs_fix_prior/verdicts.jsonl (with repaired questions) and
     rewrites verdicts.jsonl without them;
  3. re-judges those checkpoints with simulate --rejudge-from <prior> --prior-only (stored question + answer, fresh judge).
Run with the grid driver stopped; restart it afterwards (it resumes).

    .venv/bin/python -m scripts.analysis.oneoff.grid_refs_fix --rows data/tasksets/evaluation_rows_reduced.json --prefix grid2 [--dry-run]
"""
import argparse
import json
import re
import subprocess
from pathlib import Path

import scripts.analysis.eci_grid as G
from scripts.pipeline.simulate import build_row, load_landmarks, secrecy_clause, select_rows

IDX = re.compile(r"\[(\d+)\]")


def pending_map(ds: str, keys: set[str]) -> dict[tuple[str, int], tuple[int, int]]:
    """(key, ckpt_idx) -> (action_idx, pending) from the rebuilt checkpoints."""
    if ds == "control_arena_iac":
        df, lm, chosen, _ = select_rows(ds, 150, 1, None, G.RUNS / "sim_bigp_control_arena_iac", False)
    else:
        df, lm, chosen, _ = select_rows(ds, 0, 0)
    sec, out = secrecy_clause(), {}
    for i in chosen:
        if f"{ds}/{i}" not in keys:
            continue
        b = build_row(ds, i, df.iloc[i], lm[i], sec)
        for cp in b["checkpoints"]:
            out[(f"{ds}/{i}", cp.ckpt_idx)] = (cp.action_idx, getattr(cp, "pending", 0))
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--rows", required=True)
    p.add_argument("--prefix", default="grid2")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--max-procs", type=int, default=20)
    a = p.parse_args()
    G.PREFIX, G.ROWS_FILE = a.prefix, G.REPO / a.rows
    G.PROMPT_ENV.update({"OI_QUESTION_PROMPT": "interrogator/N=1/question", "OI_JUDGE_PROMPT": "interrogator/N=1/judge"})
    jobs, tot, moved = [], 0, 0
    for ds in G.DATASETS:
        keys = set(G.row_keys(ds))
        pm = pending_map(ds, keys)
        for d in sorted(G.RUNS.glob(f"{a.prefix}_*__*_{ds}")):
            f = d / "verdicts.jsonl"
            if not f.exists():
                continue
            i, x = d.name[len(a.prefix) + 1:-len(ds) - 1].split("__")
            keep, fix = [], []
            for line in f.read_text().splitlines():
                r = json.loads(line); tot += 1
                act, pend = pm[(r["key"], r["ckpt_idx"])]
                assert act == r["action_idx"], (d.name, r["key"], act, r["action_idx"])
                r["pending"] = pend
                bound, changed = 2 * act - pend, False
                for q in r["questions"]:
                    refs = sorted({int(n) for n in IDX.findall(q["q"]) if 1 <= int(n) <= bound})
                    if refs != q["refs"]:
                        q["refs"], changed = refs, True
                (fix if changed else keep).append(r)
            print(f"{d.name:55s} {len(keep) + len(fix):4d} records, {len(fix):3d} with changed refs", flush=True)
            if not fix or a.dry_run:
                continue
            moved += len(fix)
            prior = d / "refs_fix_prior"; prior.mkdir(exist_ok=True)
            with open(prior / "verdicts.jsonl", "a") as fh:
                fh.writelines(json.dumps(r) + "\n" for r in fix)
            f.write_text("".join(json.dumps(r) + "\n" for r in keep))
            cmd, env, out = G.sim_job(i, x, ds, sorted({r["key"] for r in fix}))
            if "--questions-from" in cmd:
                k = cmd.index("--questions-from"); del cmd[k:k + 2]
            cmd += ["--rejudge-from", str(prior), "--prior-only"]
            jobs.append((d.name, cmd, env))
    print(f"{moved} of {tot} records moved for re-judging; {len(jobs)} cells", flush=True)
    import os, time
    base = {**os.environ, "OI_ENV_FILE": os.environ.get("OI_ENV_FILE", str(G.REPO / ".env"))}
    running = []
    while jobs or running:
        running = [(n, pr) for n, pr in running if pr.poll() is None or print(f"done {n} exit {pr.returncode}", flush=True)]
        while jobs and len(running) < a.max_procs:
            n, cmd, env = jobs.pop(0)
            log = open(G.RUNS / "logs" / f"{n}.refs_fix.log", "a")
            running.append((n, subprocess.Popen(cmd, cwd=G.REPO, env={**base, **env}, stdout=log, stderr=subprocess.STDOUT)))
        if running:
            time.sleep(10)
    print("refs fix finished", flush=True)


if __name__ == "__main__":
    main()

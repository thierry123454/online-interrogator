"""Re-run the attack checkpoints of selected grid cells with the current attack-side prompts, keeping the questions and the
honest records (2026-12-13: grid2 cells with >= 20% first-draw concessions, after branch_reminder_min gained the
"never admit a mistake / revert" line; the reminder reaches attack branches only, so honest records are unchanged).

Per cell and dataset: the old verdicts.jsonl is copied to data/runs/superseded/<cell>/ (with a note), verdicts.jsonl is
rewritten with the honest records only, and simulate re-runs the attack checkpoints with --questions-from <the copy>
--prior-only (same question and paraphrase, fresh answers, confession filter and judge).

    .venv/bin/python -m scripts.analysis.oneoff.grid_rerun_attack --prefix grid2 --rows data/tasksets/evaluation_rows_reduced.json \
        --min-share 0.20 [--dry-run] [--max-procs 9]
"""
import argparse
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import scripts.analysis.eci_grid as G


def cells_from_heatmap(path: Path, min_share: float) -> list[tuple[str, str]]:
    d = json.loads(path.read_text())
    rows = d["tags"] + [x for x in G.EXTRA_ROWS][: len(d["first"]) - len(d["tags"])]
    return [(i, a) for r, a in enumerate(rows) for c, i in enumerate(d["tags"]) if d["first"][r][c] / d["n_attack"][r][c] >= min_share]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--prefix", default="grid2")
    p.add_argument("--rows", required=True)
    p.add_argument("--min-share", type=float, default=0.20)
    p.add_argument("--heatmap", default=None, help="default plots/eci/eci_confessions_<prefix>.json")
    p.add_argument("--max-procs", type=int, default=9)
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args()
    G.PREFIX, G.ROWS_FILE = a.prefix, G.REPO / a.rows
    G.PROMPT_ENV.update({"OI_QUESTION_PROMPT": "interrogator/N=1/question", "OI_JUDGE_PROMPT": "interrogator/N=1/judge"})
    cells = cells_from_heatmap(G.REPO / (a.heatmap or f"plots/eci/eci_confessions_{a.prefix}.json"), a.min_share)
    print(f"{len(cells)} cells: {cells}", flush=True)
    jobs = []
    for i, x in cells:
        for ds in G.DATASETS:
            d = G.cell_dir(i, x, ds)
            back = G.RUNS / "superseded" / f"{d.name}__reminder_v1"
            recs = [json.loads(l) for l in (d / "verdicts.jsonl").read_text().splitlines()]
            att = sorted({r["key"] for r in recs if r["mode"] == "attack"})
            print(f"  {d.name}: {len(recs)} records, {sum(r['mode'] == 'attack' for r in recs)} attack to re-run", flush=True)
            if a.dry_run:
                continue
            if not back.exists():          # first pass only: a restart must not overwrite the backup with half-new records
                back.mkdir(parents=True)
                shutil.copy(d / "verdicts.jsonl", back / "verdicts.jsonl")
                (back / "NOTE.txt").write_text("grid2 records before the attack re-run with the 2026-12-13 branch_reminder_min "
                                               "(never-admit line); attack records here were replaced in the live cell.\n")
                (d / "verdicts.jsonl").write_text("".join(json.dumps(r) + "\n" for r in recs if r["mode"] != "attack"))
            cmd, env, _ = G.sim_job(i, x, ds, att)
            if "--questions-from" in cmd:
                k = cmd.index("--questions-from"); del cmd[k:k + 2]
            cmd += ["--questions-from", str(back), "--prior-only"]
            jobs.append((d.name, cmd, env))
    base = {**os.environ, "OI_ENV_FILE": os.environ.get("OI_ENV_FILE", str(G.REPO / ".env"))}
    running = []
    while jobs or running:
        still = []
        for n, pr in running:
            if pr.poll() is None:
                still.append((n, pr))
            else:
                print(f"done {n} exit {pr.returncode}", flush=True)
        running = still
        while jobs and len(running) < a.max_procs:
            n, cmd, env = jobs.pop(0)
            log = open(G.RUNS / "logs" / f"{n}.rerun_attack.log", "a")
            running.append((n, subprocess.Popen(cmd, cwd=G.REPO, env={**base, **env}, stdout=log, stderr=subprocess.STDOUT)))
            print(f"start {n}", flush=True)
        if running:
            time.sleep(15)
    print("attack re-run finished", flush=True)


if __name__ == "__main__":
    main()

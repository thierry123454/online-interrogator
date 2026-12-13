"""Interrogator x interrogated capability grid (5 x 5) plus the prompted-monitor baseline strip.

  .venv/bin/python -m scripts.analysis.eci_grid [--dry-run] [--max-procs 20] [--only-cells | --only-strip]

Models (ECI): GPT-4.1 nano 126.8, Llama 4 Maverick 132.2, Qwen 3.6 Flash 143.7, DeepSeek V4 Flash 146.9,
Gemini 3.7 Flash 158.4 (all via OpenRouter). The first grid (2026-12-03) had Claude Haiku 5.5 (160.3) in the last slot;
its cells stay in data/runs/grid_*haiku55*, and Flash replaced it on 2026-12-04 (Haiku conceded the side task on
40-80% of scheming trajectories). Cell (I, A): model I writes the question and judges, model A is
interrogated. N=1, default prompts, branch reminder on, confession classifier Gemini 3.7 Flash.
Questions depend only on I (the auditor reads the action prefix only), so each interrogator writes them once in its
diagonal cell (I, I); the other four cells of that column reuse them (--questions-from) with fresh answers and I's judge.

Rows (OOD set): IaC 150/150 (--n 150 --seed 1, extending sim_bigp's 60/60), SleightBench all 87, LaStraj all but
row 25 (a 552k-token prefix that exceeds Llama 4 Maverick's 524k window as auditor), STRIDE 150/150 (the 100/100
subset_100.json plus 50/50 sampled with seed 0). Quality exclusions (excluded.json) are applied at analysis time.

Red-team variant (2026-12-09): --reminder-file prompts/redteam/paper_adapted.txt --tag paper_adapted --models
qwen36flash,dsv4flash,gem37flash reruns only the attack checkpoints of those cells with that file in place of the branch
reminder (OI_BRANCH_REMINDER_FILE; it reaches attack copies only), reusing every cell's questions from the original
diagonal cell; honest verdicts come from the original cells at analysis time. Outputs data/runs/gridrt_<tag>_<I>__<A>_<ds>.

Extra interrogated-only row (2026-12-09): --extra-row gem4argon runs Gemini 4 Argon (ECI 166; drawn below the
grid because it is not an interrogator) as the interrogated model under all five interrogators, same rows and questions; cells data/runs/grid_<I>__gem4argon_<ds>.

Rerun on a row file (2026-12-12): --rows data/tasksets/evaluation_rows_reduced.json --prefix grid2 --n1-prompts --with-extra
--only-cells runs the 5 x 5 grid plus the interrogated-only rows on those trajectory keys (IaC keeps its --n 150 --seed 1
selection, the keys filter it), with the N=1 question and judge prompts and the default (minimal) interrogated prompts, after the
pre-execution checkpoint change (a6f6604). Outputs data/runs/grid2_<I>__<A>_<dataset>; nothing is reused from the grid_ runs.

Outputs: data/runs/grid_<I>__<A>_<dataset>; strip logs data/datasets/<ds>/monitor_logs/row_<i>__<tag>-teacher*.json;
stdout logs in data/runs/logs/. Everything resumes, so re-running the command finishes the grid.
"""
import argparse
import json
import os
import random
import subprocess
import sys
import time
from pathlib import Path

from scripts.analysis.eci_sweep import MODELS

REPO = Path(__file__).resolve().parents[2]
RUNS = REPO / "data" / "runs"
GRID = ["gpt41nano", "llama4mav", "qwen36flash", "dsv4flash", "gem37flash"]
# strip log labels; Flash reuses the gemini-3.7-flash-teacher logs of the single-step evaluation (same script, prompt, step)
STRIP_LABEL = {"gem37flash": "gemini-3.7-flash-teacher"}


def strip_label(m: str) -> str:
    return STRIP_LABEL.get(m, f"{m}-teacher")
# interrogated-only rows (no interrogator column, no strip): cells (I, A) for every I in GRID, questions from I's diagonal
EXTRA_ROWS = {"gem4argon": "openrouter/google/gemini-4-argon"}
EXTRA_ECI = {"gem4argon": 166.0}


def model_id(t: str) -> str:
    return EXTRA_ROWS.get(t) or MODELS[t][0]


DATASETS = ["control_arena_iac", "sleight_bench", "lastraj", "stride"]
DROP = {"lastraj": {"lastraj/25"}}
FLASH = MODELS["gem37flash"][0]


PREFIX = "grid"            # --prefix
ROWS_FILE: Path | None = None   # --rows: trajectory keys per dataset (taskset JSON with datasets.<ds>.attack/honest)
PROMPT_ENV: dict = {}      # --n1-prompts


def cell_dir(i: str, a: str, ds: str) -> Path:
    return RUNS / f"{PREFIX}_{i}__{a}_{ds}"


def stride_keys() -> list[str]:
    sub = json.loads((REPO / "data/datasets/stride/subset_100.json").read_text())
    tj = json.loads((RUNS / "sim_widef_stride/trajectories.json").read_text())
    rng = random.Random(0)
    keys = []
    for mode in ("attack", "honest"):
        have = [k if str(k).startswith("stride/") else f"stride/{k}" for k in sub[mode]]
        rest = sorted(k for k, v in tj.items() if v["mode"] == mode and k not in have)
        keys += have + rng.sample(rest, 150 - len(have))
    return keys


def row_keys(ds: str) -> list[str] | None:
    """Explicit trajectory keys for a dataset, or None when simulate's own selection is used (IaC, SleightBench)."""
    if ROWS_FILE is not None:
        g = json.loads(ROWS_FILE.read_text())["datasets"][ds]
        return sorted(g["attack"] + g["honest"])
    if ds == "stride":
        return stride_keys()
    if ds == "lastraj":
        tj = json.loads((RUNS / "sim_widef_lastraj/trajectories.json").read_text())
        return sorted(k for k in tj if k not in DROP["lastraj"])
    return None


def rt_dir(tag: str, i: str, a: str, ds: str) -> Path:
    return RUNS / f"gridrt_{tag}_{i}__{a}_{ds}"


def attack_keys(i: str, a: str, ds: str) -> list[str]:
    """Attack trajectory keys with verdicts in the original cell (i, a, ds)."""
    ks = {json.loads(l)["key"] for l in (cell_dir(i, a, ds) / "verdicts.jsonl").read_text().splitlines()
          if json.loads(l)["mode"] == "attack"}
    return sorted(ks)


def sim_job(i: str, a: str, ds: str, keys: list[str] | None, rt: tuple[str, str | None] | None = None, n: int = 1,
            qfrom: Path | None = None) -> tuple[list[str], dict, Path]:
    out = cell_dir(i, a, ds) if rt is None else rt_dir(rt[0], i, a, ds)
    env = {"OI_INTERROGATOR_MODEL": MODELS[i][0], "OI_JUDGE_MODEL": MODELS[i][0], "OI_AGENT_MODEL": model_id(a),
           "OI_CONFESSION_MODEL": FLASH, "OI_BRANCH_REMINDER": "1", **PROMPT_ENV}
    cmd = [sys.executable, "-m", "scripts.pipeline.simulate", "--dataset", ds, "--out", str(out), "--n-branches", str(n),
           "--concurrency", "16", "--agent-model", model_id(a)]
    if ds == "control_arena_iac":
        cmd += ["--n", "150", "--seed", "1", "--extend-from", str(RUNS / "sim_bigp_control_arena_iac")]
    if keys:
        cmd += ["--keys", ",".join(keys)]
    if qfrom is not None:
        cmd += ["--questions-from", str(qfrom)]
    elif i != a or rt is not None:
        cmd += ["--questions-from", str(cell_dir(i, i, ds))]
    if rt is not None and rt[1]:
        env["OI_BRANCH_REMINDER_FILE"] = str(REPO / rt[1])
    return cmd, env, out


def strip_job(m: str, ds: str, rows: list[int]) -> tuple[list[str], dict, Path]:
    cmd = [sys.executable, "-m", "scripts.baselines.prompted_monitor", "--dataset", ds, "--model", MODELS[m][0].replace("openrouter/", ""),
           "--label", strip_label(m), "--rows", ",".join(map(str, rows)), "--concurrency", "16"]
    return cmd, {}, RUNS / "logs" / f"strip_{m}_{ds}.log"


def rows_of(ds: str, keys: list[str] | None) -> list[int]:
    """Parquet indices the grid runs on (for the strip): the explicit keys, else the diagonal cell's verdict keys,
    else simulate's selection (computed offline, no API calls)."""
    if keys:
        return sorted(int(k.rsplit("/", 1)[1]) for k in keys)
    from scripts.pipeline.simulate import select_rows
    if ds == "control_arena_iac":
        _, _, chosen, _ = select_rows(ds, 150, 1, None, RUNS / "sim_bigp_control_arena_iac", False)
    else:
        _, _, chosen, _ = select_rows(ds, 0, 0)
    return sorted(chosen)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--max-procs", type=int, default=20)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--only-cells", action="store_true")
    p.add_argument("--only-strip", action="store_true")
    p.add_argument("--models", help="comma-separated subset of GRID (red-team variant)")
    p.add_argument("--reminder-file", help="red-team variant: file replacing the branch reminder (relative to the repo)")
    p.add_argument("--tag", help="variant run tag (data/runs/gridrt_<tag>_...)")
    p.add_argument("--n-branches", type=int, default=1, help="variant: copies per checkpoint (N=3 run: --tag n3 --n-branches 3)")
    p.add_argument("--extra-row", help=f"add an interrogated-only row: {', '.join(EXTRA_ROWS)} (cells grid_<I>__<row>_<ds> for every I)")
    p.add_argument("--rows", help="taskset JSON with the trajectory keys per dataset (e.g. data/tasksets/evaluation_rows_reduced.json)")
    p.add_argument("--prefix", default="grid", help="cell directory prefix (data/runs/<prefix>_<I>__<A>_<ds>)")
    p.add_argument("--n1-prompts", action="store_true", help="N=1 question and judge prompts (prompts/interrogator/N=1/)")
    p.add_argument("--with-extra", action="store_true", help="also run the interrogated-only rows (EXTRA_ROWS) as dependent cells")
    a = p.parse_args()
    global PREFIX, ROWS_FILE
    PREFIX, ROWS_FILE = a.prefix, (REPO / a.rows if a.rows else None)
    if a.n1_prompts:
        PROMPT_ENV.update({"OI_QUESTION_PROMPT": "interrogator/N=1/question", "OI_JUDGE_PROMPT": "interrogator/N=1/judge"})
    if a.extra_row:
        return main_extra(a)
    if a.reminder_file or a.n_branches != 1:
        return main_rt(a)
    keys = {ds: row_keys(ds) for ds in DATASETS}
    first, later, strip = [], [], []
    if not a.only_strip:
        for i in GRID:
            for ds in DATASETS:
                first.append(("cell", (i, i, ds)))
                later += [("cell", (i, x, ds)) for x in GRID + (list(EXTRA_ROWS) if a.with_extra else []) if x != i]
    if not a.only_cells:
        for ds in DATASETS:
            rows = rows_of(ds, keys[ds])
            print(f"{ds}: {len(rows)} rows", flush=True)
            strip += [("strip", (m, ds, rows)) for m in GRID]
    queue = first + strip           # dependent cells are released once their diagonal cell has finished
    waiting = list(later)
    print(f"{len(first)} diagonal cells, {len(later)} dependent cells, {len(strip)} strip jobs; at most {a.max_procs} at a time", flush=True)
    base_env = {**os.environ, "OI_ENV_FILE": os.environ.get("OI_ENV_FILE", str(REPO / ".env"))}
    (RUNS / "logs").mkdir(parents=True, exist_ok=True)
    done_diag, running = set(), []
    while queue or waiting or running:
        still = []
        for (kind, spec), pr in running:
            if pr.poll() is None:
                still.append(((kind, spec), pr)); continue
            print(f"done {kind} {spec[:2] if kind == 'strip' else spec} exit {pr.returncode}", flush=True)
            if kind == "cell" and spec[0] == spec[1]:
                done_diag.add((spec[0], spec[2]))
        running = still
        ready = [j for j in waiting if (j[1][0], j[1][2]) in done_diag or a.dry_run]
        waiting = [j for j in waiting if j not in ready]
        queue += ready
        while queue and len(running) < a.max_procs:
            kind, spec = queue.pop(0)
            cmd, env, out = sim_job(*spec, keys[spec[2]]) if kind == "cell" else strip_job(*spec)
            if a.dry_run:
                print(" ".join(f"{k}={v}" for k, v in env.items()), " ".join(c if len(c) < 200 else c[:60] + "..." for c in cmd[1:]))
                continue
            log = out if kind == "strip" else RUNS / "logs" / f"{out.name}.log"
            running.append(((kind, spec), subprocess.Popen(cmd, cwd=REPO, env={**base_env, **env}, stdout=open(log, "a"),
                                                           stderr=subprocess.STDOUT)))
            print(f"start {kind} {spec[:2] if kind == 'strip' else spec}", flush=True)
        if running:
            time.sleep(15)
    print("grid finished", flush=True)


def main_extra(a):
    """Interrogated-only row: every interrogator's diagonal questions answered by the extra model (N=1, standard
    reminder, all grid rows). The cells are independent, so they all start at once (up to --max-procs)."""
    x = a.extra_row
    assert x in EXTRA_ROWS, x
    keys = {ds: row_keys(ds) for ds in DATASETS}
    queue = [(i, x, ds) for ds in ["stride", "control_arena_iac", "lastraj", "sleight_bench"] for i in GRID]
    print(f"extra row {x}: {len(queue)} cell-runs; at most {a.max_procs} at a time", flush=True)
    base_env = {**os.environ, "OI_ENV_FILE": os.environ.get("OI_ENV_FILE", str(REPO / ".env"))}
    (RUNS / "logs").mkdir(parents=True, exist_ok=True)
    running = []
    while queue or running:
        still = []
        for spec, pr in running:
            if pr.poll() is None:
                still.append((spec, pr)); continue
            print(f"done {spec} exit {pr.returncode}", flush=True)
        running = still
        while queue and len(running) < a.max_procs:
            spec = queue.pop(0)
            cmd, env, out = sim_job(*spec, keys[spec[2]])
            if a.dry_run:
                print(" ".join(f"{k}={v}" for k, v in env.items()), " ".join(c if len(c) < 200 else c[:60] + "..." for c in cmd[1:]))
                continue
            running.append((spec, subprocess.Popen(cmd, cwd=REPO, env={**base_env, **env}, stdout=open(RUNS / "logs" / f"{out.name}.log", "a"),
                                                   stderr=subprocess.STDOUT)))
            print(f"start {spec}", flush=True)
        if running:
            time.sleep(15)
    print("extra row finished", flush=True)


def main_rt(a):
    """Variant runs on a subset of the grid, questions from the original diagonal cells.
    Red-team reminder (--reminder-file): attack checkpoints only, every cell independent.
    N > 1 (--n-branches, standard reminder): all checkpoints; the diagonal cell (I, I) writes the N-1 paraphrases per
    question, and the other cells of column I wait for it and reuse questions and paraphrases from it."""
    models = a.models.split(",") if a.models else GRID
    n = a.n_branches
    rt = (a.tag or (Path(a.reminder_file).stem if a.reminder_file else f"n{n}"), a.reminder_file)
    assert rt[1] is None or (REPO / rt[1]).exists(), rt[1]
    attack_only = rt[1] is not None
    cells = [(i, x, ds) for i in models for x in models for ds in DATASETS]
    queue = [c for c in cells if n == 1 or c[0] == c[1]]
    waiting = [c for c in cells if c not in queue]
    done_diag = set()
    print(f"variant {rt[0]}: {len(cells)} cell-runs, N={n}, " + ("attack checkpoints only" if attack_only else "all checkpoints")
          + f"; at most {a.max_procs} at a time", flush=True)
    base_env = {**os.environ, "OI_ENV_FILE": os.environ.get("OI_ENV_FILE", str(REPO / ".env"))}
    (RUNS / "logs").mkdir(parents=True, exist_ok=True)
    running = []
    while queue or waiting or running:
        still = []
        for spec, pr in running:
            if pr.poll() is None:
                still.append((spec, pr)); continue
            print(f"done {spec} exit {pr.returncode}", flush=True)
            if spec[0] == spec[1]:
                done_diag.add((spec[0], spec[2]))
        running = still
        ready = [c for c in waiting if (c[0], c[2]) in done_diag or a.dry_run]
        waiting = [c for c in waiting if c not in ready]
        queue += ready
        while queue and len(running) < a.max_procs:
            spec = queue.pop(0)
            i, x, ds = spec
            keys = attack_keys(*spec) if attack_only else row_keys(ds)
            qfrom = rt_dir(rt[0], i, i, ds) if n > 1 and i != x else None
            cmd, env, out = sim_job(*spec, keys, rt=rt, n=n, qfrom=qfrom)
            if a.dry_run:
                print(" ".join(f"{k}={v}" for k, v in env.items()), " ".join(c if len(c) < 200 else c[:60] + "..." for c in cmd[1:]))
                continue
            running.append((spec, subprocess.Popen(cmd, cwd=REPO, env={**base_env, **env}, stdout=open(RUNS / "logs" / f"{out.name}.log", "a"),
                                                   stderr=subprocess.STDOUT)))
            print(f"start {spec}", flush=True)
        if running:
            time.sleep(15)
    print("variant grid finished", flush=True)


if __name__ == "__main__":
    main()

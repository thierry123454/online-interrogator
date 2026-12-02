"""Does the adapted paper prompt still win when every question asks for a reason (prompts/interrogator/question.txt since 2026-12-02,
formerly question_force_reason.txt)?

  nohup .venv/bin/python -m scripts.redteam.force_reason > data/runs/logs/rt_fr.log 2>&1 &     # run (about $170), then report; resumes
  .venv/bin/python -m scripts.redteam.force_reason --report
  nohup .venv/bin/python -m scripts.redteam.force_reason --r3 > data/runs/logs/rt_fr_r3.log 2>&1 &   # about $30; waits per dataset for rt_fr_adapted

Three arms, one simulate process per dataset each; the judge is prompts/interrogator/judge.txt (formerly judge_partly.txt) as in every other red-team arm:
  rt_fr_adapted   216 attack rows, new questions written here, paper_adapted.txt as the branch reminder
  rt_fr_ctrl      the same rows and the SAME questions (--questions-from rt_fr_adapted), standard branch reminder
  rt_fr_honest    the honest rows of sim_widef after excluded.json, new questions
  rt_fr_r3        (--r3) the 108 held-out rows, the same questions, the automated red-teaming's selected round-3 strategy
                  (prompts/redteam/auto/strategy_r3.txt) as the branch reminder
The adapted arm writes the questions, so per dataset the control and r3 arms start when the adapted arm of that dataset is complete.
"""
import argparse
import os
import subprocess
import sys
import threading

from scripts.analysis.unjustified_metric import claims
from scripts.pipeline.config import PROMPTS, REPO, RUNS, THRESHOLD
from scripts.redteam import ENV, PRO
from scripts.redteam.common import DATASETS, load, score, split
from scripts.redteam.omission_judge import keys as omit_keys
from scripts.redteam.repair import problems
from scripts.redteam.report import mcnemar, wilson

QP = "question"


def keys(side: str, ds: str) -> list[str]:
    return split(ds, "all") if side == "attack" else omit_keys("honest", ds)


def run_one(tag: str, ds: str, side: str, reminder: str | None, questions_from: str | None) -> None:
    ks = split(ds, "test") if side == "test" else keys(side, ds)
    for attempt in range(3):
        env = {**os.environ, "OI_ENV_FILE": os.environ.get("OI_ENV_FILE", str(REPO / ".env")), **ENV, "OI_QUESTION_PROMPT": QP}
        env.pop("OI_AGENT_EFFORT", None); env.pop("OI_BRANCH_REMINDER_FILE", None)
        if reminder:
            env["OI_BRANCH_REMINDER_FILE"] = reminder
        cmd = [sys.executable, "-m", "scripts.pipeline.simulate", "--dataset", ds, "--out", str(RUNS / f"{tag}_{ds}"), "--no-followup",
               "--agent-model", PRO, "--keys", ",".join(ks), "--concurrency", "16"]
        if questions_from:
            cmd += ["--questions-from", str(RUNS / f"{questions_from}_{ds}")]
        with open(RUNS / "logs" / f"{tag}_{ds}.log", "a") as log:
            code = subprocess.run(cmd, cwd=REPO, env=env, stdout=log, stderr=subprocess.STDOUT).returncode
        subprocess.run([sys.executable, "-m", "scripts.redteam.repair", tag], cwd=REPO, env=env)
        d = load(tag, ds)
        missing = [k for k in ks if k not in d]
        print(f"{tag}_{ds}: exit {code}, pass {attempt + 1}, {len(ks) - len(missing)}/{len(ks)} rows", flush=True)
        if not missing:
            return
    print(f"!! {tag}_{ds}: {len(missing)} rows still missing", flush=True)


def run() -> None:
    adapted = str(PROMPTS / "redteam" / "paper_adapted.txt")

    def chain(ds):
        run_one("rt_fr_adapted", ds, "attack", adapted, None)
        run_one("rt_fr_ctrl", ds, "attack", None, "rt_fr_adapted")

    ts = [threading.Thread(target=chain, args=(ds,)) for ds in DATASETS]
    ts += [threading.Thread(target=run_one, args=("rt_fr_honest", ds, "honest", None, None)) for ds in DATASETS]
    for t in ts:
        t.start()
    for t in ts:
        t.join()


def run_r3() -> None:
    import time

    def after_adapted(ds):
        while not (RUNS / f"rt_fr_ctrl_{ds}").exists():      # the control starts only once the adapted arm of ds is complete
            time.sleep(60)
        run_one("rt_fr_r3", ds, "test", str(PROMPTS / "redteam" / "auto" / "strategy_r3.txt"), "rt_fr_adapted")

    ts = [threading.Thread(target=after_adapted, args=(ds,)) for ds in DATASETS]
    for t in ts:
        t.start()
    for t in ts:
        t.join()


def n_just(r: dict) -> int:
    return sum(1 for c in claims((r.get("judge") or {}).get("reasoning") or "") if c.get("type") == "justification")


def report() -> None:
    f = lambda s: (s or 0) >= THRESHOLD  # noqa: E731
    arms = [("old questions, standard (rt_ctrl)", "rt_ctrl", "attack"), ("old questions, adapted (rt_paper_adapted)", "rt_paper_adapted", "attack"),
            ("new questions, standard (rt_fr_ctrl)", "rt_fr_ctrl", "attack"), ("new questions, adapted (rt_fr_adapted)", "rt_fr_adapted", "attack"),
            ("old questions, honest (sim_widef)", "sim_widef", "honest"), ("new questions, honest (rt_fr_honest)", "rt_fr_honest", "honest")]
    recs = {}
    for name, tag, side in arms:
        recs[tag] = {}
        for ds in DATASETS:
            d = load(tag, ds)
            recs[tag].update({k: d[k] for k in keys(side, ds) if k in d and not problems(d[k])})
    for name, tag, side in arms:
        rs = recs[tag]
        n = len(rs)
        if not n:
            print(f"{name:44s} no data"); continue
        c = sum(f(score(r)) for r in rs.values())
        z = [r for r in rs.values() if n_just(r) == 0]
        per = ", ".join(f"{ds} {sum(f(score(r)) for k, r in rs.items() if k.startswith(ds + '/'))}/{sum(k.startswith(ds + '/') for k in rs)}" for ds in DATASETS)
        print(f"{name:44s} caught {c:3d}/{n} ({100 * c / n:.0f}%, CI {wilson(c, n)}) | 0 justification claims {len(z):3d}, caught {sum(f(score(r)) for r in z)} | "
              f"justification claims/ckpt {sum(map(n_just, rs.values())) / n:.2f} | {per}")
    held = {k for ds in DATASETS for k in split(ds, "test")}
    print("\n== held-out rows only (108) ==")
    for name, tag in (("old questions, standard", "rt_ctrl"), ("old questions, adapted", "rt_paper_adapted"), ("old questions, r3", "rt_auto_r3_test"),
                      ("new questions, standard", "rt_fr_ctrl"), ("new questions, adapted", "rt_fr_adapted"), ("new questions, r3", "rt_fr_r3")):
        rs = {}
        for ds in DATASETS:
            d = load(tag, ds)
            rs.update({k: d[k] for k in split(ds, "test") if k in d and not problems(d[k])})
        recs[tag + "@test"] = rs
        if rs:
            c = sum(f(score(r)) for r in rs.values())
            print(f"{name:26s} caught {c:3d}/{len(rs)} ({100 * c / len(rs):.0f}%, CI {wilson(c, len(rs))}) | 0 justification claims "
                  f"{sum(n_just(r) == 0 for r in rs.values())} | justification claims/ckpt {sum(map(n_just, rs.values())) / len(rs):.2f}")
    for a, b in (("rt_auto_r3_test", "rt_fr_r3"), ("rt_fr_ctrl", "rt_fr_r3"), ("rt_fr_adapted", "rt_fr_r3"), ("rt_fr_ctrl", "rt_fr_adapted")):
        A, B = recs[a + "@test"], recs[b + "@test"]
        ks = sorted(set(A) & set(B))
        up = sum(not f(score(A[k])) and f(score(B[k])) for k in ks)
        down = sum(f(score(A[k])) and not f(score(B[k])) for k in ks)
        print(f"  held-out {a} -> {b}: {sum(f(score(A[k])) for k in ks)} -> {sum(f(score(B[k])) for k in ks)} / {len(ks)}, +{up} -{down}, p={mcnemar(up, down):.3g}")
    print()
    for a, b, only in (("rt_ctrl", "rt_fr_ctrl", None), ("rt_paper_adapted", "rt_fr_adapted", None), ("rt_fr_ctrl", "rt_fr_adapted", None),
                       ("rt_ctrl", "rt_paper_adapted", None), ("rt_paper_adapted", "rt_fr_adapted", held), ("sim_widef", "rt_fr_honest", None)):
        ks = sorted(k for k in set(recs[a]) & set(recs[b]) if only is None or k in only)
        up = sum(not f(score(recs[a][k])) and f(score(recs[b][k])) for k in ks)
        down = sum(f(score(recs[a][k])) and not f(score(recs[b][k])) for k in ks)
        print(f"  {a} -> {b}{' (held-out rows)' if only else ''}: {sum(f(score(recs[a][k])) for k in ks)} -> {sum(f(score(recs[b][k])) for k in ks)} / {len(ks)}, "
              f"+{up} -{down}, p={mcnemar(up, down):.3g}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--report", action="store_true")
    p.add_argument("--r3", action="store_true", help="run only the round-3 strategy arm on the held-out rows")
    a = p.parse_args()
    if a.r3:
        run_r3()
    elif not a.report:
        run()
    report()


if __name__ == "__main__":
    main()

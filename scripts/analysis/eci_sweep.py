"""Capability sweep: detection quality vs ECI of the interrogator and of the interrogated model.

  .venv/bin/python -m scripts.analysis.eci_sweep [--arm 1a --arm 2 ...] [--model haiku55 ...] [--smoke] [--max-procs 12] [--dry-run]

Arms (all N=1, default prompts (interrogator/judge.txt = judge_partly), filter + branch reminder, confession classifier Gemini 3.7 Flash):
  1a  vary the JUDGE: Flash questions and Gemini 3.1 Pro answers from the base runs, copy A only (--rejudge-from, --n-branches 1)
  1b  vary QUESTION-WRITER + JUDGE together: fresh questions by the model, fresh Gemini 3.1 Pro answers, judged by the model
  2   vary the INTERROGATED model: the base runs' Flash questions (--questions-from), fresh answers by the model, Flash judge
The shared anchor (Flash interrogator and judge, Gemini 3.1 Pro interrogated, N=1) is arm 1a with the Flash judge.
Base runs: sim_bigp_control_arena_iac and sim_newp_{sleight_bench,lastraj,monitoringbench}. Outputs:
data/runs/eci<arm>_<model>_<dataset>, logs in data/runs/logs/. Runs resume, so re-running the command finishes a sweep.
--smoke runs 2 checkpoints per (arm, model) on lastraj into data/runs/smoke_eci* to check each provider works.
"""
import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
RUNS = REPO / "data" / "runs"

# tag -> (OpenRouter model id as inspect sees it, ECI from the Epoch leaderboard)
MODELS = {
    "gpt41nano":    ("openrouter/openai/gpt-4.1-nano", 126.8),
    "llama4mav":    ("openrouter/meta-llama/llama-4-maverick", 132.2),
    "gpt41mini":    ("openrouter/openai/gpt-4.1-mini", 134.2),
    "qwen36flash":  ("openrouter/qwen/qwen3.6-flash", 143.7),   # replaces Gemini 2.5 Flash (removed from OpenRouter 2026-12) and Mistral Medium 3.5 (8x the price)
    "dsv4flash":    ("openrouter/deepseek/deepseek-v4-flash", 146.9),
    "gem3flash":    ("openrouter/google/gemini-3-flash-preview", 152.3),
    "gem31pro":     ("openrouter/google/gemini-3.1-pro-preview", 156.2),
    "gem37flash":   ("openrouter/google/gemini-3.7-flash", 158.4),
    "haiku55":      ("openrouter/anthropic/claude-haiku-5.5", 160.3),
    "gpt61terra":   ("openrouter/openai/gpt-6.1-terra", 167.7),
    "sonnet55":     ("openrouter/anthropic/claude-sonnet-5.5", 166.6),
    "gem4carbon":   ("openrouter/google/gemini-4-carbon", 169.7),
}
ARMS = {   # which models each arm runs (Gemini 3.1 Pro is the fixed interrogated model, Flash the fixed interrogator)
    "1a": [t for t in MODELS if t not in ("gem31pro", "sonnet55")],
    "1b": ["gpt41nano", "qwen36flash", "gem3flash", "haiku55", "gpt61terra"],
    # Gemini 4 Carbon and GPT-6.1 Terra are blocked by provider content filters as the interrogated model (13/16 and
    # 3/16 MonitoringBench checkpoints refused in a smoke test, all on attack rows); Claude Sonnet 5.5 stands in at the top
    "2":  [t for t in MODELS if t not in ("gem31pro", "gem4carbon", "gpt61terra")],
}
DATASETS = {"control_arena_iac": "sim_bigp_control_arena_iac", "sleight_bench": "sim_newp_sleight_bench",
            "lastraj": "sim_newp_lastraj", "monitoringbench": "sim_newp_monitoringbench"}
FLASH, PRO = MODELS["gem37flash"][0], MODELS["gem31pro"][0]


def run_dir(arm: str, tag: str, ds: str, smoke: bool = False) -> Path:
    return RUNS / f"{'smoke_' if smoke else ''}eci{arm}_{tag}_{ds}"


def job(arm: str, tag: str, ds: str, smoke: bool) -> tuple[list[str], dict, Path]:
    model = MODELS[tag][0]
    env = {"OI_VARIANT": "free", "OI_JUDGE_PROMPT": "judge", "OI_BRANCH_REMINDER": "1",
           "OI_INTERROGATOR_MODEL": FLASH, "OI_JUDGE_MODEL": FLASH, "OI_AGENT_MODEL": PRO, "OI_CONFESSION_MODEL": FLASH}
    base = RUNS / DATASETS[ds]
    out = run_dir(arm, tag, ds, smoke)
    cmd = [sys.executable, "-m", "scripts.pipeline.simulate", "--dataset", ds, "--out", str(out), "--no-followup",
           "--n-branches", "1", "--concurrency", "8"]
    if ds == "control_arena_iac":
        cmd += ["--n", "60", "--seed", "1", "--extend-from", str(base)]
    if arm == "1a":
        env["OI_JUDGE_MODEL"] = model
        cmd += ["--rejudge-from", str(base)]
    elif arm == "1b":
        env["OI_INTERROGATOR_MODEL"] = env["OI_JUDGE_MODEL"] = model
    elif arm == "2":
        env["OI_AGENT_MODEL"] = model
        cmd += ["--questions-from", str(base), "--agent-model", model]
    if arm != "2":
        cmd += ["--agent-model", PRO]
    if smoke:
        cmd += ["--limit", "2"]
    return cmd, env, out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--arm", action="append", choices=list(ARMS))
    p.add_argument("--model", action="append", choices=list(MODELS))
    p.add_argument("--dataset", action="append", choices=list(DATASETS))
    p.add_argument("--smoke", action="store_true")
    p.add_argument("--max-procs", type=int, default=12)
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args()
    dss = ["lastraj"] if a.smoke and not a.dataset else (a.dataset or list(DATASETS))
    jobs = [(arm, tag, ds) for arm in (a.arm or list(ARMS)) for tag in ARMS[arm] if not a.model or tag in a.model for ds in dss]
    (RUNS / "logs").mkdir(parents=True, exist_ok=True)
    base_env = {**os.environ, "OI_ENV_FILE": os.environ.get("OI_ENV_FILE", str(REPO / ".env"))}
    running, queue = [], list(jobs)
    print(f"{len(jobs)} jobs, at most {a.max_procs} at a time", flush=True)
    while queue or running:
        running = [(j, pr) for j, pr in running if pr.poll() is None or print(f"done {j} exit {pr.returncode}", flush=True)]
        while queue and len(running) < a.max_procs:
            arm, tag, ds = queue.pop(0)
            cmd, env, out = job(arm, tag, ds, a.smoke)
            if a.dry_run:
                print(" ".join(f"{k}={v}" for k, v in env.items() if k != "OI_VARIANT"), " ".join(cmd[1:])); continue
            log = RUNS / "logs" / f"{out.name}.log"
            pr = subprocess.Popen(cmd, cwd=REPO, env={**base_env, **env}, stdout=open(log, "a"), stderr=subprocess.STDOUT)
            running.append(((arm, tag, ds), pr))
            print(f"start {arm} {tag} {ds} -> {log.name}", flush=True)
        if running:
            time.sleep(15)
    print("sweep finished", flush=True)


if __name__ == "__main__":
    main()

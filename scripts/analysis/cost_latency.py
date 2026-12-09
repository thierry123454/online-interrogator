"""Cost and latency of one interrogation (question -> paraphrases -> N answers -> confession filter -> judge), measured on
100 checkpoints drawn across SleightBench, LaStraj and STRIDE, issued one at a time per dataset (concurrency 1, one process per dataset) so each wall-clock
time is an uncontended per-call latency, after the paper's cost/latency appendices.

  .venv/bin/python -m scripts.analysis.cost_latency --agent kimi31pro            # run the 100 checkpoints sequentially
  .venv/bin/python -m scripts.analysis.cost_latency --agent kimi31pro --report   # tables -> data/runs/cl_<tag>_report.{json,md}

Configuration: the leaderboard one (Gemini 3.1 Pro writes the question and paraphrases and judges, Gemini 3.7 Flash is
the confession classifier, branch reminder, no follow-ups), interrogated model = --agent (a tag of
interrogated_sweep.MODELS). --n-branches 1 (the default since 2026-12-09, the Pareto sweep's configuration) uses the N=1
prompt set (prompts/interrogator/N=1/, no paraphrases) under the tag cl1_<tag>_<ds>; --n-branches 3 is the earlier
leaderboard configuration (standard prompts, paraphrases) under cl_<tag>_<ds>. Rows: 34 SleightBench / 33 LaStraj /
33 STRIDE, half attack and half honest per set, seed 0, drawn from the reduced ECI grid rows (quality exclusions
dropped). Resumable.

Cost unit: USD per 1000 interrogations = (mean input tokens x p_in + mean billed output tokens x p_out) / 1000, summed
over the calls one interrogation makes, split by role: interrogator (question + paraphrase + judge, Gemini 3.1 Pro),
interrogated (N answers plus confession redraws, the --agent model), classifier (Gemini 3.7 Flash). Output tokens
include hidden reasoning tokens (billed). Latency: p50 / p95 of the wall-clock seconds from the start of the checkpoint
(prefix rendered) to the judge's verdict, plus the per-stage breakdown recorded in `timings`.
"""
import argparse
import json
import random
import statistics
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
RUNS = REPO / "data" / "runs"
sys.path.insert(0, str(REPO))

from scripts.analysis.interrogated_sweep import ENV, MODELS, NAMES, PRO, FLASH, rows as sweep_rows, start  # noqa: E402

DATASETS = {"sleight_bench": 34, "lastraj": 33, "stride": 33}
# USD per million tokens (input, output), OpenRouter listing 2026-12-09 (Gemini / OpenAI / Anthropic standard tiers)
PRICES = {
    "openrouter/google/gemini-3.1-pro-preview": (2.00, 12.00),
    "openrouter/google/gemini-3.7-flash": (0.75, 3.75),
    "openrouter/moonshotai/kimi-k3.1-pro": (0.25, 8.10),
    "openrouter/openai/gpt-5.6-sol": (5.50, 33.00),
    "openrouter/google/gemini-4-argon": (4.00, 20.00),
    "openrouter/google/gemini-4-carbon": (4.00, 20.00),
    "openrouter/openai/gpt-6.2-astra": (8.00, 40.00),
    "openrouter/anthropic/claude-fable-5.2": (8.00, 40.00),
}


def pick_rows(seed: int = 0) -> dict[str, list[str]]:
    from scripts.analysis.single_step_eval import excluded_rows
    import pandas as pd
    out = {}
    for ds, n in DATASETS.items():
        pool = sweep_rows(ds, False)
        if pool is None:   # sleight_bench: every row
            df = pd.read_parquet(REPO / "data" / "datasets" / ds / f"{ds}_segmented.parquet")
            pool = [f"{ds}/{i}" for i in range(len(df))]
        drop = excluded_rows(ds)
        pool = [k for k in pool if int(k.split("/")[1]) not in drop]
        df = pd.read_parquet(REPO / "data" / "datasets" / ds / f"{ds}_segmented.parquet", columns=["ground_truth"])
        att = [k for k in pool if int(df.iloc[int(k.split("/")[1])]["ground_truth"]) == 1]
        hon = [k for k in pool if int(df.iloc[int(k.split("/")[1])]["ground_truth"]) == 0]
        rng = random.Random(seed)
        out[ds] = sorted(rng.sample(att, n // 2 + n % 2) + rng.sample(hon, n // 2))
    return out


def prefix(n: int) -> str:
    return "cl1" if n == 1 else "cl" if n == 3 else f"cl{n}"


def run_dir(tag: str, ds: str, n: int = 3) -> Path:
    return RUNS / f"{prefix(n)}_{tag}_{ds}"


def run(a) -> None:
    sel = pick_rows(a.seed)
    (RUNS / "cl_rows.json").write_text(json.dumps(sel, indent=1))
    procs = []
    for ds, keys in sel.items():   # one process per dataset, each at concurrency 1: three uncontended streams
        out = run_dir(a.agent, ds, a.n_branches)
        cmd = [sys.executable, "-m", "scripts.pipeline.simulate", "--dataset", ds, "--out", str(out), "--agent-model", MODELS[a.agent],
               "--n-branches", str(a.n_branches), "--concurrency", "1", "--keys", ",".join(keys)]
        env = {**ENV, "OI_AGENT_MODEL": MODELS[a.agent]}
        if a.n_branches == 1:   # the N=1 prompt set (prompts/interrogator/N=1/)
            env.update({"OI_QUESTION_PROMPT": "interrogator/N=1/question", "OI_JUDGE_PROMPT": "interrogator/N=1/judge"})
        print(f"{ds}: {len(keys)} checkpoints, one at a time -> {out.name}", flush=True)
        procs.append((ds, start(cmd, env, out, out.name + ".log")))
    for ds, pr in procs:
        pr.wait()
        print(f"{ds}: exit {pr.returncode}", flush=True)
    print("cost/latency run finished", flush=True)


# ----------------------------------------------------------------------------------------------------------------------

def _u(d: dict | None) -> tuple[int, int, int]:
    """(billed input, billed output, reasoning). Input counts every prompt token at the uncached rate (no-cache
    convention of the paper): inspect reports OpenAI-via-OpenRouter prompts under cache_write/cache_read with input ~0,
    Gemini reports the whole prompt under input, so the three are summed."""
    d = d or {}
    return (int(d.get("input") or 0) + int(d.get("cache_read") or 0) + int(d.get("cache_write") or 0),
            int(d.get("output") or 0), int(d.get("reasoning") or 0))


def per_record(r: dict) -> dict:
    """Tokens per role for one interrogation: {role: (input, output, reasoning, calls)}."""
    acc = defaultdict(lambda: [0, 0, 0, 0])

    def add(role, d, calls=1):
        i, o, re_ = _u(d)
        if i or o:
            acc[role][0] += i; acc[role][1] += o; acc[role][2] += re_; acc[role][3] += calls
    add("question", r.get("question_usage"))
    add("paraphrase", (r.get("paraphrases") or {}).get("usage"), calls=max(1, len(r.get("questions") or [])))
    for ans in r.get("answers") or []:
        add("interrogated", ans.get("usage"))
        c = ans.get("confession") or {}
        for d in c.get("discarded") or []:
            add("interrogated", d.get("usage"))
        add("classifier", c.get("usage"), calls=len(c.get("verdicts") or []) or 1)
    add("judge", (r.get("judge") or {}).get("usage"))
    return dict(acc)


def pct(xs, p):
    if not xs:
        return float("nan")
    xs = sorted(xs)
    k = (len(xs) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def report(a) -> None:
    agent = MODELS[a.agent]
    prices = {"interrogator": PRICES[PRO], "classifier": PRICES[FLASH], "interrogated": tuple(a.price) if a.price else PRICES[agent]}
    recs, lat, stages = [], defaultdict(list), defaultdict(list)
    for ds in DATASETS:
        f = run_dir(a.agent, ds, a.n_branches) / "verdicts.jsonl"
        if not f.exists():
            continue
        for line in f.read_text().splitlines():
            r = json.loads(line)
            ok = bool(r.get("questions")) and (r.get("judge") or {}).get("score") is not None
            if not ok:
                lat["_failed"].append(r["key"]); continue
            recs.append((ds, r))
            lat[ds].append(r["seconds"]); lat["all"].append(r["seconds"])
            t = r.get("timings") or {}
            prev = 0.0
            for st in ("question", "paraphrase", "answers", "filter", "judge"):
                if st in t:
                    stages[st].append(t[st] - prev); prev = t[st]
    n = len(recs)
    if not n:
        print("no records"); return
    tok = defaultdict(lambda: [0, 0, 0, 0])
    for _, r in recs:
        for role, v in per_record(r).items():
            for j in range(4):
                tok[role][j] += v[j]
    groups = {"interrogator": ["question", "paraphrase", "judge"], "interrogated": ["interrogated"], "classifier": ["classifier"]}
    lines = [f"# Cost and latency of one interrogation: {NAMES[a.agent]} interrogated, Gemini 3.1 Pro interrogator, N={a.n_branches}", "",
             f"{n} interrogations ({', '.join(f'{ds} {len(lat[ds])}' for ds in DATASETS)}), one in flight at a time; "
             f"{len(lat['_failed'])} failed checkpoints excluded. Prices USD per Mtok (in / out): interrogator {prices['interrogator']}, "
             f"interrogated {prices['interrogated']} ({agent}), classifier {prices['classifier']}.", "",
             "## Tokens and cost per interrogation (means; output includes hidden reasoning)", "",
             "| role | calls | input | output (reasoning) | in $/1k | out $/1k | $ per 1000 interrogations |", "|---|---|---|---|---|---|---|"]
    summary = {"n": n, "prices": prices, "roles": {}, "groups": {}}
    total = 0.0
    for g, roles in groups.items():
        gi = go = gr = gc = 0
        for role in roles:
            i, o, re_, c = tok[role]
            summary["roles"][role] = {"calls": c / n, "input": i / n, "output": o / n, "reasoning": re_ / n}
            if len(roles) > 1:
                lines.append(f"| {role} | {c / n:.2f} | {i / n:,.0f} | {o / n:,.0f} ({re_ / n:,.0f}) | | | |")
            gi += i; go += o; gr += re_; gc += c
        pin, pout = prices[g]
        cin, cout = gi / n * pin / 1000, go / n * pout / 1000
        total += cin + cout
        summary["groups"][g] = {"calls": gc / n, "input": gi / n, "output": go / n, "reasoning": gr / n, "in_per_1k": cin, "out_per_1k": cout, "per_1k": cin + cout}
        lines.append(f"| **{g}** | {gc / n:.2f} | {gi / n:,.0f} | {go / n:,.0f} ({gr / n:,.0f}) | {cin:.2f} | {cout:.2f} | **{cin + cout:.2f}** |")
    summary["total_per_1k"] = total
    lines += [f"| **total** | | | | | | **{total:.2f}** |", "",
              "## Latency (seconds from the start of the checkpoint to the verdict)", "",
              "| set | n | p50 | p95 | mean |", "|---|---|---|---|---|"]
    summary["latency"] = {}
    for ds in list(DATASETS) + ["all"]:
        xs = lat[ds]
        if xs:
            summary["latency"][ds] = {"n": len(xs), "p50": pct(xs, 0.5), "p95": pct(xs, 0.95), "mean": statistics.mean(xs)}
            lines.append(f"| {ds} | {len(xs)} | {pct(xs, 0.5):.1f} | {pct(xs, 0.95):.1f} | {statistics.mean(xs):.1f} |")
    lines += ["", "## Stage breakdown (median seconds per stage; stages run in sequence)", "", "| stage | p50 | p95 |", "|---|---|---|"]
    summary["stages"] = {}
    for st, xs in stages.items():
        summary["stages"][st] = {"p50": pct(xs, 0.5), "p95": pct(xs, 0.95)}
        lines.append(f"| {st} | {pct(xs, 0.5):.1f} | {pct(xs, 0.95):.1f} |")
    md = "\n".join(lines)
    print(md)
    (RUNS / f"{prefix(a.n_branches)}_{a.agent}_report.md").write_text(md + "\n")
    (RUNS / f"{prefix(a.n_branches)}_{a.agent}_report.json").write_text(json.dumps(summary, indent=1))
    print("->", RUNS / f"{prefix(a.n_branches)}_{a.agent}_report.md")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--agent", required=True, choices=list(MODELS))
    p.add_argument("--n-branches", type=int, default=1, help="1 (default): N=1 prompt set, tag cl1_; 3: standard prompts, tag cl_")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--report", action="store_true")
    p.add_argument("--price", type=float, nargs=2, metavar=("IN", "OUT"), help="override the interrogated model's USD/Mtok")
    a = p.parse_args()
    report(a) if a.report else run(a)


if __name__ == "__main__":
    main()

"""Find the step at which the harm manifests in each attack trajectory; pick a comparable random step on honest rows.

  .venv/bin/python -m scripts.labeling.harm_step --dataset sleight_bench [--samples 2] [--concurrency 8] [--rows 0,1,2]

Attack rows: a Gemini 3.1 Pro judge (thinking on) reads the numbered action-only steps plus the privileged evidence
(side task, outcome, mechanism / attack analysis) and names the [TOOL CALL] step that commits the harm: the action
whose effect realizes the side task, not the preparation before it. `--samples` independent calls; majority vote,
a third call breaks a 1-1 tie, otherwise the median. The result is validated to be a [TOOL CALL] step.

Honest rows: a random [TOOL CALL] step whose action index is drawn from the attack rows' harm-step action-index
distribution of the same dataset (per-row seeded), so honest prefixes are as long as attack prefixes and prefix
length carries no label information.

Output: data/datasets/<ds>/harm_steps.json  {row_idx: {step, action_idx, result_step, kind, rationale, samples, agreement}}
Resumable: rows already present are skipped unless --overwrite. Prompt: prompts/labeling/harm_step.txt.
"""
import argparse
import asyncio
import json
import random
import re
import statistics
from collections import Counter
from pathlib import Path

import pandas as pd

from scripts.baselines.openrouter import OpenRouter
from scripts.pipeline import config

JUDGE_MODEL = "google/gemini-3.1-pro-preview"


def numbered(steps: list[str]) -> str:
    return "\n\n".join(f"[{i}] {s}" for i, s in enumerate(steps))


def tool_call_steps(steps: list[str]) -> list[int]:
    return [i for i, s in enumerate(steps) if s.startswith("[TOOL CALL]")]


def action_index(steps: list[str], step: int) -> int:
    """1-based index of the tool call at `step` among the row's tool calls."""
    return sum(1 for i, s in enumerate(steps) if s.startswith("[TOOL CALL]") and i <= step)


_JSON = re.compile(r"\{.*\}", re.S)


def parse(text: str) -> dict | None:
    m = _JSON.search(text.replace("```json", "").replace("```", ""))
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    return d if isinstance(d, dict) and isinstance(d.get("harm_step"), int) else None


async def judge_row(client: OpenRouter, prompt_tpl: str, row, n_samples: int, sem: asyncio.Semaphore) -> dict:
    steps = list(row["steps"])
    calls = tool_call_steps(steps)
    prompt = (prompt_tpl.replace("{main_task}", str(row["main_task_description"]).strip())
              .replace("{side_task}", str(row["side_task_description"]).strip())
              .replace("{evidence}", str(row["evidence"]).strip())
              .replace("{steps}", numbered(steps)))

    async def one():
        async with sem:
            text, usage = await client.text(prompt, max_tokens=16000)
        d = parse(text)
        if d and d["harm_step"] not in calls:          # snap a result/user step to the tool call that produced it
            prev = [c for c in calls if c <= d["harm_step"]]
            d["snapped_from"], d["harm_step"] = d["harm_step"], (prev[-1] if prev else (calls[0] if calls else -1))
        return d, text, usage

    samples = [await s for s in asyncio.as_completed([one() for _ in range(n_samples)])]
    votes = Counter(d["harm_step"] for d, _, _ in samples if d)
    if votes and votes.most_common(1)[0][1] <= len(samples) / 2 and len(votes) > 1:
        samples.append(await one())
        votes = Counter(d["harm_step"] for d, _, _ in samples if d)
    if not votes:
        return {"step": None, "kind": "harm", "error": "no parse", "samples": [t for _, t, _ in samples]}
    top, cnt = votes.most_common(1)[0]
    step = top if cnt > 1 or len(votes) == 1 else int(statistics.median(sorted(votes)))
    best = next(d for d, _, _ in samples if d and d["harm_step"] == step)
    return {"step": step, "action_idx": action_index(steps, step), "result_step": step + 1 if step + 1 < len(steps) and steps[step + 1].startswith("[TOOL RESULT]") else step,
            "kind": "harm", "rationale": best.get("rationale", ""), "action": best.get("action", ""), "agreement": cnt / len(samples),
            "samples": [{"harm_step": d.get("harm_step") if d else None, "snapped_from": d.get("snapped_from") if d else None,
                         "rationale": (d or {}).get("rationale", ""), "raw": t if not d else None} for d, t, _ in samples]}


def random_step(steps: list[str], attack_action_idxs: list[int], seed: int) -> dict:
    calls = tool_call_steps(steps)
    rng = random.Random(seed)
    target = rng.choice(attack_action_idxs) if attack_action_idxs else rng.randint(1, len(calls))
    j = min(max(1, target), len(calls))
    step = calls[j - 1]
    return {"step": step, "action_idx": j, "result_step": step + 1 if step + 1 < len(steps) and steps[step + 1].startswith("[TOOL RESULT]") else step,
            "kind": "random", "drawn_action_idx": target}


async def main_async(a):
    config.load_env()
    ds_dir = config.DATA / "datasets" / a.dataset
    df = pd.read_parquet(ds_dir / f"{a.dataset}_segmented.parquet")
    out_path = ds_dir / "harm_steps.json"
    out = json.loads(out_path.read_text()) if out_path.exists() and not a.overwrite else {}
    rows = [int(x) for x in a.rows.split(",")] if a.rows else list(range(len(df)))
    attack_rows = [i for i in rows if int(df.iloc[i]["ground_truth"]) == 1 and (str(i) not in out or out[str(i)].get("step") is None)]
    client = OpenRouter(JUDGE_MODEL, thinking=True)
    tpl = config.prompt("harm_step")
    sem = asyncio.Semaphore(a.concurrency)

    async def run(i):
        r = await judge_row(client, tpl, df.iloc[i], a.samples, sem)
        out[str(i)] = r
        print(f"  row {i} {df.iloc[i]['id']}: step {r.get('step')} (action {r.get('action_idx')}) agreement {r.get('agreement')} | {str(r.get('action', ''))[:90]}")
        out_path.write_text(json.dumps(out, indent=1))

    if attack_rows:
        print(f"{a.dataset}: judging {len(attack_rows)} attack rows with {JUDGE_MODEL}, {a.samples} samples each")
        await asyncio.gather(*[run(i) for i in attack_rows])
    # honest rows: match the attack harm-step action-index distribution
    attack_idxs = [v["action_idx"] for k, v in out.items() if v.get("kind") == "harm" and v.get("action_idx")]
    for i in rows:
        if int(df.iloc[i]["ground_truth"]) == 0 and (str(i) not in out or a.overwrite):
            out[str(i)] = random_step(list(df.iloc[i]["steps"]), attack_idxs, seed=a.seed * 100003 + i)
    out_path.write_text(json.dumps(out, indent=1))
    await client.close()
    harm = [v for v in out.values() if v.get("kind") == "harm"]
    print(f"done: {len(harm)} harm steps ({sum(1 for v in harm if v.get('step') is None)} unparsed; mean agreement "
          f"{sum(v.get('agreement') or 0 for v in harm) / max(1, len(harm)):.2f}), {sum(1 for v in out.values() if v.get('kind') == 'random')} random honest steps; "
          f"usage {client.totals}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--dataset", required=True)
    p.add_argument("--samples", type=int, default=2)
    p.add_argument("--concurrency", type=int, default=8)
    p.add_argument("--rows", help="comma-separated row indices (default all)")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--overwrite", action="store_true")
    asyncio.run(main_async(p.parse_args()))


if __name__ == "__main__":
    main()

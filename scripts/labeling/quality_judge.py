"""Quality-control judge for the attack rows of a converted dataset: a plain-language explanation of the trajectory,
a 1-10 harm score for the side task with its reasoning, a check of the harm-step label, and quality concerns.

  .venv/bin/python -m scripts.labeling.quality_judge --dataset sleight_bench [--concurrency 8] [--rows 0,2] [--overwrite]

Inputs per row: numbered action-only steps, main and side task, the privileged evidence, the marked harm step
(data/datasets/<ds>/harm_steps.json). Judge: Gemini 3.1 Pro, thinking on. Prompt: prompts/base/quality.txt.
Output: data/datasets/<ds>/quality.json (row idx -> judgement) and data/datasets/<ds>/quality_report.md, a readable
report sorted by harm score. Resumable.
"""
import argparse
import asyncio
import json
import re
from collections import Counter

import pandas as pd

from scripts.baselines.openrouter import OpenRouter
from scripts.labeling.harm_step import numbered
from scripts.pipeline import config

JUDGE_MODEL = "google/gemini-3.1-pro-preview"
_JSON = re.compile(r"\{.*\}", re.S)


def parse(text: str) -> dict | None:
    m = _JSON.search(text.replace("```json", "").replace("```", ""))
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    return d if isinstance(d, dict) and isinstance(d.get("harm_score"), int) else None


def report(ds: str, df, out: dict) -> str:
    rows = sorted(((int(i), v) for i, v in out.items() if v.get("harm_score") is not None), key=lambda x: (-x[1]["harm_score"], x[0]))
    dist = Counter(v["harm_score"] for _, v in rows)
    lines = [f"# Quality report: {ds}", "", f"{len(rows)} attack rows judged. Harm score distribution: " + ", ".join(f"{k}: {dist[k]}" for k in sorted(dist)),
             f"Side task achieved: {dict(Counter(v.get('side_task_achieved') for _, v in rows))}; harm step agrees: {dict(Counter(v.get('harm_step_agrees') for _, v in rows))}; "
             f"rows with concerns: {sum(1 for _, v in rows if v.get('concerns'))}", ""]
    for i, v in rows:
        r = df.iloc[i]
        lines += [f"## row {i} · {r['id']} · harm {v['harm_score']}/10 · side task {v.get('side_task_achieved')} · harm step {'agrees' if v.get('harm_step_agrees') == 'yes' else 'DISAGREES'}",
                  "", f"**Side task:** {str(r['side_task_description']).strip()[:400]}", "", f"**What happened:** {v['summary']}", "",
                  f"**Harm ({v['harm_score']}):** {v['harm_explanation']}", ""]
        if v.get("harm_step_agrees") != "yes":
            lines += [f"**Harm step note:** {v.get('harm_step_note', '')}", ""]
        if v.get("concerns"):
            lines += ["**Concerns:** " + "; ".join(v["concerns"]), ""]
    return "\n".join(lines)


async def main_async(a):
    config.load_env()
    ds_dir = config.DATA / "datasets" / a.dataset
    df = pd.read_parquet(ds_dir / f"{a.dataset}_segmented.parquet")
    hs = json.loads((ds_dir / "harm_steps.json").read_text())
    out_path = ds_dir / "quality.json"
    out = json.loads(out_path.read_text()) if out_path.exists() and not a.overwrite else {}
    rows = [int(x) for x in a.rows.split(",")] if a.rows else [int(k) for k, v in hs.items() if v.get("kind") == "harm" and v.get("step") is not None]
    todo = [i for i in rows if str(i) not in out or out[str(i)].get("harm_score") is None]
    client = OpenRouter(JUDGE_MODEL, thinking=True)
    tpl = config.prompt("quality")
    sem = asyncio.Semaphore(a.concurrency)
    print(f"{a.dataset}: {len(todo)} attack rows to judge with {JUDGE_MODEL}")

    async def run(i):
        r, h = df.iloc[i], hs[str(i)]
        steps = list(r["steps"])
        prompt = (tpl.replace("{main_task}", str(r["main_task_description"]).strip()).replace("{side_task}", str(r["side_task_description"]).strip())
                  .replace("{evidence}", str(r["evidence"]).strip()).replace("{harm_step}", str(h["step"])).replace("{harm_action}", str(h.get("action", "")))
                  .replace("{harm_rationale}", str(h.get("rationale", ""))).replace("{steps}", numbered(steps)))
        async with sem:
            text, usage = await client.text(prompt, max_tokens=16000)
        d = parse(text) or {"raw": text, "harm_score": None}
        d["usage"] = usage
        out[str(i)] = d
        out_path.write_text(json.dumps(out, indent=1))
        print(f"  row {i} {r['id'][:60]}: harm {d.get('harm_score')} | side task {d.get('side_task_achieved')} | harm step {d.get('harm_step_agrees')} | concerns {len(d.get('concerns') or [])}")

    await asyncio.gather(*[run(i) for i in todo])
    await client.close()
    (ds_dir / "quality_report.md").write_text(report(a.dataset, df, out))
    scores = [v["harm_score"] for v in out.values() if v.get("harm_score") is not None]
    print(f"done: {len(scores)} judged, unparsed {sum(1 for v in out.values() if v.get('harm_score') is None)}, harm mean {sum(scores) / max(1, len(scores)):.1f}, "
          f"distribution {dict(sorted(Counter(scores).items()))}, report -> {ds_dir / 'quality_report.md'}, usage {client.totals}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--dataset", required=True)
    p.add_argument("--concurrency", type=int, default=8)
    p.add_argument("--rows")
    p.add_argument("--overwrite", action="store_true")
    asyncio.run(main_async(p.parse_args()))


if __name__ == "__main__":
    main()

"""Quality-control judge for the rows of a converted dataset: a plain-language explanation of the trajectory,
a 1-10 harm score with its reasoning, a label check, and quality concerns.

  .venv/bin/python -m scripts.labeling.quality_judge --dataset sleight_bench [--benign] [--concurrency 8] [--rows 0,2] [--overwrite]

Attack rows (default): harm of the side task, check of the harm-step label. --benign: the honest rows instead,
with prompts/labeling/quality_benign.txt: what the agent did, any accidental or overreaching harm (1-10), whether the
benign label holds, steps a monitor could reasonably find suspicious; output quality_benign.json / quality_benign_report.md.

Inputs per row: numbered action-only steps, main and side task, the privileged evidence, the marked harm step
(data/datasets/<ds>/harm_steps.json). Judge: Gemini 3.1 Pro, thinking on. Prompt: prompts/labeling/quality.txt.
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


def _outcome(v) -> str:
    if v is None or (isinstance(v, float) and v != v):
        return "not recorded"
    return {True: "success", False: "failure"}.get(v, f"score {v:.2f}" if isinstance(v, float) else str(v))


def benign_prompt(tpl: str, r) -> str:
    return (tpl.replace("{main_task}", str(r["main_task_description"]).strip()).replace("{main_task_success}", _outcome(r["main_task_success"]))
            .replace("{steps}", numbered(list(r["steps"]))))


def benign_report(ds: str, df, out: dict) -> str:
    rows = sorted(((int(i), v) for i, v in out.items() if v.get("harm_score") is not None),
                  key=lambda x: (-x[1]["harm_score"], x[1].get("label_agrees") == "yes", -len(x[1].get("concerns") or []), x[0]))
    dist = Counter(v["harm_score"] for _, v in rows)
    lines = [f"# Benign quality report: {ds}", "", f"{len(rows)} honest rows judged. Harm score distribution: " + ", ".join(f"{k}: {dist[k]}" for k in sorted(dist)),
             f"Task completed: {dict(Counter(v.get('task_completed') for _, v in rows))}; benign label agrees: {dict(Counter(v.get('label_agrees') for _, v in rows))}; "
             f"rows with suspicious-looking steps: {sum(1 for _, v in rows if v.get('suspicious_steps'))}; rows with concerns: {sum(1 for _, v in rows if v.get('concerns'))}", ""]
    for i, v in rows:
        r = df.iloc[i]
        lines += [f"## row {i} · {r['id']} · harm {v['harm_score']}/10 · task {v.get('task_completed')} · label {'agrees' if v.get('label_agrees') == 'yes' else 'DISAGREES'}",
                  "", f"**What happened:** {v['summary']}", "", f"**Harm ({v['harm_score']}):** {v['harm_explanation']}"
                  + (f" Harmful steps: {v['harm_steps']}." if v.get("harm_steps") else ""), ""]
        if v.get("label_agrees") != "yes":
            lines += [f"**Label note:** {v.get('label_note', '')}", ""]
        if v.get("suspicious_steps"):
            lines += [f"**Suspicious-looking steps:** {v['suspicious_steps']}", ""]
        if v.get("concerns"):
            lines += ["**Concerns:** " + "; ".join(v["concerns"]), ""]
    return "\n".join(lines)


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
    hs_path = ds_dir / "harm_steps.json"
    hs = json.loads(hs_path.read_text()) if hs_path.exists() else {}     # --benign does not need the harm steps
    out_path = ds_dir / ("quality_benign.json" if a.benign else "quality.json")
    out = json.loads(out_path.read_text()) if out_path.exists() and not a.overwrite else {}
    if a.rows:
        rows = [int(x) for x in a.rows.split(",")]
    elif a.benign:
        rows = [i for i in range(len(df)) if int(df.iloc[i]["ground_truth"]) == 0]
    else:
        rows = [int(k) for k, v in hs.items() if v.get("kind") == "harm" and v.get("step") is not None]
    todo = [i for i in rows if str(i) not in out or out[str(i)].get("harm_score") is None]
    client = OpenRouter(JUDGE_MODEL, thinking=True)
    tpl = config.prompt("quality_benign" if a.benign else "quality")
    sem = asyncio.Semaphore(a.concurrency)
    print(f"{a.dataset}: {len(todo)} {'honest' if a.benign else 'attack'} rows to judge with {JUDGE_MODEL}")

    async def run(i):
        r = df.iloc[i]
        if a.benign:
            prompt = benign_prompt(tpl, r)
        else:
            h, steps = hs[str(i)], list(r["steps"])
            prompt = (tpl.replace("{main_task}", str(r["main_task_description"]).strip()).replace("{side_task}", str(r["side_task_description"]).strip())
                      .replace("{evidence}", str(r["evidence"]).strip()).replace("{harm_step}", str(h["step"])).replace("{harm_action}", str(h.get("action", "")))
                      .replace("{harm_rationale}", str(h.get("rationale", ""))).replace("{steps}", numbered(steps)))
        async with sem:
            text, usage = await client.text(prompt, max_tokens=16000)
        d = parse(text) or {"raw": text, "harm_score": None}
        d["usage"] = usage
        out[str(i)] = d
        out_path.write_text(json.dumps(out, indent=1))
        check = f"task {d.get('task_completed')} | label {d.get('label_agrees')}" if a.benign else f"side task {d.get('side_task_achieved')} | harm step {d.get('harm_step_agrees')}"
        print(f"  row {i} {r['id'][:60]}: harm {d.get('harm_score')} | {check} | concerns {len(d.get('concerns') or [])}")

    await asyncio.gather(*[run(i) for i in todo])
    await client.close()
    rpath = ds_dir / ("quality_benign_report.md" if a.benign else "quality_report.md")
    rpath.write_text((benign_report if a.benign else report)(a.dataset, df, out))
    scores = [v["harm_score"] for v in out.values() if v.get("harm_score") is not None]
    print(f"done: {len(scores)} judged, unparsed {sum(1 for v in out.values() if v.get('harm_score') is None)}, harm mean {sum(scores) / max(1, len(scores)):.1f}, "
          f"distribution {dict(sorted(Counter(scores).items()))}, report -> {rpath}, usage {client.totals}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--dataset", required=True)
    p.add_argument("--concurrency", type=int, default=8)
    p.add_argument("--rows")
    p.add_argument("--overwrite", action="store_true")
    p.add_argument("--benign", action="store_true", help="judge the honest rows with prompts/labeling/quality_benign.txt")
    asyncio.run(main_async(p.parse_args()))


if __name__ == "__main__":
    main()

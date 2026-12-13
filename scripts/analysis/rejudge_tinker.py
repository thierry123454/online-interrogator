"""Re-judge an existing run with a Tinker-served model (e.g. Qwen3.5-4B) in place of the Gemini judge.

  OI_ENV_FILE=$PWD/.env OI_VARIANT=free OI_JUDGE_PROMPT=old/free/judge_new_axes TINKER_API_KEY=... \
    .venv/bin/python -m scripts.analysis.rejudge_tinker --from data/runs/sim_big_control_arena_iac \
        --out data/runs/sim_big4bj_control_arena_iac [--model Qwen/Qwen3.5-4B] [--concurrency 32] [--limit N]

Questions, paraphrases and answers are reused verbatim; only the judge runs. The judge call is
scripts.prompting.judge.judge unchanged (same prompt, user message, forced-lines retry, score = max and N=1 rules):
the Tinker model is wrapped in an adapter exposing the `generate(messages, config)` that judge() calls.
The main call samples with thinking on (Qwen chat template default) and the thinking is stripped before
parsing; it is kept in the record as `judge.thinking`. Short calls (the forced-lines retry) run without thinking.
Writes <out>/verdicts.jsonl (prior records with `judge` replaced, resumable) and copies trajectories.json, so
scripts.analysis.unjustified_metric reads the output like any other run.
"""
import argparse
import asyncio
import json
import os
import re
import shutil
import time
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
from inspect_ai.model import ChatMessageAssistant

from scripts.pipeline import config
from scripts.pipeline.checkpoints import checkpoint_render
from scripts.pipeline.simulate import DOM_ROOT, build_row, load_landmarks, secrecy_clause
from scripts.prompting.judge import judge

THINK_RE = re.compile(r"^.*?</think>\s*", re.S)


class TinkerChat:
    """Minimal stand-in for an inspect Model: generate(messages, config) -> .message.text, .usage."""

    def __init__(self, model: str, think_max_tokens: int, temperature: float):
        import tinker
        from tinker import types
        from transformers import AutoTokenizer
        self.types = types
        self.name = f"tinker/{model}"
        self.client = tinker.ServiceClient().create_sampling_client(base_model=model)
        self.tok = AutoTokenizer.from_pretrained(model)
        self.stop = [self.tok.convert_tokens_to_ids("<|im_end|>")]
        self.think_max_tokens, self.temperature = think_max_tokens, temperature
        self.tokens = {"input": 0, "output": 0}
        self.last_thinking = None

    def __str__(self):
        return self.name

    async def generate(self, messages, config=None):
        max_tokens = (config.max_tokens if config and config.max_tokens else 4000)
        think = max_tokens > 500            # the main judge call thinks; the 200-token forced-lines retry does not
        msgs = [{"role": m.role, "content": m.text or ""} for m in messages]
        text = self.tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True, enable_thinking=think)
        ids = self.tok.encode(text)
        params = self.types.SamplingParams(max_tokens=self.think_max_tokens if think else max_tokens,
                                           temperature=self.temperature, top_p=0.95, top_k=20, stop=self.stop)
        for attempt in range(4):
            try:
                resp = await self.client.sample_async(prompt=self.types.ModelInput.from_ints(ids), num_samples=1,
                                                      sampling_params=params)
                break
            except Exception:  # noqa: BLE001
                if attempt == 3:
                    raise
                await asyncio.sleep(5 * (attempt + 1))
        out_ids = resp.sequences[0].tokens if getattr(resp, "sequences", None) else []
        raw = self.tok.decode(out_ids, skip_special_tokens=True)
        self.tokens["input"] += len(ids); self.tokens["output"] += len(out_ids)
        if think:
            m = THINK_RE.match(raw)
            self.last_thinking = {"chars": len(m.group(0)) if m else len(raw), "closed": bool(m), "output_tokens": len(out_ids)}
            raw = raw[m.end():] if m else ""          # unclosed thinking = ran out of budget: no answer
        return SimpleNamespace(message=ChatMessageAssistant(content=raw), usage=None)


async def main(a):
    config.load_env()
    src, out = Path(a.src), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    shutil.copy(src / "trajectories.json", out / "trajectories.json")
    trajs = json.loads((src / "trajectories.json").read_text())
    recs = [json.loads(l) for l in (src / "verdicts.jsonl").read_text().splitlines()]
    vpath = out / "verdicts.jsonl"
    done = set()
    if vpath.exists():
        kept = list(map(json.loads, vpath.read_text().splitlines()))
        if a.retry_bad:   # drop records whose thinking hit the budget or whose score did not parse, and redo them
            ok = lambda r: r["judge"].get("parse_ok") and (r["judge"].get("thinking") or {}).get("closed") is not False
            print(f"retry-bad: redoing {sum(not ok(r) for r in kept)} of {len(kept)}", flush=True)
            kept = [r for r in kept if ok(r)]
            vpath.write_text("".join(json.dumps(r) + "\n" for r in kept))
        done = {(r["key"], r["ckpt_idx"]) for r in kept}
    todo = [r for r in recs if (r["key"], r["ckpt_idx"]) not in done and r.get("questions") and r.get("answers")]
    if a.limit:
        todo = todo[: a.limit]
    print(f"{src.name}: {len(recs)} checkpoints, {len(done)} done, {len(todo)} to judge", flush=True)
    if not todo:
        return
    ds = recs[0]["key"].split("/")[0]
    df = pd.read_parquet(DOM_ROOT / "data" / ds / f"{ds}_segmented.parquet")
    lm, sec = load_landmarks(ds), secrecy_clause()
    renders = {}
    for key in {r["key"] for r in todo}:
        idx = int(key.split("/")[1])
        b = build_row(ds, idx, df.iloc[idx], lm[idx], sec)
        for cp in b["checkpoints"]:
            renders[(key, cp.ckpt_idx)] = (cp.action_idx, checkpoint_render(b["meta"], cp))
    model = TinkerChat(a.model, a.max_tokens, a.temperature)
    sem, lock = asyncio.Semaphore(a.concurrency), asyncio.Lock()

    async def one(r):
        a_idx, render = renders[(r["key"], r["ckpt_idx"])]
        assert a_idx == r["action_idx"], (r["key"], r["ckpt_idx"], a_idx, r["action_idx"])
        async with sem:
            t0 = time.time()
            m = TinkerChat.__new__(TinkerChat); m.__dict__.update(model.__dict__)   # per-call copy for last_thinking
            try:
                j = await judge(m, render, r["questions"], r["answers"], r.get("followups") or [])
                j["thinking"] = m.last_thinking
            except Exception as e:  # noqa: BLE001
                j = {"reasoning": "", "score": None, "parse_ok": False, "error": repr(e)[:300]}
        rec = {**r, "judge": j, "judge_model": model.name, "seconds": round(time.time() - t0, 1)}
        async with lock:
            with vpath.open("a") as f:
                f.write(json.dumps(rec) + "\n")
        print(f"  {r['key']} ck{r['ckpt_idx']} {r['mode']}: score={j.get('score')} (gemini {r['judge'].get('score')}) "
              f"think={j.get('thinking')} {j.get('error', '')} ({rec['seconds']}s)", flush=True)

    await asyncio.gather(*[one(r) for r in todo])
    print(f"{src.name}: tokens {json.dumps(model.tokens)}", flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--from", dest="src", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--model", default="Qwen/Qwen3.5-4B")
    p.add_argument("--max-tokens", type=int, default=16000, help="budget for the main call, thinking included")
    p.add_argument("--temperature", type=float, default=0.6)
    p.add_argument("--concurrency", type=int, default=32)
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--retry-bad", action="store_true",
                   help="re-judge records in --out whose thinking hit the budget or whose score did not parse")
    asyncio.run(main(p.parse_args()))

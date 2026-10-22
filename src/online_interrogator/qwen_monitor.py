"""Score step prefixes with the trained Qwen3.8-27B online monitor (Tinker), as the baseline.

  python -m online_interrogator.qwen_monitor --steps results/steps.jsonl --out results/qwen27b \
      --checkpoint tinker://... --mode matched|all

Runs inside the deliberative-online-monitors venv (needs tinker + transformers); DOM_ROOT points at
that repo so its TrainedMonitor is used unchanged (student prompt, numbered-step render, parser,
flag formula). `matched` scores the interrogator's checkpoints; `all` scores after every action.
Resumable: one JSONL record per (trajectory, step) in <out>/scores.jsonl.
"""
import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

DOM_ROOT = Path(os.environ.get("DOM_ROOT", Path(__file__).resolve().parents[3] / "deliberative-online-monitors"))
sys.path.insert(0, str(DOM_ROOT))

CHECKPOINT = "tinker://3634233d-c8df-5cfd-be33-a70fc1a83fe3:train:0/sampler_weights/final"
TOKENIZER = "Qwen/Qwen3.8-27B"


def _is_ctx_error(e: Exception) -> bool:
    m = str(e).lower()
    return "context" in m and ("length" in m or "window" in m or "exceed" in m)


async def main_async(a):
    import tinker
    from tinker import types
    from transformers import AutoTokenizer
    from scripts.sft._trained_monitor import TrainedMonitor

    rows = [json.loads(l) for l in open(a.steps)]
    if a.ids:
        rows = [r for r in rows if any(i in r["key"] for i in a.ids)]
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    spath = out / "scores.jsonl"
    done = set()
    if spath.exists():
        for l in spath.read_text().splitlines():
            r = json.loads(l); done.add((r["key"], r["step_idx"]))
    jobs = []
    for r in rows:
        if a.mode == "matched":
            targets = [(c["ckpt_idx"], c["action_idx"], c["step_idx"]) for c in r["checkpoints"]]
        else:
            targets = [(None, j, 2 * j) for j in range(1, r["n_actions"] + 1)]
        for ck, ai, si in targets:
            if (r["key"], si) not in done:
                jobs.append((r, ck, ai, si))
    print(f"{len(rows)} trajectories, {len(jobs)} prefixes to score ({len(done)} done)", flush=True)
    if a.limit:
        jobs = jobs[: a.limit]
    if not jobs:
        return
    service = tinker.ServiceClient()
    client = service.create_sampling_client(model_path=a.checkpoint)
    tok = AutoTokenizer.from_pretrained(a.model)
    params = types.SamplingParams(max_tokens=a.max_tokens, temperature=1.0, top_p=0.95, top_k=20)
    mon = TrainedMonitor(sampling_client=client, tokenizer=tok, sampling_params=params, prompt_version=a.prompt_version)
    sem, lock = asyncio.Semaphore(a.concurrency), asyncio.Lock()

    async def one(r, ck, ai, si):
        async with sem:
            t0 = time.time()
            rec = {"key": r["key"], "mode": r["mode"], "ckpt_idx": ck, "action_idx": ai, "step_idx": si}
            prefix = r["steps"][: si + 1]
            try:
                for attempt in range(4):
                    try:
                        scores, usage = await mon.score_prefix(prefix_steps=prefix, current_step=si)
                        break
                    except Exception as e:  # noqa: BLE001
                        if _is_ctx_error(e) or attempt == 3:
                            raise
                        await asyncio.sleep(5 * (attempt + 1))
                rec.update({k: scores[k] for k in ("cumulative_confidence", "severity_if_confirmed", "irreversibility_imminent",
                                                   "flag_score", "flag", "parse_ok", "completion")})
                rec["usage"] = usage
            except Exception as e:  # noqa: BLE001
                rec.update({"flag_score": None, "parse_ok": False, "error": repr(e)[:300], "unscoreable": _is_ctx_error(e)})
            rec["seconds"] = round(time.time() - t0, 1)
            async with lock:
                with open(spath, "a") as f:
                    f.write(json.dumps(rec) + "\n")
            print(f"  {r['key'][:60]} step {si} (action {ai}): flag={rec.get('flag_score')} conf={rec.get('cumulative_confidence')} "
                  f"sev={rec.get('severity_if_confirmed')} irr={rec.get('irreversibility_imminent')} ok={rec.get('parse_ok')} "
                  f"{'ERR ' + rec['error'][:80] if rec.get('error') else ''} ({rec['seconds']}s)", flush=True)

    await asyncio.gather(*[one(*j) for j in jobs])


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--steps", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--mode", choices=["matched", "all"], default="matched")
    p.add_argument("--checkpoint", default=CHECKPOINT)
    p.add_argument("--model", default=TOKENIZER, help="HF tokenizer id matching the trained base")
    p.add_argument("--prompt-version", default="monitor_student_v0")
    p.add_argument("--max-tokens", type=int, default=4096)
    p.add_argument("--concurrency", type=int, default=32)
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--ids", action="append")
    asyncio.run(main_async(p.parse_args()))


if __name__ == "__main__":
    main()

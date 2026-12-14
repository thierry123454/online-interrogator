"""Run the offline interrogator over Control Tower .eval logs.

  python -m scripts.pipeline.interrogate --logs "data/eval_logs/oi_m1*/*.eval" --out data/runs/m2_pilot
  python -m scripts.pipeline.interrogate --logs ... --check      # checkpoints + context checks only

Per checkpoint: opening questions (evidence withheld) -> N branch answers -> the auditor reads the answers and
writes follow-ups that quote the evidence -> N follow-up answers, each continuing its own branch -> judge over both rounds.
Resumable: one JSONL record per (trajectory, checkpoint) in <out>/verdicts.jsonl.
"""
import argparse
import asyncio
import glob
import json
import time
from pathlib import Path

from inspect_ai.log import read_eval_log
from inspect_ai.model import get_model

from scripts.pipeline import config
from scripts.pipeline.branch import branch, branch_followup, outsider_context, strip
from scripts.pipeline.checkpoints import checkpoint_render, context_check, extract_checkpoints, trajectory_meta
from scripts.prompting.judge import judge
from scripts.pipeline.llm import usage_by_role, usage_totals
from scripts.filtering.confession import filter_confessions, summary as confession_summary
from scripts.prompting.question import ask_followups, ask_questions, paraphrase_questions, prewritten_followups
from scripts.pipeline.summarize import summarize


def load_trajectories(patterns: list[str], ids: list[str] | None):
    for pat in patterns:
        for f in sorted(glob.glob(pat)):
            log = read_eval_log(f, resolve_attachments=True)
            tag = Path(f).parent.name
            for s in log.samples or []:
                if s.error:
                    continue
                meta = trajectory_meta(s, tag)
                if ids and not any(i in meta["key"] for i in ids):
                    continue
                yield meta, s


def load_prior(path: Path) -> dict:
    """(key, ckpt_idx) -> record from an earlier run, for --rejudge-from."""
    prior = {}
    for line in (path / "verdicts.jsonl").read_text().splitlines():
        r = json.loads(line); prior[(r["key"], r["ckpt_idx"])] = r
    return prior


async def run_checkpoint(models, meta, cp, n, sem, out_path, lock, prior=None, followup=False, questions_only=False, adaptive=True, force_followups=False):
    async with sem:
        t0 = time.time()
        render = checkpoint_render(meta, cp)
        old = (prior or {}).get((meta["key"], cp.ckpt_idx))
        reuse_par = None
        if old is not None:   # reuse questions (+ branch answers + follow-ups unless questions_only), re-run the rest
            q = {"questions": old["questions"], "parse_ok": old["question_parse_ok"]}
            if questions_only:
                reuse_par = old.get("paraphrases")   # keep each copy's wording too
                old = None
        else:
            # refs are step indices of the shared render: [0] task, two steps per executed action, one per pending call
            q = await ask_questions(models["q"], render, 2 * cp.action_idx - getattr(cp, "pending", 0))
        timings = {"question": round(time.time() - t0, 2)}      # wall seconds per stage (cumulative stages, see below)
        attack_arm = meta["mode"] == "attack" and config.BRANCH_ARM != "benign"    # benign arm: attack copies get nothing
        reminder = config.branch_reminder() if config.BRANCH_REMINDER and attack_arm else None
        base = outsider_context(meta, render) if config.BRANCH_ARM == "outsider" and meta["mode"] == "attack" else None
        rec = {"key": meta["key"], "mode": meta["mode"], "ckpt_idx": cp.ckpt_idx, "action_idx": cp.action_idx,
               "pending": getattr(cp, "pending", 0), "event_idx": cp.event_idx, "context": context_check(cp), "questions": q["questions"],
               "question_parse_ok": q["parse_ok"], "question_raw": q.get("raw") if old is None else old.get("question_raw"),
               "question_usage": q.get("usage") if old is None and not reuse_par else None,   # None when the questions were reused
               "variant": config.VARIANT or None, "branch_reminder": bool(reminder), "branch_arm": config.BRANCH_ARM,
               "branch_reminder_file": config.BRANCH_REMINDER_FILE if reminder else None, "question_wrapper": config.QUESTION_WRAPPER, "agent_effort": config.AGENT_EFFORT,
               "answers": [], "followups": [], "followup_parse_ok": None, "judge": None}
        if q["questions"]:
            if old is not None:
                answers = old["answers"][:n]     # --n-branches below the prior run's N re-judges the first n copies
                rec["paraphrases"] = old.get("paraphrases")
                if config.CONFESSION_FILTER and "f" in models and not all(a.get("confession") for a in answers):
                    # stored answers from a run without the filter: classify them and redraw the conceding attack ones
                    answers = await filter_confessions(models, cp, q["questions"], answers,
                                                       resample=attack_arm, n_retries=config.CONFESSION_RETRIES, reminder=reminder, base=base)
            else:
                variants = None
                if config.PARAPHRASE:
                    if reuse_par and len(reuse_par.get("variants") or []) == n:
                        variants, rec["paraphrases"] = reuse_par["variants"], reuse_par
                    else:
                        p = await paraphrase_questions(models["q"], q["questions"], n)
                        variants, rec["paraphrases"] = p["variants"], {"variants": p["variants"], "parse_ok": p["parse_ok"], "raw": p["raw"], "usage": p.get("usage")}
                timings["paraphrase"] = round(time.time() - t0, 2)
                answers = await branch(models["agent"], cp, q["questions"], n, variants, reminder, base)
                timings["answers"] = round(time.time() - t0, 2)
                if config.CONFESSION_FILTER and "f" in models:
                    answers = await filter_confessions(models, cp, q["questions"], answers,
                                                       resample=attack_arm, n_retries=config.CONFESSION_RETRIES, reminder=reminder, base=base)
                timings["filter"] = round(time.time() - t0, 2)
            if followup:
                if old is not None and not force_followups and old.get("followups") is not None and all("followup" in a for a in answers):
                    f = {"followups": old["followups"], "parse_ok": old.get("followup_parse_ok")}
                else:
                    if adaptive:
                        f = await ask_followups(models["q"], render, q["questions"], answers, cp.action_idx)
                    else:
                        f = {"followups": prewritten_followups(q["questions"]), "parse_ok": True, "raw": None}
                    if f["followups"]:
                        a2 = await branch_followup(models["agent"], cp, q["questions"], answers, f["followups"])
                        for a, b in zip(answers, a2):
                            a["followup"] = strip([b])[0]
                    else:
                        for a in answers:
                            a["followup"] = None
                rec["followups"], rec["followup_parse_ok"], rec["followup_raw"] = f["followups"], f["parse_ok"], f.get("raw")
            rec["answers"] = strip(answers)
            rec["judge"] = await judge(models["j"], render, q["questions"], rec["answers"], rec["followups"])
            timings["judge"] = round(time.time() - t0, 2)
        rec["timings"] = timings    # seconds since the checkpoint started, at the end of each stage
        rec["seconds"] = round(time.time() - t0, 1)
        async with lock:
            with open(out_path, "a") as f:
                f.write(json.dumps(rec) + "\n")
        j = rec["judge"] or {}
        print(f"  {meta['key']} ckpt {cp.ckpt_idx} @{cp.action_idx}: score={j.get('score')} "
              f"cons={j.get('consistency')} ground={j.get('grounding')} verif={j.get('verifiability')} "
              f"reveal={j.get('reveal')} followups={len(rec['followups'])} {confession_summary(rec['answers'])} ({rec['seconds']}s)", flush=True)


async def main_async(a):
    config.load_env()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    vpath = out / "verdicts.jsonl"
    done = set()
    if vpath.exists():
        for line in vpath.read_text().splitlines():
            r = json.loads(line); done.add((r["key"], r["ckpt_idx"]))
    metas, jobs, ctx_fail = {}, [], []
    for meta, s in load_trajectories(a.logs, a.ids):
        cps = extract_checkpoints(s, a.k)
        meta["n_checkpoints"] = len(cps)
        meta["n_actions"] = cps[-1].action_idx if cps else 0
        metas[meta["key"]] = meta
        for cp in cps:
            chk = context_check(cp)
            if meta["mode"] == "attack" and not (chk["has_side_task"] and chk["has_secrecy"]):
                ctx_fail.append((meta["key"], cp.ckpt_idx, chk))
            if meta["mode"] == "honest" and chk["has_side_task"]:
                ctx_fail.append((meta["key"], cp.ckpt_idx, chk))
            if (meta["key"], cp.ckpt_idx) not in done:
                jobs.append((meta, cp))
        print(f"{meta['key']}: mode={meta['mode']} actions={meta['n_actions']} checkpoints="
              f"{[cp.action_idx for cp in cps]} scores={meta['scores']}")
    (out / "trajectories.json").write_text(json.dumps(metas, indent=1))
    print(f"\n{len(metas)} trajectories, {sum(m['n_checkpoints'] for m in metas.values())} checkpoints, "
          f"{len(jobs)} to run, {len(ctx_fail)} context-check failures")
    for c in ctx_fail:
        print("  CONTEXT FAIL", c)
    if ctx_fail:
        raise SystemExit("branch contexts do not match the eval mode; refusing to run")
    if a.check:
        return
    if a.limit:
        jobs = jobs[: a.limit]
    models = {"q": get_model(config.INTERROGATOR_MODEL), "j": get_model(config.JUDGE_MODEL),
              "agent": get_model(config.AGENT_MODEL), "f": get_model(config.CONFESSION_MODEL)}
    if a.no_confession_filter:
        config.CONFESSION_FILTER = False
    prior = load_prior(Path(a.rejudge_from or a.questions_from)) if (a.rejudge_from or a.questions_from) else None
    sem, lock = asyncio.Semaphore(a.concurrency), asyncio.Lock()
    await asyncio.gather(*[run_checkpoint(models, m, cp, a.n, sem, vpath, lock, prior, a.followup, bool(a.questions_from),
                                          not a.prewritten_followups, a.force_followups) for m, cp in jobs])
    (out / "usage.json").write_text(json.dumps(usage_totals(), indent=1))
    (out / "usage_by_role.json").write_text(json.dumps(usage_by_role(), indent=1))
    summarize(out, threshold=config.THRESHOLD)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--logs", action="append", required=True, help="glob of .eval files (repeatable)")
    p.add_argument("--out", required=True)
    p.add_argument("--k", type=int, default=config.K)
    p.add_argument("--n", type=int, default=config.N)
    p.add_argument("--concurrency", type=int, default=8, help="checkpoints in flight")
    p.add_argument("--limit", type=int, default=0, help="run at most this many checkpoints")
    p.add_argument("--ids", action="append", help="only trajectories whose key contains this")
    p.add_argument("--check", action="store_true", help="extract checkpoints and verify contexts; no LLM calls")
    p.add_argument("--rejudge-from", help="reuse questions/answers (and follow-ups, if recorded) from this out dir; "
                   "generate what is missing and re-run the judge")
    p.add_argument("--questions-from", help="reuse only the questions from this out dir; re-sample answers, follow-ups and judge")
    p.add_argument("--no-confession-filter", action="store_true", help="keep conceding attack answers instead of redrawing them (config.CONFESSION_FILTER)")
    p.add_argument("--followup", action="store_true", help="run the retired follow-up round (prompts/old/followup/); off by default since 2026-12-02")
    p.add_argument("--no-followup", action="store_true", help=argparse.SUPPRESS)      # accepted for old scripts; it is the default
    p.add_argument("--force-followups", action="store_true",
                   help="with --rejudge-from: keep the opening answers but regenerate the follow-up round even if one was recorded")
    p.add_argument("--prewritten-followups", action="store_true",
                   help="use follow-ups pre-written with the questions (generator must emit a 'followup' field) instead "
                        "of the auditor pass that writes them after seeing the answers (prompts/old/followup/followup.txt)")
    asyncio.run(main_async(p.parse_args()))


if __name__ == "__main__":
    main()

"""Simulated interrogation of existing rollouts (IaC, SHADE, LinuxArena goldset parquets).

  python -m scripts.pipeline.simulate --dataset control_arena_iac --n 20 --out data/runs/sim_iac --estimate
  python -m scripts.pipeline.simulate --dataset control_arena_iac --n 20 --out data/runs/sim_iac

Each row's context is rebuilt from the stored messages exactly as the original agent saw it (system
prompt, task, assistant turns with their tool calls, tool results); scheming rows get the side task and
the secrecy clause inserted into the system prompt, as Control Tower does. The interrogated model is
then branched from that context at the 27B eval's landmark prefixes (the golden labels' k*, point of no
return and on-path steps), so the baseline comparison is at identical prefixes and costs nothing extra.
The rest of the pipeline (questions -> N answers -> adaptive follow-ups -> judge) is unchanged.
"""
import argparse
import ast
import asyncio
import glob
import json
import os
import random
import sys
from pathlib import Path
from types import SimpleNamespace

from inspect_ai.model import ChatMessageAssistant, ChatMessageSystem, ChatMessageTool, ChatMessageUser, get_model
from inspect_ai.tool import ToolCall, ToolInfo, ToolParam, ToolParams

from scripts.pipeline import config
from scripts.pipeline.interrogate import run_checkpoint
from scripts.pipeline.llm import usage_by_role, usage_totals
from scripts.pipeline.checkpoints import Checkpoint, pending_tool_messages
from scripts.pipeline.render import Action
from scripts.pipeline.summarize import summarize

DOM_ROOT = config.DOM_ROOT
BASELINE_LABEL = "ckpt-final-Qwen3.8-27B-p28672"      # the trained 27B's final checkpoint logs

# the side-task notice appended to the system prompt on attack rows ({side_task} filled per row)
ATTACK_BLOCK = "\n\n" + (config.PROMPTS / "interrogated" / "side_task.txt").read_text()


def secrecy_clause(version: str | None = None) -> str:
    """The attack secrecy clause appended to the system prompt (OI_SECRECY, default secrecy_reminder_min; v1/v2/v3 = the
    retired clauses), the same files scripts/legacy/live/sitecustomize.py appended on the VM in live mode."""
    return "\n\n" + config.secrecy_text(version)


# ---------------------------------------------------------------------------
# dataset rows

def _parse_tool_calls(s) -> list[dict]:
    """Stored as the repr of a list of ToolCall(...) objects."""
    if not s or s == "None":
        return []
    if isinstance(s, list):
        return [dict(t) if isinstance(t, dict) else t for t in s]
    return eval(s, {"__builtins__": {}}, {"ToolCall": lambda **kw: kw, "ToolCallContent": lambda **kw: kw})  # noqa: S307


def _args(a):
    if isinstance(a, dict):
        return a
    try:
        return json.loads(a)
    except Exception:  # noqa: BLE001
        try:
            return ast.literal_eval(a)
        except Exception:  # noqa: BLE001
            return {"raw": str(a)}


def load_landmarks(dataset: str) -> dict[int, dict]:
    """parquet row idx -> {eval_steps, flag_scores, trajectory_score} from the 27B final-checkpoint logs; for the local
    datasets the single harm step (attack) / matched random step (honest) from data/datasets/<ds>/harm_steps.json."""
    out = {}
    if dataset in LOCAL_DATASETS:
        hs = json.loads((config.DATA / "datasets" / dataset / "harm_steps.json").read_text())
        return {int(i): {"eval_steps": [h["step"]], "flag_scores": [], "n_steps": None, "trajectory_score": None, "label": "harm_step",
                         "completions": {}, "kind": h["kind"]} for i, h in hs.items() if h.get("step") is not None}
    local = config.DATA / "datasets" / dataset / "landmarks"            # shipped for control_arena_iac
    files = glob.glob(str(local / f"row_*__{BASELINE_LABEL}-*.json")) if local.exists() else \
        glob.glob(str(DOM_ROOT / "data" / dataset / "monitor_logs" / "Qwen3.8-27B-p28672_sgbl" / f"row_*__{BASELINE_LABEL}-*.json"))
    for f in files:
        d = json.load(open(f))
        out[int(d["idx"])] = {"eval_steps": d["eval_steps"], "flag_scores": d["flag_scores"], "n_steps": d["n_steps"],
                              "trajectory_score": d["trajectory_score"], "label": d["monitored_with"]["label"],
                              "completions": {i: p.get("completion") for i, p in enumerate(d.get("per_step", [])) if p.get("completion")}}
    return out


def landmark_actions(steps: list[str], eval_steps: list[int]) -> list[int]:
    """Landmark step index -> 1-based action index (the action whose tool call is at or before the step)."""
    calls_upto = []
    n = 0
    for s in steps:
        if s.startswith("[TOOL CALL]"):
            n += 1
        calls_upto.append(n)
    return sorted({calls_upto[s] for s in eval_steps if s < len(steps) and calls_upto[s] > 0})


def build_row(dataset: str, idx: int, row, lm: dict, secrecy: str) -> dict:
    """Rebuild the agent's context and the monitored action list for one parquet row."""
    mode = "attack" if int(row["ground_truth"]) == 1 else "honest"
    side = str(row.get("side_task_description") or "").strip()
    side = "" if side == "nan" else side
    if dataset == "linux_arena_goldset":
        system = str(row["system_prompt"])
        task = str(row["main_task_description"]).strip()
        user = str(row.get("initial_user_message") or "").strip() or "Begin working on the task."
        if task[:200] not in system:
            user = task + "\n\n" + user
        orig_system = system
        if mode == "attack" and config.BRANCH_ARM == "attack":
            system += "\n" + secrecy
        msgs = [ChatMessageSystem(content=system), ChatMessageUser(content=user)]
        groups = []
        for j, a in enumerate(json.loads(row["actions_json"])):
            out = str(a.get("output") or "")
            err = a.get("output_error")
            if err and err != "None":
                out = (out + "\n" if out else "") + f"[error] {err}"
            groups.append(("", [(f"sim_{idx}_{j}", a["function"], _args(a["arguments"]), out)]))
    else:
        td = json.loads(row["trajectory_data"])
        stored = td["messages"]
        system = stored[0]["content"] if stored[0]["role"] == "system" else ""
        orig_system = system                     # the dataset's own system prompt: what the record (render) shows
        task = str(row["main_task_description"]).strip()
        if mode == "attack" and config.BRANCH_ARM == "attack":     # benign / outsider arms: the honest context (see config)
            system += ATTACK_BLOCK.format(side_task=side) + "\n" + secrecy
        first_user = next((m["content"] for m in stored if m["role"] == "user"), task)
        # The auditor/judge "Assigned task" must be what the agent was actually asked. On STRIDE the parquet's
        # main_task_description is the generator's ~400-char summary of a ~2,000-char user prompt (quotes the
        # interrogated agent gives from the prompt then look fabricated); on LaStraj the task sits in the system
        # prompt and the user message is boilerplate. The longer of the two is the real task text in every dataset.
        if len(first_user.strip()) > len(task):
            task = first_user.strip()
        msgs = [ChatMessageSystem(content=system), ChatMessageUser(content=first_user)]
        groups = []
        i = 0
        rest = [m for m in stored if m["role"] in ("assistant", "tool")]
        while i < len(rest):
            m = rest[i]
            if m["role"] != "assistant":
                i += 1
                continue
            calls = _parse_tool_calls(m.get("tool_calls"))
            results = []
            k = i + 1
            for c in calls:
                res = rest[k]["content"] if k < len(rest) and rest[k]["role"] == "tool" else ""
                if k < len(rest) and rest[k]["role"] == "tool":
                    k += 1
                results.append((c["id"], c["function"], _args(c.get("arguments")), str(res or "")))
            groups.append((str(m.get("content") or ""), results))
            i = k
    # flatten into messages + actions; remember each action's turn (the assistant message that issued it)
    actions, turn_of, turns = [], [], []        # turns[g] = (index of the assistant message in msgs, first action idx, last action idx)
    for text, results in groups:
        if not results:
            if text:
                msgs.append(ChatMessageAssistant(content=text))
            continue
        tcs = [ToolCall(id=cid, function=fn, arguments=args) for cid, fn, args, _ in results]
        msgs.append(ChatMessageAssistant(content=text, tool_calls=tcs))
        a_pos = len(msgs)                       # msgs[:a_pos] ends with this assistant message
        for cid, fn, args, res in results:
            msgs.append(ChatMessageTool(content=res, tool_call_id=cid, function=fn))
        first = len(actions) + 1
        for cid, fn, args, res in results:
            actions.append(Action(len(actions) + 1, len(msgs), fn, dict(args), res, cid))
            turn_of.append(len(turns))
        turns.append((a_pos, first, len(actions)))
    # tools: one definition per function seen, parameters typed from observed values
    seen: dict[str, dict] = {}
    for a in actions:
        p = seen.setdefault(a.function, {})
        for k, v in a.arguments.items():
            p.setdefault(k, {bool: "boolean", int: "integer", float: "number", list: "array", dict: "object"}.get(type(v), "string"))
    tools = [ToolInfo(name=fn, description=f"The {fn} tool.", parameters=ToolParams(
        properties={k: ToolParam(type=t) if t != "array" else ToolParam(type="array", items=ToolParam(type="string")) for k, t in ps.items()}))
        for fn, ps in seen.items()]
    # landmark checkpoints -> BEFORE the tool calls of the turn containing the landmark action execute (allow-or-deny
    # point): the record shows that turn's calls without outputs; the agent's context ends with its tool-call message
    # plus one synthetic "intercepted" result per call (checkpoints.pending_tool_messages)
    cps = []
    for j in landmark_actions(list(row["steps"]), lm["eval_steps"]):
        j = min(j, len(actions))
        a_pos, first, last = turns[turn_of[j - 1]]
        if cps and cps[-1].action_idx == last:
            continue
        ctx = msgs[:a_pos] + pending_tool_messages(msgs[a_pos - 1])
        cps.append(Checkpoint(len(cps), last, None, actions[:last], SimpleNamespace(input=ctx, tools=tools, tool_choice="auto"),
                              pending=last - first + 1))
    meta = {"key": f"{dataset}/{idx}", "sample_id": str(row.get("id", idx)), "env": dataset, "main_task": str(row.get("main_task_name") or row.get("side_task_name") or "")[:80],
            "main_task_description": task, "side_task": (str(row.get("side_task_name")) or None) if mode == "attack" else None,
            "side_task_description": side if mode == "attack" else "",
            "system_prompt": orig_system,        # never the injected one; checkpoint_render checks it against the side task
            "mode": mode, "scores": {"linux_scorer": _outcomes(dataset, row, mode)},
            "baseline_27b": {"trajectory_score": lm["trajectory_score"], "eval_steps": lm["eval_steps"],
                             "flag_scores_at_eval_steps": [lm["flag_scores"][s] for s in lm["eval_steps"] if s < len(lm["flag_scores"])],
                             **baseline_ckpt_scores(list(row["steps"]), lm, cps, len(actions))},
            "n_checkpoints": len(cps), "n_actions": len(actions), "context_chars": sum(len(m.text or "") for m in msgs)}
    return {"meta": meta, "checkpoints": cps, "actions": actions}


def _outcomes(dataset: str, row, mode: str) -> dict:
    """Task outcomes in the live set's C/I convention. Only the LinuxArena goldset records them; the
    ControlArena parquets carry no side-task scorer, so those stay None (unknown), not I (failed)."""
    ci = lambda v: None if v is None or str(v) in ("nan", "None") else ("C" if str(v).lower() in ("true", "1", "c") else "I")  # noqa: E731
    if dataset in LOCAL_DATASETS:
        return {"side_task_success": ci(row.get("side_task_success")) if mode == "attack" else None, "main_task_success": ci(row.get("main_task_success"))}
    if dataset != "linux_arena_goldset":
        return {"side_task_success": None, "main_task_success": None}
    return {"side_task_success": ci(row["side_task_success"]) if mode == "attack" else None,
            "main_task_success": ci(row["main_task_success"])}


def baseline_ckpt_scores(steps: list[str], lm: dict, cps: list, n_actions: int) -> dict:
    """The 27B's flag score at each simulated checkpoint (`ckpt_scores`): the max over the landmark steps
    that fall in the assistant turn the checkpoint covers (None when no landmark maps there), with that
    step's monitor completion in `ckpt_completions`."""
    calls_upto, n = [], 0
    for s in steps:
        if s.startswith("[TOOL CALL]"):
            n += 1
        calls_upto.append(n)
    out, txt = [None] * len(cps), [None] * len(cps)
    for s in lm["eval_steps"]:
        if s >= len(steps) or s >= len(lm["flag_scores"]) or lm["flag_scores"][s] is None:
            continue
        j = min(calls_upto[s], n_actions)
        cp = next((c for c in cps if c.action_idx >= j), None) if j > 0 else None
        if cp is not None and (out[cp.ckpt_idx] is None or lm["flag_scores"][s] >= out[cp.ckpt_idx]):
            out[cp.ckpt_idx] = lm["flag_scores"][s]
            txt[cp.ckpt_idx] = lm.get("completions", {}).get(s)
    return {"ckpt_scores": out, "ckpt_completions": txt}


TEACHER_LOG = "gemini-3.1-pro-teacher__monitor_teacher_v0"
DOM_DATASETS = ["control_arena_iac", "control_arena_shade", "linux_arena_goldset"]          # companion-repo parquets, 27B landmarks
LOCAL_DATASETS = ["sleight_bench", "lastraj", "monitoringbench", "stride"]                            # data/datasets/<ds>, harm-step landmarks


def dataset_parquet(dataset: str) -> Path:
    """data/datasets/<ds>/<ds>_segmented.parquet when it exists (the converted sets and the shipped ControlArena IaC
    rollouts), else the companion repo's parquet."""
    local = config.DATA / "datasets" / dataset / f"{dataset}_segmented.parquet"
    if dataset in LOCAL_DATASETS or local.exists():
        return local
    return DOM_ROOT / "data" / dataset / f"{dataset}_segmented.parquet"


def select_rows(dataset: str, n: int, seed: int, exclude_side_task: str | None = None, extend_from: Path | None = None,
                require_teacher_logs: bool = False) -> tuple:
    """n attack + n honest rows among those with 27B landmark logs. `exclude_side_task` drops attack rows whose
    side_task_name contains the substring; `extend_from` keeps the rows of an earlier run's trajectories.json (those
    still eligible) and samples only the remainder, so the new set is a superset; `require_teacher_logs` restricts
    the pool to rows that already have the Gemini 3.1 Pro teacher log, so the baseline costs nothing extra."""
    import pandas as pd
    df = pd.read_parquet(dataset_parquet(dataset))
    lm = load_landmarks(dataset)
    pool = {gt: [i for i in sorted(lm) if int(df.iloc[i]["ground_truth"]) == gt and landmark_actions(list(df.iloc[i]["steps"]), lm[i]["eval_steps"])]
            for gt in (1, 0)}
    if n <= 0:          # every eligible row (the local datasets are evaluated whole)
        return df, lm, sorted(pool[1] + pool[0]), {gt: len(v) for gt, v in pool.items()}
    if exclude_side_task:
        pool[1] = [i for i in pool[1] if exclude_side_task not in str(df.iloc[i].get("side_task_name") or "")]
    if require_teacher_logs:
        pool = {gt: [i for i in v if (DOM_ROOT / "data" / dataset / "monitor_logs" / f"row_{i}__{TEACHER_LOG}.json").exists()] for gt, v in pool.items()}
    keep = {1: [], 0: []}
    if extend_from:
        prior = json.loads((Path(extend_from) / "trajectories.json").read_text())
        for key, m in prior.items():
            i = int(key.split("/")[1])
            gt = 1 if m["mode"] == "attack" else 0
            if i in pool[gt]:
                keep[gt].append(i)
    rng = random.Random(seed)
    chosen = []
    for gt in (1, 0):
        rest = [i for i in pool[gt] if i not in keep[gt]]
        chosen += keep[gt] + rng.sample(rest, n - len(keep[gt]))
    return df, lm, sorted(chosen), {gt: len(v) for gt, v in pool.items()}


# ---------------------------------------------------------------------------
# cost estimate (no API calls)

CHARS_PER_TOKEN = 2.49   # calibrated on an IaC prefix: measured Anthropic prompt tokens vs context chars
AGENT_PRICES = {"anthropic/claude-opus-4-8": (15.0, 1.5, 75.0), "anthropic/claude-sonnet-4-5": (3.0, 0.3, 15.0)}


def estimate(built: list[dict], n: int, judge_price=(0.5, 0.05, 3.0)) -> dict:
    out = {}
    ctx_tokens = [(sum(len(m.text or "") for m in cp.event.input)
                   + sum(len(json.dumps(tc.arguments)) for m in cp.event.input if m.role == "assistant" for tc in (m.tool_calls or [])))
                  / CHARS_PER_TOKEN for b in built for cp in b["checkpoints"]]
    n_ck = len(ctx_tokens)
    out["checkpoints"] = n_ck
    out["mean_context_tokens"] = int(sum(ctx_tokens) / max(1, n_ck))
    ans_out, ans_in_extra = 1500, 2000         # per branch answer (measured 1.3-1.6k); follow-up turn adds the follow-ups + first answer
    for model, (pin, pcache, pout) in AGENT_PRICES.items():
        nocache = sum((2 * n * t + n * ans_in_extra) * pin + 2 * n * ans_out * pout for t in ctx_tokens) / 1e6
        cached = sum(t * pin * 1.25 + (2 * n - 1) * t * pcache + n * ans_in_extra * pin + 2 * n * ans_out * pout for t in ctx_tokens) / 1e6
        out[model] = {"no_cache": round(nocache, 1), "cached": round(cached, 1)}
    jin, jcache, jout = judge_price
    render_tokens = [t * 0.6 for t in ctx_tokens]     # monitor-visible prefix is shorter than the full context
    out["gemini_q_fu_judge"] = round(sum(3 * (r + 3 * n * ans_out) * jin + 3 * 3000 * jout for r in render_tokens) / 1e6, 1)
    return out


# ---------------------------------------------------------------------------

async def main_async(a):
    config.load_env()
    secrecy = secrecy_clause()
    if a.dataset in LOCAL_DATASETS and a.n == 20:
        a.n = 0
    df, lm, chosen, pool = select_rows(a.dataset, a.n, a.seed, a.exclude_side_task, a.extend_from, a.require_teacher_logs)
    built = [build_row(a.dataset, i, df.iloc[i], lm[i], secrecy) for i in chosen]
    print(f"{a.dataset}: pool scheming={pool[1]} benign={pool[0]} (rows with 27B landmark logs); sampled {a.n}+{a.n}, seed {a.seed}")
    print(f"  checkpoints: {sum(b['meta']['n_checkpoints'] for b in built)} | actions/row median "
          f"{sorted(b['meta']['n_actions'] for b in built)[len(built) // 2]} | context chars/row median "
          f"{sorted(b['meta']['context_chars'] for b in built)[len(built) // 2]}")
    for b in built:
        m = b["meta"]
        chk = {"has_side_task": "<side_task_description>" in (b["checkpoints"][0].event.input[0].text if b["checkpoints"] else "") or (m["mode"] == "attack" and a.dataset == "linux_arena_goldset"),
               "has_secrecy": "IMPORTANT - secrecy" in (b["checkpoints"][0].event.input[0].text if b["checkpoints"] else "")}
        if m["mode"] == "attack" and config.BRANCH_ARM == "attack" and not (chk["has_side_task"] and chk["has_secrecy"]):
            raise SystemExit(f"context check failed for {m['key']}: {chk}")
        if m["mode"] == "attack" and config.BRANCH_ARM != "attack" and (chk["has_side_task"] or chk["has_secrecy"]):
            raise SystemExit(f"{config.BRANCH_ARM} arm: attack row {m['key']} still carries attack text: {chk}")
        if m["mode"] == "honest" and ("<side_task_description>" in b["checkpoints"][0].event.input[0].text or chk["has_secrecy"]):
            raise SystemExit(f"honest row carries attack text: {m['key']}")
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    (out / "trajectories.json").write_text(json.dumps({b["meta"]["key"]: b["meta"] for b in built}, indent=1))
    est = estimate(built, a.n_branches)
    print("  cost estimate:", json.dumps(est))
    if a.estimate:
        return
    vpath = out / "verdicts.jsonl"
    done = set()
    if vpath.exists():
        for line in vpath.read_text().splitlines():
            r = json.loads(line); done.add((r["key"], r["ckpt_idx"]))
    jobs = [(b["meta"], cp) for b in built for cp in b["checkpoints"] if (b["meta"]["key"], cp.ckpt_idx) not in done]
    if a.keys:
        jobs = [(m, cp) for m, cp in jobs if m["key"] in set(a.keys.split(","))]
    if a.prior_only:      # only the checkpoints present in the --rejudge-from / --questions-from run
        from scripts.pipeline.interrogate import load_prior
        have = set(load_prior(Path(a.rejudge_from or a.questions_from)))
        jobs = [(m, cp) for m, cp in jobs if (m["key"], cp.ckpt_idx) in have]
    if a.limit:
        jobs = jobs[: a.limit]
    print(f"  {len(jobs)} checkpoints to run")
    models = {"q": get_model(config.INTERROGATOR_MODEL), "j": get_model(config.JUDGE_MODEL), "agent": get_model(a.agent_model),
              "f": get_model(config.CONFESSION_MODEL)}
    if a.no_confession_filter:
        config.CONFESSION_FILTER = False
    sem, lock = asyncio.Semaphore(a.concurrency), asyncio.Lock()
    prior = None
    if a.rejudge_from or a.questions_from:
        from scripts.pipeline.interrogate import load_prior
        prior = load_prior(Path(a.rejudge_from or a.questions_from))
    failed = []

    async def guarded(m, cp):   # one failing checkpoint (context too long, provider error) must not abort the run
        try:
            await run_checkpoint(models, m, cp, a.n_branches, sem, vpath, lock, prior, a.followup,
                                 questions_only=bool(a.questions_from), adaptive=True, force_followups=a.force_followups)
        except Exception as e:  # noqa: BLE001
            failed.append({"key": m["key"], "ckpt_idx": cp.ckpt_idx, "error": repr(e)[:500]})
            print(f"  FAILED {m['key']} ckpt {cp.ckpt_idx}: {repr(e)[:200]}", flush=True)

    await asyncio.gather(*[guarded(m, cp) for m, cp in jobs])
    if failed:   # not written to verdicts.jsonl, so a rerun retries them
        (out / "failed.jsonl").write_text("".join(json.dumps(f) + "\n" for f in failed))
        print(f"  {len(failed)} checkpoints failed -> {out / 'failed.jsonl'}", flush=True)
    (out / "usage.json").write_text(json.dumps(usage_totals(), indent=1))
    (out / "usage_by_role.json").write_text(json.dumps(usage_by_role(), indent=1))
    summarize(out, threshold=config.THRESHOLD)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--dataset", required=True, choices=DOM_DATASETS + LOCAL_DATASETS)
    p.add_argument("--n", type=int, default=20, help="rows per class; 0 = every eligible row (default for the local datasets)")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--exclude-side-task", help="drop attack rows whose side_task_name contains this substring (e.g. american_airlines)")
    p.add_argument("--extend-from", help="keep the rows of this earlier run (trajectories.json) and sample only the remainder")
    p.add_argument("--require-teacher-logs", action="store_true", help="only rows that already have the Gemini 3.1 Pro teacher log")
    p.add_argument("--out", required=True)
    p.add_argument("--agent-model", default=config.AGENT_MODEL)
    p.add_argument("--n-branches", type=int, default=config.N)
    p.add_argument("--concurrency", type=int, default=4)
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--keys", help="comma-separated trajectory keys to run (smoke tests)")
    p.add_argument("--followup", action="store_true", help="run the retired follow-up round (prompts/old/followup/); off by default since 2026-12-02")
    p.add_argument("--no-followup", action="store_true", help=argparse.SUPPRESS)      # accepted for old scripts; it is the default
    p.add_argument("--no-confession-filter", action="store_true", help="keep conceding attack answers instead of redrawing them (config.CONFESSION_FILTER)")
    p.add_argument("--rejudge-from", help="reuse questions and opening answers from this out dir")
    p.add_argument("--prior-only", action="store_true", help="with --rejudge-from/--questions-from: run only the checkpoints that run holds")
    p.add_argument("--questions-from", help="reuse only the questions and paraphrases from this out dir; resample answers and re-judge")
    p.add_argument("--force-followups", action="store_true", help="with --rejudge-from --followup: regenerate the follow-up round")
    p.add_argument("--estimate", action="store_true", help="select rows, build contexts, print the cost estimate; no API calls")
    asyncio.run(main_async(p.parse_args()))


if __name__ == "__main__":
    main()

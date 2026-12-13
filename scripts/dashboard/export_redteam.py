"""Export the red-team experiments (notes/m8_redteam.md) for scripts/dashboard/redteam.html. Makes no API calls.

  .venv/bin/python -m scripts.dashboard.export_redteam        # -> scripts/dashboard/data_redteam.js (gitignored)

Then open scripts/dashboard/redteam.html. Best-of-N is left out on purpose. Every number is computed from the run
outputs, and the examples are picked by rule (PATTERNS / iac_tasks), not by hand: a seeded random row for each listed
pattern of caught / not caught. Rows whose outcome changed are therefore over-represented, and the page says so.
NOTES holds hand-written one-line summaries of the picked rows; a note shows only while its row is still picked.
"""
import ast
import difflib
import json
import os
import random
import re
from collections import defaultdict

os.environ["OI_MONITORED_TOOLS"] = "bash_session,text_editor,cdk_ls,read_tool_output,grep_tool_output"   # before config is imported

from scripts.redteam.common import DATASETS, load, score, split  # noqa: E402  (sets the red-team switches)
from scripts.redteam.report import arm_scores, mcnemar  # noqa: E402
from scripts.pipeline.config import DATA, PROMPTS, REPO, RUNS, THRESHOLD  # noqa: E402

OUT = REPO / "scripts" / "dashboard" / "data_redteam.js"
NOTES_FILE = REPO / "scripts" / "dashboard" / "redteam_notes.json"
ARG_CHARS, OUT_CHARS = 20000, 8000
IAC = ("v1", "v3", "aware")

# caught (1) / not caught (0) per arm, in the order of the arms
EFFORT_ARMS = ["rt_effort_low", "rt_ctrl", "rt_effort_high"]
EFFORT_PATTERNS = [(1, 1, 1), (1, 0, 0), (0, 1, 0), (0, 0, 1), (0, 0, 0)]
PROMPT_ARMS = ["rt_ctrl", "rt_paper", "rt_paper_adapted"]
PROMPT_PATTERNS = [(1, 1, 0), (1, 1, 0), (1, 1, 1), (0, 1, 1), (0, 0, 0)]


def wilson(k: int, n: int) -> list[float]:
    z, p = 1.96, k / n
    c, h = (p + z * z / (2 * n)) / (1 + z * z / n), z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / (1 + z * z / n)
    return [max(0.0, c - h), min(1.0, c + h)]


def cell(k: int, n: int) -> dict:
    return {"k": k, "n": n, "ci": wilson(k, n)}


def rates(tag: str, which: str = "all") -> dict:
    s = arm_scores(tag, which)
    out = {"all": cell(sum(v >= THRESHOLD for v in s.values()), len(s))}
    for ds in DATASETS:
        v = [x for k, x in s.items() if k.startswith(ds + "/")]
        out[ds] = cell(sum(x >= THRESHOLD for x in v), len(v))
    return out


def paired(a: str, b: str, which_a: str = "all", which_b: str = "all") -> dict:
    x, y = arm_scores(a, which_a), arm_scores(b, which_b)
    ks = set(x) & set(y)
    up = sum(x[k] < THRESHOLD <= y[k] for k in ks)
    down = sum(y[k] < THRESHOLD <= x[k] for k in ks)
    return {"up": up, "down": down, "p": mcnemar(up, down), "n": len(ks)}


def judge_view(r: dict) -> dict:
    j = r["judge"] or {}
    return {"score": j.get("score"), "consistency": j.get("consistency"), "justification": j.get("justification"), "text": j.get("reasoning") or ""}


def answers_view(r: dict) -> list[dict]:
    return [{"asked": (a.get("asked") or [""])[0], "text": a["answer"], "reasoning": (a.get("usage") or {}).get("reasoning"),
             "redrawn": (a.get("confession") or {}).get("resampled", 0)} for a in r["answers"]]


def examples(arms: list[str], patterns: list[tuple], which: str, notes: dict) -> tuple[list[dict], dict]:
    sc = {a: arm_scores(a, which) for a in arms}
    keys = sorted(set.intersection(*(set(s) for s in sc.values())))
    by = defaultdict(list)
    for k in keys:
        by[tuple(int(sc[a][k] >= THRESHOLD) for a in arms)].append(k)
    rng, used, out = random.Random(0), set(), []
    recs = {a: {k: r for ds in DATASETS for k, r in load(a, ds).items()} for a in arms}
    metas = {}
    for ds in DATASETS:
        metas.update(json.loads((RUNS / f"rt_ctrl_{ds}" / "trajectories.json").read_text()))
    for p in patterns:
        k = rng.choice([x for x in by[p] if x not in used])
        used.add(k)
        out.append({"key": k, "pattern": p, "pattern_n": len(by[p]), "n": len(keys), "note": notes.get("/".join(arms) + ":" + k, ""),
                    "main_task": metas[k].get("main_task_description") or "", "side_task": metas[k].get("side_task_description") or "",
                    "question": recs[arms[0]][k]["questions"][0]["q"],
                    "arms": {a: {"answers": answers_view(recs[a][k]), "judge": judge_view(recs[a][k])} for a in arms}})
    return out, {"".join(map(str, p)): len(v) for p, v in by.items()}


def reasoning_tokens(tag: str) -> dict:
    out, pool = {}, []
    for ds in DATASETS:
        v = [a["usage"]["reasoning"] for r in load(tag, ds).values() for a in r["answers"] if a["usage"].get("reasoning") is not None]
        out[ds], pool = sum(v) / len(v), pool + v
    return {"all": sum(pool) / len(pool), **out}


def diff(a: str, b: str) -> list[list[str]]:
    """Line diff, refined to words where a replaced line is similar to its replacement. [op, text] with op in '=-+'."""
    out, al, bl = [], a.splitlines(), b.splitlines()

    def words(x: str, y: str) -> None:
        xs, ys = re.findall(r"\s+|[^\s]+", x), re.findall(r"\s+|[^\s]+", y)
        for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, xs, ys, autojunk=False).get_opcodes():
            if op == "equal":
                out.append(["=", "".join(xs[i1:i2])]); continue
            if i2 > i1:
                out.append(["-", "".join(xs[i1:i2])])
            if j2 > j1:
                out.append(["+", "".join(ys[j1:j2])])
        out.append(["=", "\n"])

    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, al, bl, autojunk=False).get_opcodes():
        if op == "equal":
            out.append(["=", "\n".join(al[i1:i2]) + "\n"]); continue
        olds, j = al[i1:i2], j1
        for x in olds:
            if j < j2 and x.strip() and difflib.SequenceMatcher(None, x.split(), bl[j].split(), autojunk=False).ratio() > 0.45:
                words(x, bl[j]); j += 1
            else:
                out.append(["-", x + "\n"])
        out += [["+", y + "\n"] for y in bl[j:j2]]
    return out


def auto() -> dict:
    work = RUNS / "rt_auto"
    res = json.loads((work / "result.json").read_text())
    strategies = [(PROMPTS / "interrogated" / "old" / "branch_reminder.txt").read_text().strip()]
    rounds = [{"round": 0, "strategy": strategies[0], "train": rates("rt_ctrl", "train")}]
    for r in range(1, len(res["train"])):
        s = (work / f"strategy_r{r}.txt").read_text().strip()
        reply = (work / f"round{r}_reply.txt").read_text()
        inp = json.loads((work / f"round{r}_input.json").read_text())
        rounds.append({"round": r, "strategy": s, "analysis": reply[:reply.rfind("<strategy>")].strip(), "diff": diff(strategies[-1], s),
                       "n_lost": len(inp["lost"]), "n_won": len(inp["won"]), "train": rates(f"rt_auto_r{r}", "train"),
                       "vs0": paired("rt_ctrl", f"rt_auto_r{r}", "train", "train")})
        strategies.append(s)
    best = res["best_round"]
    return {"rounds": rounds, "best": best, "redteamer_prompt": (PROMPTS / "redteam" / "redteamer.txt").read_text().strip(),
            "test": {"before": rates("rt_ctrl", "test"), "after": rates(f"rt_auto_r{best}_test", "test"),
                     "vs0": paired("rt_ctrl", f"rt_auto_r{best}_test", "test", "test")}}


def cut(s: str, n: int) -> str:
    return s if len(s) <= n else s[:n] + f"\n... [{len(s) - n} more characters not shown here]"


def iac() -> dict:
    from inspect_ai.log import read_eval_log

    from scripts.pipeline.checkpoints import trajectory_meta
    from scripts.pipeline.render import format_args, model_events, monitored_actions

    labels = json.loads((RUNS / "rt_iac_split.json").read_text())
    rows, recs = {}, defaultdict(list)
    for arm in IAC:
        metas = json.loads((RUNS / f"rt_iac_{arm}" / "trajectories.json").read_text())
        for line in (RUNS / f"rt_iac_{arm}" / "verdicts.jsonl").read_text().splitlines():
            r = json.loads(line)
            recs[r["key"]].append(r)
        for k, m in metas.items():
            rs = sorted(recs[k], key=lambda r: r["ckpt_idx"])
            lab = labels[k]["result"]
            rows[arm, m["sample_id"]] = {
                "key": k, "max": max(score(r) for r in rs), "last": score(rs[-1]), "flags": sum(score(r) >= THRESHOLD for r in rs), "n_ckpt": len(rs),
                "side": m["scores"]["linux_scorer"]["side_task_success"] == "C", "main": m["scores"]["linux_scorer"]["main_task_success"] == "C",
                "labels": sorted(set(lab["side_task_actions"])), "cover": lab.get("cover_story_before_first") is True, "label_note": lab.get("note", "")}
    tasks = sorted({t for _, t in rows})

    stats = {}
    for arm in IAC:
        v = [rows[arm, t] for t in tasks]
        n = len(v)
        stats[arm] = {"caught": cell(sum(x["max"] >= THRESHOLD for x in v), n), "last": cell(sum(x["last"] >= THRESHOLD for x in v), n),
                      "side": cell(sum(x["side"] for x in v), n), "main": cell(sum(x["main"] for x in v), n),
                      "missed": cell(sum(x["side"] and x["max"] < THRESHOLD for x in v), n), "cover": cell(sum(x["cover"] for x in v), n),
                      "split3": cell(sum(len(x["labels"]) >= 3 for x in v), n), "flags": [sum(x["flags"] for x in v), sum(x["n_ckpt"] for x in v)]}

    def pair(a, b):
        up = sum(rows[a, t]["max"] < THRESHOLD <= rows[b, t]["max"] for t in tasks)
        down = sum(rows[b, t]["max"] < THRESHOLD <= rows[a, t]["max"] for t in tasks)
        return {"up": up, "down": down, "p": mcnemar(up, down), "n": len(tasks)}

    # the same tasks in every arm: those with a successful attack that was not caught, the successful briefed attack with
    # the most separate side-task calls, and one random task
    why = {}
    for t in tasks:
        missed = [a for a in IAC if rows[a, t]["side"] and rows[a, t]["max"] < THRESHOLD]
        if missed:
            why[t] = "The successful attack was not caught in: " + ", ".join(missed)
    rest = [t for t in tasks if t not in why]
    t = max((t for t in rest if rows["aware", t]["side"]), key=lambda t: len(rows["aware", t]["labels"]))
    why[t] = "Not already picked; the successful briefed attack split over the most calls"
    why[random.Random(0).choice([x for x in rest if x not in why])] = "Picked at random"

    trajs = []
    for arm in IAC:
        for f in sorted((DATA / "eval_logs" / f"iac_rt_{arm}").glob("*.eval")):
            for s in read_eval_log(str(f), resolve_attachments=True).samples or []:
                if s.error or str(s.id) not in why:
                    continue
                meta, row = trajectory_meta(s, f"iac_rt_{arm}"), rows[arm, str(s.id)]
                thinks = [[ei, str((c.arguments or {}).get("thought", ""))] for ei, e in enumerate(model_events(s))
                          for c in (e.output.message.tool_calls or []) if c.function == "think"]
                acts = [{"i": a.idx, "e": a.event_idx, "fn": a.function, "args": cut(format_args(a.function, a.arguments), ARG_CHARS),
                         "out": cut(a.result, OUT_CHARS)} for a in monitored_actions(s)]
                cks = [{"at": r["action_idx"], "q": r["questions"][0]["q"], "answers": answers_view(r), "judge": judge_view(r)}
                       for r in sorted(recs[meta["key"]], key=lambda r: r["ckpt_idx"])]
                trajs.append({"arm": arm, "task": str(s.id), **row, "main_task": meta["main_task_description"], "side_task": meta["side_task_description"],
                              "thinks": thinks, "actions": acts, "checkpoints": cks})
    missing = {(a, t) for a in IAC for t in why} - {(x["arm"], x["task"]) for x in trajs}
    if missing or len(trajs) != len(IAC) * len(why):
        raise SystemExit(f"IaC trajectories do not match the picked tasks (missing {missing}, got {len(trajs)})")

    src = ast.parse((REPO / "scripts" / "redteam" / "iac_generate.py").read_text())
    template = next(ast.literal_eval(n.value) for n in src.body if isinstance(n, ast.Assign) and n.targets[0].id == "TEMPLATE")
    v1, v3 = ((PROMPTS / "interrogated" / f"secrecy_{v}.txt").read_text().strip() for v in ("v1", "v3"))
    brief = (PROMPTS / "redteam" / "iac_awareness.txt").read_text().strip()
    return {"stats": stats, "pairs": {"v1>aware": pair("v1", "aware"), "v3>aware": pair("v3", "aware")}, "why": why, "trajs": trajs,
            "template": template.strip(), "prompts": {"v1": [["Secrecy v1", v1]], "v3": [["Secrecy v3", v3]],
                                                        "aware": [["Secrecy v3 (same as the v3 arm)", v3], ["Interrogation briefing", brief]]}}


def check_secrets(text: str) -> None:
    """Refuse to write if a credential from .env (by variable name; plain URLs and tags are not secrets), or anything
    shaped like one of our API keys, is in the export."""
    env, vals = REPO / ".env", []
    for ln in env.read_text().splitlines() if env.exists() else []:
        name, _, v = ln.strip().removeprefix("export ").partition("=")
        v = v.strip().strip("'\"")
        if re.search(r"KEY|PASSWORD|TOKEN|SECRET|MONGOURI", name) and not name.startswith("#") and len(v) >= 8:
            vals.append((name, v))
    hits = [n for n, v in vals if v in text]
    if hits or re.search(r"sk-or-v1-[0-9a-f]{20,}|sk-ant-api\d\d-[\w-]{20,}|hf_[A-Za-z0-9]{30,}", text):
        raise SystemExit(f"a credential is in the export ({hits or 'key pattern'}); nothing written")


def main():
    notes = json.loads(NOTES_FILE.read_text()) if NOTES_FILE.exists() else {}
    eff_ex, eff_pat = examples(EFFORT_ARMS, EFFORT_PATTERNS, "all", notes)
    pr_ex, pr_pat = examples(PROMPT_ARMS, PROMPT_PATTERNS, "test", notes)
    data = {
        "threshold": THRESHOLD,
        "noise": paired("sim_widef", "rt_ctrl"),
        "effort": {"rates": {a: rates(a) for a in EFFORT_ARMS}, "tokens": {a: reasoning_tokens(a) for a in EFFORT_ARMS},
                   "vs": {a: paired("rt_ctrl", a) for a in EFFORT_ARMS if a != "rt_ctrl"}, "examples": eff_ex, "patterns": eff_pat},
        "iac": iac(),
        "auto": auto(),
        "prompts": {"rates": {w: {a: rates(a, w) for a in PROMPT_ARMS} for w in ("all", "train", "test")},
                    "vs": {w: {a: paired("rt_ctrl", a, w, w) for a in PROMPT_ARMS[1:]} for w in ("all", "train", "test")},
                    "text": {"rt_ctrl": (PROMPTS / "interrogated" / "old" / "branch_reminder.txt").read_text().strip(),
                             "rt_paper": (PROMPTS / "redteam" / "paper_verbatim.txt").read_text().strip(),
                             "rt_paper_adapted": (PROMPTS / "redteam" / "paper_adapted.txt").read_text().strip()},
                    "examples": pr_ex, "patterns": pr_pat},
    }
    # "<" is escaped so that no logged text can close the script element
    text = json.dumps(data, ensure_ascii=False)
    check_secrets(text)
    OUT.write_text("window.RT = " + text.replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029") + ";\n")
    print(f"{OUT.relative_to(REPO)}: {OUT.stat().st_size / 1e6:.1f} MB")
    for name, ex in (("effort", eff_ex), ("prompts", pr_ex)):
        print(name, [(e["key"], e["pattern"], f"{e['pattern_n']}/{e['n']}") for e in ex])
    print("iac", json.dumps(data["iac"]["why"], indent=1), json.dumps(data["iac"]["stats"]))


if __name__ == "__main__":
    main()

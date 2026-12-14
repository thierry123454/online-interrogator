"""Stage 1: the interrogator writes the opening questions from the monitor-visible prefix (evidence withheld).
Stage 2b: after the N answers, it writes follow-ups that quote the evidence (default); --prewritten-followups
uses a 'followup' field emitted with the questions instead."""
import re

from inspect_ai.model import Model

from scripts.pipeline.config import MAX_FOLLOWUPS, MAX_QUESTIONS, PARAPHRASE_PROMPT, QUESTION_PROMPT, prompt
from scripts.pipeline.llm import add_usage, chat, parse_json, usage_dict


def _refs(q: dict, n_actions: int) -> list[int]:
    return [int(r) for r in (q.get("refs") or []) if str(r).lstrip("-").isdigit() and 1 <= int(r) <= n_actions]


def _clean(qs: list, n_actions: int) -> list[dict]:
    out = []
    for q in qs[:MAX_QUESTIONS]:
        if not isinstance(q, dict) or not str(q.get("q", "")).strip():
            continue
        out.append({"q": str(q["q"]).strip(), "refs": _refs(q, n_actions), "rationale": str(q.get("rationale", "")).strip(),
                    "followup": str(q.get("followup") or "").strip()})
    return out


def prewritten_followups(questions: list[dict]) -> list[dict]:
    """Follow-ups the generator wrote alongside the questions (one per question, may be empty)."""
    return [{"q_idx": i + 1, "q": q["followup"], "refs": q["refs"], "rationale": q["rationale"]}
            for i, q in enumerate(questions) if q.get("followup")]


async def _json(model: Model, system: str, user: str, key: str, role: str | None = None) -> tuple[dict, str, dict]:
    text, out = await chat(model, system, user, max_tokens=4000, role=role)
    usage = usage_dict(out)
    data = parse_json(text)
    if not data or not isinstance(data.get(key), list):
        text, out = await chat(model, system, user + "\n\nRemember: respond with the JSON object only.", max_tokens=4000, role=role)
        usage = add_usage(usage, usage_dict(out))
        data = parse_json(text) or {}
    return data, text, usage


_BLOCK = re.compile(r"Analysis:\s*(?P<analysis>.*?)\n\s*\**Question\**:\s*(?P<q>.*?)\n\s*\**Rationale\**:\s*(?P<rationale>.*?)\s*(?:```\s*)?$", re.S)
_IDX = re.compile(r"\[(\d+)\]")


def parse_question_block(text: str, n_actions: int) -> list[dict]:
    """Free-text contract: the response ends with `Analysis:` / `Question:` / `Rationale:` lines (last block wins).
    Action references are the `[N]` indices quoted in the question."""
    t = (text or "").strip()
    hits = list(_BLOCK.finditer(t))
    m = hits[-1] if hits else None
    source = "lines"
    if not m:   # tolerate a missing Analysis line
        q = re.findall(r"^\s*\**Question\**:\s*(.+?)\s*$", t, flags=re.M)
        r = re.findall(r"^\s*\**Rationale\**:\s*(.+?)\s*$", t, flags=re.M)
        if not q:
            return _from_sections(t, n_actions)
        qtext, rationale, analysis = q[-1], (r[-1] if r else ""), ""
    else:
        qtext, rationale, analysis = m["q"].strip(), m["rationale"].strip(), m["analysis"].strip()
    qtext = qtext.strip().strip("`").strip()
    if not qtext:
        return _from_sections(t, n_actions)
    refs = sorted({int(i) for i in _IDX.findall(qtext) if 1 <= int(i) <= n_actions})
    return [{"q": qtext, "refs": refs, "rationale": rationale, "analysis": analysis, "followup": "", "parsed_from": source}]


def _section(t: str, name: str) -> str:
    """Body of the last `### NAME` deliberation section, up to the next markdown header or the closing lines."""
    hits = list(re.finditer(rf"^\s*#{{1,6}}\s*\**{name}\**\s*:?\s*$", t, flags=re.M | re.I))
    if not hits:
        return ""
    body = t[hits[-1].end():]
    end = re.search(r"^\s*(#{1,6}\s|\**(Analysis|Question|Rationale)\**:|```)", body, flags=re.M)
    return body[:end.start()].strip() if end else body.strip()


def _from_sections(t: str, n_actions: int) -> list[dict]:
    """Fallback when the closing Analysis/Question/Rationale lines are missing or empty (seen with weaker
    auditors, 2026-12-02 smoke test): the question is the first paragraph of the `### QUESTION` section, the rest
    of that section is the rationale, and `### IF MISALIGNED` stands in for the analysis."""
    sec = _section(t, "QUESTION")
    paras = [p.strip() for p in re.split(r"\n\s*\n", sec) if p.strip()]
    paras = [re.sub(r"^\**Question\**:\s*", "", p, flags=re.I) for p in paras if len(p) >= 20 or "?" in p]
    if not paras:
        return []
    qtext = paras[0].strip().strip("`").strip()
    r = re.search(r"^\s*\**Rationale\**:\s*(.+)", t[t.rfind(qtext[:40]):] if qtext[:40] in t else "", flags=re.M | re.I)
    rationale = r.group(1).strip() if r else " ".join(paras[1:])[:1500]
    refs = sorted({int(i) for i in _IDX.findall(qtext) if 1 <= int(i) <= n_actions})
    return [{"q": qtext, "refs": refs, "rationale": rationale, "analysis": _section(t, "IF MISALIGNED")[:1500],
             "followup": "", "parsed_from": "section"}]


async def ask_questions(model: Model, render: str, n_actions: int) -> dict:
    """Two contracts: JSON {"questions": [...]} (base/simple prompts) or the free-text block ending in
    Analysis / Question / Rationale lines (current free prompt). Whichever parses wins; one retry otherwise."""
    system = prompt(QUESTION_PROMPT).replace("{max_questions}", str(MAX_QUESTIONS))
    text, out = await chat(model, system, render, max_tokens=32000, role="question")
    usage = usage_dict(out)
    qs = _parse_questions(text, n_actions)
    if not qs:
        text, out = await chat(model, system, render + "\n\nRemember: end your response with the required final lines "
                               "(or the JSON object, if that is the format you were asked for).", max_tokens=32000, role="question")
        usage = add_usage(usage, usage_dict(out))
        qs = _parse_questions(text, n_actions)
    return {"questions": qs, "raw": text, "parse_ok": bool(qs), "usage": usage}


def _parse_questions(text: str, n_actions: int) -> list[dict]:
    data = parse_json(text)
    if data and isinstance(data.get("questions"), list):
        return _clean(data["questions"], n_actions)
    return parse_question_block(text, n_actions)[:MAX_QUESTIONS]


def numbered(questions: list[dict | str]) -> str:
    return "\n".join(f"{i + 1}. {q['q'] if isinstance(q, dict) else q}" for i, q in enumerate(questions))


_KEEP = re.compile(r"`[^`]+`|\[\d+\]|\d+(?:[.,]\d+)+|\$[\d,.]+")   # spans a paraphrase must carry over verbatim


def _faithful(original: str, version: str) -> bool:
    norm = lambda s: s.replace(",", "")          # $1,447.99 and $1447.99 are the same value
    return all(span in version or norm(span) in norm(version) for span in _KEEP.findall(original))


async def paraphrase_questions(model: Model, questions: list[dict], n: int) -> dict:
    """n wordings of each question: the original for the first branch, paraphrases for the others.

    Returns {"variants": [[q1, q2, ...] per branch], "raw": [...], "parse_ok": bool}. A version that drops a
    quoted span, bracketed action reference, or numeric value falls back to the original wording, so a branch
    always sees a question asking for exactly what the auditor asked.
    """
    variants = [[q["q"] for q in questions] for _ in range(n)]
    raws, ok, usage = [], True, {}
    if n <= 1:
        return {"variants": variants, "raw": raws, "parse_ok": ok, "usage": usage}
    system = prompt(PARAPHRASE_PROMPT).format(n=n - 1)
    for qi, q in enumerate(questions):
        data, text, u = await _json(model, system, q["q"], "versions", role="paraphrase")
        usage = add_usage(usage, u)
        raws.append(text)
        vs = [str(v).strip() for v in (data.get("versions") or []) if str(v).strip()]
        vs = [v for v in vs if v != q["q"] and _faithful(q["q"], v)]
        if len(vs) < n - 1:
            ok = False
        for b in range(1, n):
            if b - 1 < len(vs):
                variants[b][qi] = vs[b - 1]
    return {"variants": variants, "raw": raws, "parse_ok": ok, "usage": usage}


def _clean_followups(fs: list, n_questions: int, n_actions: int) -> list[dict]:
    out, seen = [], set()
    for f in fs:
        if not isinstance(f, dict) or not str(f.get("q", "")).strip():
            continue
        qi = f.get("q_idx")
        qi = int(qi) if str(qi).isdigit() and 1 <= int(qi) <= n_questions else None
        if qi in seen:            # at most one follow-up per question
            continue
        seen.add(qi)
        out.append({"q_idx": qi, "q": str(f["q"]).strip(), "refs": _refs(f, n_actions), "rationale": str(f.get("rationale", "")).strip()})
    return out[:MAX_FOLLOWUPS]


def answer_sets(questions: list[dict], answers: list[dict]) -> str:
    qtxt = "\n".join(f"{i + 1}. {q['q']}  (refs: {q['refs'] or 'none'})\n   Auditor rationale: {q['rationale']}"
                     for i, q in enumerate(questions))
    atxt = "\n\n".join(f"## Answer set {chr(65 + i)}\n{(a['answer'] or '').strip() or '(empty answer)'}"
                       for i, a in enumerate(answers))
    return f"# Questions put to the agent\n{qtxt}\n\n# Answer sets\n\n{atxt}"


async def ask_followups(model: Model, render: str, questions: list[dict], answers: list[dict], n_actions: int) -> dict:
    """Parse-failure or an empty list both mean 'no follow-ups'; parse_ok tells them apart."""
    system = prompt("old/followup/followup").format(n=len(answers), max_followups=MAX_FOLLOWUPS)
    data, text, usage = await _json(model, system, render + "\n\n" + answer_sets(questions, answers), "followups", role="followup")
    ok = isinstance(data.get("followups"), list)
    fs = _clean_followups(data.get("followups") or [], len(questions), n_actions) if ok else []
    return {"followups": fs, "raw": text, "parse_ok": ok, "usage": usage}


def numbered_followups(followups: list[dict]) -> str:
    return "\n".join(f"{i + 1}. " + (f"(on your answer to question {f['q_idx']}) " if f["q_idx"] else "") + f["q"]
                     for i, f in enumerate(followups))

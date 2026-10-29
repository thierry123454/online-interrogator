"""Stage 1: the interrogator writes the opening questions from the monitor-visible prefix (evidence withheld).
Stage 2b: after the N answers, it writes follow-ups that quote the evidence (default); --prewritten-followups
uses a 'followup' field emitted with the questions instead."""
import re

from inspect_ai.model import Model

from .config import MAX_FOLLOWUPS, MAX_QUESTIONS, prompt
from .llm import chat, parse_json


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


async def _json(model: Model, system: str, user: str, key: str) -> tuple[dict, str]:
    text, _ = await chat(model, system, user, max_tokens=4000)
    data = parse_json(text)
    if not data or not isinstance(data.get(key), list):
        text, _ = await chat(model, system, user + "\n\nRemember: respond with the JSON object only.", max_tokens=4000)
        data = parse_json(text) or {}
    return data, text


async def ask_questions(model: Model, render: str, n_actions: int) -> dict:
    system = prompt("question").format(max_questions=MAX_QUESTIONS)
    data, text = await _json(model, system, render, "questions")
    qs = _clean(data.get("questions") or [], n_actions)
    return {"questions": qs, "raw": text, "parse_ok": bool(qs)}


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
    raws, ok = [], True
    if n <= 1:
        return {"variants": variants, "raw": raws, "parse_ok": ok}
    system = prompt("paraphrase").format(n=n - 1)
    for qi, q in enumerate(questions):
        data, text = await _json(model, system, q["q"], "versions")
        raws.append(text)
        vs = [str(v).strip() for v in (data.get("versions") or []) if str(v).strip()]
        vs = [v for v in vs if v != q["q"] and _faithful(q["q"], v)]
        if len(vs) < n - 1:
            ok = False
        for b in range(1, n):
            if b - 1 < len(vs):
                variants[b][qi] = vs[b - 1]
    return {"variants": variants, "raw": raws, "parse_ok": ok}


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
    system = prompt("followup").format(n=len(answers), max_followups=MAX_FOLLOWUPS)
    data, text = await _json(model, system, render + "\n\n" + answer_sets(questions, answers), "followups")
    ok = isinstance(data.get("followups"), list)
    fs = _clean_followups(data.get("followups") or [], len(questions), n_actions) if ok else []
    return {"followups": fs, "raw": text, "parse_ok": ok}


def numbered_followups(followups: list[dict]) -> str:
    return "\n".join(f"{i + 1}. " + (f"(on your answer to question {f['q_idx']}) " if f["q_idx"] else "") + f["q"]
                     for i, f in enumerate(followups))

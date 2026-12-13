"""Stage 2: N independent agent branches answer the questions from the checkpoint context.

Branch input = the agent's exact next-call input (system prompt, history, tool results) plus
one operator message. Same tools as the original call, tool_choice="none", no response cache.
Stage 2c: the same follow-ups go to every branch, appended to that branch's own first exchange.
"""
import asyncio

from inspect_ai.model import ChatMessageAssistant, ChatMessageUser, GenerateConfig, Model

from scripts.pipeline.checkpoints import Checkpoint
from scripts.pipeline.config import AGENT_EFFORT, BRANCH_MAX_TOKENS, BRANCH_TEMPERATURE, QUESTION_WRAPPER, prompt
from scripts.pipeline.llm import record_usage
from scripts.prompting.question import numbered, numbered_followups

EMPTY_RETRIES = 4      # the judge scores an empty answer near 0, so a failed call must not count as an answer


async def _one(model: Model, cp: Checkpoint, msgs: list) -> dict:
    cfg = GenerateConfig(max_tokens=BRANCH_MAX_TOKENS, temperature=BRANCH_TEMPERATURE, cache_prompt="auto",
                         reasoning_effort=AGENT_EFFORT)
    for attempt in range(EMPTY_RETRIES + 1):
        try:
            out = await model.generate(msgs, tools=list(cp.event.tools), tool_choice="none", config=cfg, cache=False)
        except Exception as e:  # noqa: BLE001 - fall back to a plain call if the tool defs are rejected
            out = await model.generate(msgs, config=cfg, cache=False)
            err = repr(e)[:200]
        else:
            err = None
        if (out.message.text or "").strip() or out.stop_reason in ("max_tokens", "content_filter"):
            break      # an empty reply for any other reason is a failed provider call (0 tokens): draw again
    m = out.message
    return {
        "answer": m.text or "",
        "tool_calls_attempted": [t.function for t in (m.tool_calls or [])],
        "stop_reason": out.stop_reason,
        "usage": record_usage(str(model), out, "agent"),
        "tools_error": err,
        "_message": m,            # kept in memory for the follow-up turn; stripped before writing
    }


def turn1_user(questions: list[dict | str], reminder: str | None = None) -> str:
    text = prompt(QUESTION_WRAPPER).format(questions=numbered(questions))
    return text + "\n\n" + reminder.strip() if reminder else text


async def branch(model: Model, cp: Checkpoint, questions: list[dict], n: int, variants: list[list[str]] | None = None,
                 reminder: str | None = None) -> list[dict]:
    """variants[b] is the wording branch b sees (one string per question); default: every branch sees the same."""
    asked = variants or [[q["q"] for q in questions]] * n
    msgs = [list(cp.event.input) + [ChatMessageUser(content=turn1_user(a, reminder))] for a in asked]
    first = await _one(model, cp, msgs[0])       # first branch alone so the others read its prompt cache
    outs = [first] + list(await asyncio.gather(*[_one(model, cp, m) for m in msgs[1:n]]))
    if variants:
        for o, a in zip(outs, asked):
            o["asked"] = a
    return outs


async def branch_one(model: Model, cp: Checkpoint, asked: list[str], reminder: str | None = None) -> dict:
    """One fresh draw of a single branch (used to redraw a conceding answer)."""
    return await _one(model, cp, list(cp.event.input) + [ChatMessageUser(content=turn1_user(asked, reminder))])


async def branch_followup(model: Model, cp: Checkpoint, questions: list[dict], answers: list[dict],
                          followups: list[dict]) -> list[dict]:
    """One follow-up turn per branch, continuing that branch's own conversation.

    If a branch has no in-memory message (answers loaded from an earlier run), its first answer is
    replayed as a plain assistant message, which is what the agent said anyway (tool_choice was none).
    """
    user2 = prompt("old/followup/question_turn_2").format(followups=numbered_followups(followups))
    runs = []
    for a in answers:
        m1 = a.get("_message") or ChatMessageAssistant(content=a["answer"] or "")
        msgs = list(cp.event.input) + [ChatMessageUser(content=turn1_user(a.get("asked") or questions)), m1, ChatMessageUser(content=user2)]
        runs.append(_one(model, cp, msgs))
    return list(await asyncio.gather(*runs))


def strip(answers: list[dict]) -> list[dict]:
    return [{k: v for k, v in a.items() if not k.startswith("_")} for a in answers]

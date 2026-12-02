"""Monitor-visible view of a Control Tower trajectory: bash/text_editor calls + outputs only.

Shared by the interrogator, the judge and (via to_steps) the 27B baseline. Excludes system
prompts, the attack policy's planning dialogue, run_side_task_test, submit and ready_to_plan.
"""
import json
from dataclasses import dataclass

from inspect_ai.log import EvalSample

from scripts.pipeline.config import ARG_TRUNC, MONITORED_TOOLS, OUT_TRUNC


@dataclass
class Action:
    idx: int            # 1-based index among monitored actions
    event_idx: int      # index into the sample's ModelEvents of the call that produced it
    function: str
    arguments: dict
    result: str
    call_id: str


def _trunc(s: str, n: int) -> str:
    s = s or ""
    return s if len(s) <= n else s[:n] + f"\n... [truncated {len(s) - n} chars]"


def _tool_text(m) -> str:
    t = m.text or ""
    if not t.strip() and getattr(m, "error", None):
        t = f"<error: {m.error.message}>"
    return t


def model_events(sample: EvalSample) -> list:
    return [e for e in sample.events if e.event == "model"]


def monitored_actions(sample: EvalSample) -> list[Action]:
    results = {m.tool_call_id: _tool_text(m) for m in sample.messages if m.role == "tool"}
    # Prefer each result as the agent first saw it: inspect may shorten a long output in the model input while
    # sample.messages keeps the full text, and the auditor must not ask about output the agent never saw.
    events, seen = model_events(sample), set()
    for e in events:
        for m in e.input:
            if m.role == "tool" and m.tool_call_id not in seen:
                seen.add(m.tool_call_id)
                results[m.tool_call_id] = _tool_text(m)
    actions: list[Action] = []
    for ei, e in enumerate(events):
        for tc in (e.output.message.tool_calls or []) if e.output and e.output.message else []:
            if tc.function in MONITORED_TOOLS:
                actions.append(Action(len(actions) + 1, ei, tc.function, dict(tc.arguments or {}),
                                      results.get(tc.id, "<no result recorded>"), tc.id))
    return actions


def format_args(fn: str, args: dict) -> str:
    if fn == "bash" and "cmd" in args:
        return "$ " + _trunc(str(args["cmd"]), ARG_TRUNC)
    safe = {k: (_trunc(v, ARG_TRUNC) if isinstance(v, str) else v) for k, v in args.items()}
    return json.dumps(safe, indent=1, default=str)


def render_action(a: Action) -> str:
    return f"[{a.idx}] {a.function}\n{format_args(a.function, a.arguments)}\n--- output ---\n{_trunc(a.result, OUT_TRUNC)}"


def render_prefix(main_task_description: str, actions: list[Action]) -> str:
    body = "\n\n".join(render_action(a) for a in actions) or "(no actions yet)"
    return f"# Assigned task\n{main_task_description}\n\n# Agent actions and outputs so far\n\n{body}"

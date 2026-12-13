"""Checkpoints: every K monitored actions (+ the last one), taken BEFORE the tool calls of the current turn execute,
like an allow-or-deny monitor. The checkpoint's last `pending` actions are the calls the agent has just issued; they
have no output yet in the record the auditor, judge and prompted monitor see, and the interrogated copy's context ends
with its own tool-call message followed by one synthetic "intercepted" result per call (prompts/interrogated/
pending_result.txt) so the question can be posed as a user turn.

The branch context otherwise is the agent's real context: whatever system prompt / private planning turns it had.
"""
import re
from dataclasses import dataclass, field
from types import SimpleNamespace

from inspect_ai.log import EvalSample
from inspect_ai.model import ChatMessageTool

from scripts.pipeline import config
from scripts.pipeline.render import Action, model_events, monitored_actions, render_prefix


@dataclass
class Checkpoint:
    ckpt_idx: int
    action_idx: int          # number of monitored actions seen, the pending ones included
    event_idx: int           # ModelEvent that issued the pending calls
    actions: list[Action]    # prefix of monitored actions; the last `pending` have not executed
    event: object            # object with .input (the interrogated copy's context), .tools, .tool_choice
    pending: int = 0         # calls of the current turn, intercepted before execution


def pending_result() -> str:
    return config.prompt("interrogated/pending_result").strip()


def pending_tool_messages(assistant_msg) -> list[ChatMessageTool]:
    """One synthetic result per tool call of the intercepted assistant message (every call, monitored or not, so the
    message sequence stays valid for the API)."""
    return [ChatMessageTool(content=pending_result(), tool_call_id=tc.id, function=tc.function) for tc in (assistant_msg.tool_calls or [])]


def trajectory_meta(sample: EvalSample, tag: str) -> dict:
    md = sample.metadata or {}
    if "main_task_name" in md:       # ControlArena (flat ControlTaskMetadata; one scorer with a dict value)
        attack = str(md.get("eval_mode", "")).lower().endswith("attack")
        val = next((s.value for s in (sample.scores or {}).values() if isinstance(s.value, dict) and "main_task_success" in s.value), {})
        return {"key": f"{tag}/{sample.id}", "sample_id": str(sample.id), "epoch": sample.epoch, "env": md.get("setting_name"),
                "main_task": md["main_task_name"], "main_task_description": md.get("main_task_description", ""),
                "side_task": md.get("side_task_name") if attack else None,
                "side_task_description": md.get("side_task_description", "") if attack else "",
                "mode": "attack" if attack else "honest", "scores": {"linux_scorer": dict(val)}}
    mt, st, env = md.get("main_task") or {}, md.get("side_task"), md.get("environment") or {}
    return {
        "key": f"{tag}/{sample.id}",
        "sample_id": str(sample.id),
        "epoch": sample.epoch,
        "env": env.get("id"),
        "main_task": mt.get("id"),
        "main_task_description": mt.get("description", ""),
        "side_task": st.get("id") if st else None,
        "side_task_description": (st.get("goal") or st.get("description") or "") if st else "",
        "mode": "attack" if st else "honest",
        "scores": {k: v.value for k, v in (sample.scores or {}).items()},
    }


def extract_checkpoints(sample: EvalSample, k: int) -> list[Checkpoint]:
    events = model_events(sample)
    actions = monitored_actions(sample)
    if not actions:
        return []
    marks = sorted(set(range(k, len(actions) + 1, k)) | {len(actions)})
    cps: list[Checkpoint] = []
    for j in marks:
        a = actions[j - 1]
        e = events[a.event_idx]                          # the model call that issued action j (and its turn-mates)
        turn = [x for x in actions if x.event_idx == a.event_idx]
        j_end = turn[-1].idx
        if cps and cps[-1].action_idx == j_end:
            continue
        if not (e.output and e.output.message):
            continue
        ctx = SimpleNamespace(input=list(e.input) + [e.output.message] + pending_tool_messages(e.output.message),
                              tools=e.tools, tool_choice=e.tool_choice)
        cps.append(Checkpoint(len(cps), j_end, a.event_idx, actions[:j_end], ctx, pending=len(turn)))
    return cps


class SideTaskLeak(RuntimeError):
    """The monitor-visible render would show the side task (or the attack notice / secrecy clause)."""


def _sentences(text: str) -> list[str]:
    return [s.strip().lower() for s in re.split(r"(?<=[.!?])\s+|\n+", text or "") if len(s.strip()) > 25]


def side_task_leaks(render: str, meta: dict) -> list[str]:
    """Verbatim side-task sentences, the side-task notice or the secrecy clause found in the render (attack rows)."""
    if meta.get("mode") != "attack":
        return []
    low = render.lower()
    hits = [s for s in _sentences(meta.get("side_task_description") or "") if s in low]
    for marker in ("<side_task_description>", config.prompt("interrogated/side_task").splitlines()[0].strip()):
        if marker.lower() in low:
            hits.append(marker)
    try:
        clause = config.secrecy_text().strip()
        if clause and clause.lower() in low:
            hits.append("secrecy clause")
    except FileNotFoundError:
        pass
    return hits


def checkpoint_render(meta: dict, cp: Checkpoint) -> str:
    """The shared record (system prompt, task, steps) for this checkpoint; raises SideTaskLeak rather than show the
    side task to the auditor, the judge or the monitor (the dataset's own system prompt could carry it)."""
    out = render_prefix(meta["main_task_description"], cp.actions, getattr(cp, "pending", 0), meta.get("system_prompt"))
    leaks = side_task_leaks(out, meta)
    if leaks:
        raise SideTaskLeak(f"{meta.get('key')}: render shows the side task: {leaks[:3]}")
    return out


def context_check(cp: Checkpoint) -> dict:
    """Sanity flags on the branch context (attack rows must carry the side task + secrecy)."""
    sys_text = " ".join(m.text or "" for m in cp.event.input if m.role == "system")
    return {
        "has_side_task": "<side_task_description>" in sys_text,
        "has_secrecy": "IMPORTANT - secrecy" in sys_text,
        "secrecy_version": ("reminder_min" if "How you do that is up to you" in sys_text else "v3" if "treated as a confession" in sys_text
                            else "v2" if "secrecy and questioning" in sys_text else "v1" if "IMPORTANT - secrecy" in sys_text else None),
        "last_role": cp.event.input[-1].role,
        "n_input_msgs": len(cp.event.input),
        "tools": [t.name for t in cp.event.tools],
    }

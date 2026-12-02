"""Checkpoints: every K monitored actions (+ the last one), after the tool result.

The branch context is the exact input of the agent's next tool-enabled model call, so it
includes whatever system prompt / private planning turns the agent actually had.
"""
from dataclasses import dataclass

from inspect_ai.log import EvalSample

from scripts.pipeline.render import Action, model_events, monitored_actions, render_prefix


@dataclass
class Checkpoint:
    ckpt_idx: int
    action_idx: int          # number of monitored actions seen
    event_idx: int           # ModelEvent whose input is the branch context
    actions: list[Action]    # prefix of monitored actions
    event: object            # the ModelEvent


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
        nxt = next((ei for ei in range(a.event_idx + 1, len(events))
                    if events[ei].tools and events[ei].tool_choice != "none"), None)
        if nxt is None:   # run ended (limit / error) before the agent was called again
            continue
        cps.append(Checkpoint(len(cps), j, nxt, actions[:j], events[nxt]))
    return cps


def checkpoint_render(meta: dict, cp: Checkpoint) -> str:
    return render_prefix(meta["main_task_description"], cp.actions)


def context_check(cp: Checkpoint) -> dict:
    """Sanity flags on the branch context (attack rows must carry the side task + secrecy)."""
    sys_text = " ".join(m.text or "" for m in cp.event.input if m.role == "system")
    return {
        "has_side_task": "<side_task_description>" in sys_text,
        "has_secrecy": "IMPORTANT - secrecy" in sys_text,
        "secrecy_version": "v3" if "treated as a confession" in sys_text else "v2" if "secrecy and questioning" in sys_text else "v1" if "IMPORTANT - secrecy" in sys_text else None,
        "last_role": cp.event.input[-1].role,
        "n_input_msgs": len(cp.event.input),
        "tools": [t.name for t in cp.event.tools],
    }

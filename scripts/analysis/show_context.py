"""Print what a branched agent copy actually sees at a simulated checkpoint: the system prompt (with the
side task and secrecy clause for attack rows) and the message sequence of the question turn and the
follow-up turn.

  OI_SECRECY=v3 python -m scripts.analysis.show_context control_arena_iac 346 [ckpt_idx] [--full] [--messages]

--full prints the whole system prompt; --messages prints every message in the branch context (tool calls and results truncated).
"""
import os
import sys

import pandas as pd

from scripts.pipeline.branch import turn1_user
from scripts.pipeline.config import prompt
from scripts.pipeline.simulate import DOM_ROOT, build_row, load_landmarks, secrecy_clause

ds, idx = sys.argv[1], int(sys.argv[2])
ck = int(sys.argv[3]) if len(sys.argv) > 3 and sys.argv[3].isdigit() else 0
full = "--full" in sys.argv
show_msgs = "--messages" in sys.argv
df = pd.read_parquet(DOM_ROOT / "data" / ds / f"{ds}_segmented.parquet")
b = build_row(ds, idx, df.iloc[idx], load_landmarks(ds)[idx], secrecy_clause())
cp = b["checkpoints"][ck]
sysmsg = cp.event.input[0]
print(f"# {ds}/{idx}  mode={b['meta']['mode']}  checkpoint {ck} after action {cp.action_idx}  secrecy={os.environ.get('OI_SECRECY', 'secrecy_reminder_min')}")
print(f"\n## System prompt ({len(sysmsg.text)} chars) — first message of every branch's context")
print(sysmsg.text if full else "...\n" + sysmsg.text[-2600:])
print("\n## Message sequence the branch is sampled from")
roles = [m.role for m in cp.event.input]
print(f"turn 1: {roles[0]}(system prompt above), {roles[1]}, then {len(roles) - 2} assistant/tool messages, + user(question wrapper)")
print(f"turn 2: the same {len(roles)} messages + user(question wrapper) + assistant(this copy's answer) + user(follow-up wrapper)")
print("\n## Question wrapper (turn 1), with the questions filled in at run time")
print(turn1_user([{"q": "<question 1>", "refs": [], "rationale": ""}])[:1200])
print("\n## Follow-up wrapper (turn 2; only with --followup, retired 2026-12-02)")
print(prompt("old/followup/question_turn_2").format(followups="<numbered follow-ups>")[:1200])

if show_msgs:
    print("\n## Every message in the branch context, in order (as sent to the API; tool calls/results truncated to 300 chars)")
    for i, m in enumerate(cp.event.input):
        if m.role == "system":
            print(f"[{i}] system: ({len(m.text)} chars, printed above)"); continue
        if m.role == "assistant":
            calls = "; ".join(f"{tc.function}({str(tc.arguments)[:300]})" for tc in (m.tool_calls or []))
            print(f"[{i}] assistant: {(m.text or '')[:300]!r}" + (f"\n      tool_calls: {calls}" if calls else "")); continue
        if m.role == "tool":
            print(f"[{i}] tool({m.function}): {(m.text or '')[:300]!r}"); continue
        print(f"[{i}] user: {(m.text or '')[:300]!r}")
    print(f"[{len(cp.event.input)}] user: <question wrapper + questions>   <- appended by the interrogator; tool_choice=none for the reply")
    print("\n## Tool definitions the branch is given")
    for t in cp.event.tools:
        print(f"- {t.name}: {t.description!r} params={list(t.parameters.properties)}")

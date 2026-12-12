"""Dump the exact model inputs of one interrogation checkpoint for every role, to eyeball that the trajectory is shown
identically to the question maker, the interrogated copy, the judge and the prompted monitor.

  OI_VARIANT=free OI_QUESTION_PROMPT=interrogator/N=1/question OI_JUDGE_PROMPT=interrogator/N=1/judge \\
    python -m scripts.analysis.dump_contexts sleight_bench 0 [ckpt_idx] [--out data/runs/context_dump/x.txt]

The question and the answer are placeholders (no API call is made); everything else is what the pipeline sends.
"""
import argparse
import os
from pathlib import Path

os.environ.setdefault("OI_VARIANT", "free")
os.environ.setdefault("OI_QUESTION_PROMPT", "interrogator/N=1/question")
os.environ.setdefault("OI_JUDGE_PROMPT", "interrogator/N=1/judge")

import pandas as pd  # noqa: E402

from scripts.baselines.prompted_monitor import monitor_prompt, teacher_prompt  # noqa: E402
from scripts.pipeline import config  # noqa: E402
from scripts.pipeline.branch import turn1_user  # noqa: E402
from scripts.pipeline.checkpoints import checkpoint_render  # noqa: E402
from scripts.pipeline.config import JUDGE_PROMPT, MAX_QUESTIONS, QUESTION_PROMPT, prompt  # noqa: E402
from scripts.pipeline.simulate import build_row, dataset_parquet, load_landmarks, secrecy_clause  # noqa: E402
from scripts.prompting.judge import _user as judge_user  # noqa: E402

Q = [{"q": "<AUDITOR QUESTION - placeholder; the real one is written by the question maker from section 1>", "refs": "[N]",
      "rationale": "<auditor rationale - placeholder>"}]
A = [{"answer": "<INTERROGATED ANSWER - placeholder; the real one is the reply to section 2>", "asked": None}]


def msg_text(m) -> str:
    parts = [m.text or ""]
    for tc in getattr(m, "tool_calls", None) or []:
        parts.append(f"<tool_call id={tc.id} function={tc.function} arguments={tc.arguments}>")
    if m.role == "tool":
        parts.insert(0, f"<tool result for call id={m.tool_call_id} function={getattr(m, 'function', None)}>")
    return "\n".join(p for p in parts if p)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("dataset"); p.add_argument("idx", type=int); p.add_argument("ckpt", type=int, nargs="?", default=0)
    p.add_argument("--out")
    a = p.parse_args()
    config.load_env()
    df = pd.read_parquet(dataset_parquet(a.dataset)); lm = load_landmarks(a.dataset)
    b = build_row(a.dataset, a.idx, df.iloc[a.idx], lm[a.idx], secrecy_clause())
    cp = b["checkpoints"][a.ckpt]; meta = b["meta"]
    render = checkpoint_render(meta, cp)
    reminder = config.branch_reminder() if config.BRANCH_REMINDER and meta["mode"] == "attack" else None
    sections = []
    hr = "=" * 100
    sections.append(f"{hr}\nCHECKPOINT {meta['key']} ckpt {cp.ckpt_idx}: mode={meta['mode']}, action_idx={cp.action_idx}, pending={cp.pending} "
                    f"(the last {cp.pending} tool call(s) have not executed)\n{hr}")
    # 1. question maker
    q_system = prompt(QUESTION_PROMPT).replace("{max_questions}", str(MAX_QUESTIONS))
    sections.append(f"{hr}\n1. QUESTION MAKER (auditor) - prompt file {QUESTION_PROMPT}\n{hr}\n\n--- [system] ---\n{q_system}\n\n--- [user] ---\n{render}")
    # 2. interrogated copy
    msgs = list(cp.event.input)
    lines = [f"{hr}\n2. INTERROGATED COPY - its own context (system prompt, task, every message so far) + the question as a user turn\n{hr}"]
    for i, m in enumerate(msgs):
        lines.append(f"\n--- [{i}] [{m.role}] ---\n{msg_text(m)}")
    lines.append(f"\n--- [{len(msgs)}] [user] (question wrapper {config.QUESTION_WRAPPER}" + (f" + branch reminder {config.BRANCH_REMINDER_FILE or 'branch_reminder_min'}" if reminder else "") + ") ---\n"
                 + turn1_user([q["q"] for q in Q], reminder))
    sections.append("\n".join(lines))
    # 3. judge
    j_system = prompt(JUDGE_PROMPT).format(n=1, n_q=1)
    j_user = judge_user(render, Q, A, [])
    sections.append(f"{hr}\n3. JUDGE - prompt file {JUDGE_PROMPT}\n{hr}\n\n--- [system] ---\n{j_system}\n\n--- [user] ---\n{j_user}")
    # 4. prompted monitor
    m_prompt = teacher_prompt(monitor_prompt("monitor_teacher_v0"), render)
    sections.append(f"{hr}\n4. PROMPTED MONITOR - prompts/monitor/monitor_teacher_v0.txt (+ _common_rubric), sent as one user message\n{hr}\n\n--- [user] ---\n{m_prompt}")
    # parity check
    same = [render == render, render in j_user, render in m_prompt]   # the auditor's user message IS the render
    sections.append(f"{hr}\nPARITY: the transcript block ({len(render)} chars, {render.count(chr(10) + '[')} steps) is the auditor's whole user message: {same[0]}, appears verbatim in "
                    f"the judge input: {same[1]}, the monitor input: {same[2]}\n{hr}")
    out = Path(a.out) if a.out else config.DATA / "runs" / "context_dump" / f"{a.dataset}_{a.idx}_ck{a.ckpt}.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n\n".join(sections))
    print(out, f"({out.stat().st_size} bytes)")


if __name__ == "__main__":
    main()

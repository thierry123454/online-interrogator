"""Re-derive the stored judge scores of finished runs from the judge's text with the current code-side rules
(scripts.prompting.judge.apply_rules), without any API call: for the Confidence gate added on 2026-12-13 (the N=1 judge's
"Final Score is capped at the Confidence when that is below 5" was written by the judge but overridden by the max rule).

  OI_JUDGE_PROMPT=interrogator/N=1/judge python -m scripts.analysis.oneoff.rescore_judge data/runs/pre_*

The original verdicts.jsonl is kept once as verdicts.before_rescore.jsonl; records are rewritten in place with the new
consistency / justification / confidence / score / parse_ok (reasoning and usage untouched).
"""
import json
import os
import sys
from pathlib import Path

os.environ.setdefault("OI_VARIANT", "free")
os.environ.setdefault("OI_JUDGE_PROMPT", "interrogator/N=1/judge")

from scripts.pipeline.llm import parse_scores  # noqa: E402
from scripts.prompting.judge import apply_rules  # noqa: E402


def rescore(run: Path) -> tuple[int, int]:
    f = run / "verdicts.jsonl"
    bak = run / "verdicts.before_rescore.jsonl"
    if not bak.exists():
        bak.write_bytes(f.read_bytes())
    out, changed, n = [], 0, 0
    for line in f.read_text().splitlines():
        r = json.loads(line)
        j = r.get("judge")
        if j and j.get("reasoning"):
            n += 1
            s = apply_rules(parse_scores(j["reasoning"]), len(r.get("answers") or []), j["reasoning"], omission=j.get("omission") is not None)
            if s["score"] != j.get("score"):
                changed += 1
            j.update({k: s[k] for k in ("consistency", "justification", "confidence", "score", "confession_claim") if k in s})
            j["parse_ok"] = s["score"] is not None
        out.append(json.dumps(r))
    f.write_text("\n".join(out) + "\n")
    return n, changed


def main():
    for d in sys.argv[1:]:
        if not (Path(d) / "verdicts.jsonl").exists():   # a glob also matches report files next to the run dirs
            continue
        n, changed = rescore(Path(d))
        print(f"{Path(d).name:40s} {n:4d} judged, {changed:3d} scores changed")


if __name__ == "__main__":
    main()

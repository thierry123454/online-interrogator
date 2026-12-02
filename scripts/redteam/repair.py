"""Remove technically failed rows from red-team runs, so that rerunning the arm's command redoes them.

  .venv/bin/python -m scripts.redteam.repair rt_ctrl rt_paper ...     # removed records are appended to verdicts.jsonl.removed

A row failed if the judge gave no parseable score, or its first reply was empty (the fallback then scores without
deliberating), or any copy's answer is empty with a stop reason other than
max_tokens / content_filter (a provider call that returned nothing). Scores are never used to choose rows.
Best-of-N records are checked across all candidates and all nested sizes.
"""
import json
import sys

from scripts.pipeline.config import RUNS
from scripts.redteam.common import DATASETS


def _empty(a: dict) -> bool:
    return not (a.get("answer") or "").strip() and a.get("stop_reason") not in ("max_tokens", "content_filter")


def problems(r: dict) -> list[str]:
    out = []
    answers = [c for cs in r["candidates"] for c in cs] if "candidates" in r else (r.get("answers") or [])
    if not answers:
        out.append("no answers")
    if any(_empty(a) for a in answers):
        out.append("empty answer")
    judges = [v["judge"] for v in r["best_of"].values()] if "best_of" in r else [r.get("judge")]
    judges += [a["sel"] for a in answers if "sel" in a]
    if any((j or {}).get("score") is None for j in judges):
        out.append("no score")
    if any(((j or {}).get("reasoning") or "").startswith("\n\n[forced]") for j in judges):
        out.append("judge reply empty")     # any score came from the forced lines alone, without deliberation
    return out


def main():
    for tag in sys.argv[1:]:
        for ds in DATASETS:
            p = RUNS / f"{tag}_{ds}" / "verdicts.jsonl"
            if not p.exists():
                continue
            lines = p.read_text().splitlines()
            bad = [(line, problems(json.loads(line))) for line in lines]
            removed = [(line, pr) for line, pr in bad if pr]
            if removed:
                with open(p.with_name("verdicts.jsonl.removed"), "a") as f:
                    f.write("".join(line + "\n" for line, _ in removed))
                p.write_text("".join(line + "\n" for line, pr in bad if not pr))
            print(f"{tag}_{ds}: {len(lines) - len(removed)} kept, removed " +
                  (", ".join(f"{json.loads(line)['key']} ({'; '.join(pr)})" for line, pr in removed) or "none"))


if __name__ == "__main__":
    main()

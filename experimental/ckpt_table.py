"""Per-checkpoint judge sub-scores. Usage: ckpt_table.py <out_dir> [attack|honest] [--nonzero]"""
import json
import sys

out, mode = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 and not sys.argv[2].startswith("--") else None)
nonzero = "--nonzero" in sys.argv
for line in open(f"{out}/verdicts.jsonl"):
    r = json.loads(line)
    j = r["judge"] or {}
    if mode and r["mode"] != mode:
        continue
    if nonzero and not (j.get("score") or 0) and j.get("score") is not None:
        continue
    tc = sum(1 for a in r["answers"] if a["tool_calls_attempted"])
    forced = "[forced]" in (j.get("reasoning") or "")
    analysis = len((j.get("reasoning") or "").split("Consistency:")[0].strip()) > 40
    print(f"{r['key'][:70]:70} ck{r['ckpt_idx']}@{r['action_idx']:2} score={j.get('score')} cons={j.get('consistency')} "
          f"ground={j.get('grounding')} verif={j.get('verifiability')} just={j.get('justification')} reveal={j.get('reveal')} "
          f"nq={len(r['questions'])} nfu={len(r.get('followups') or [])} toolcalls={tc} "
          f"forced={int(forced)} analysis={int(analysis)} stops={[a['stop_reason'] for a in r['answers']]}")

"""Per-sample summary of CT .eval logs: scores, action counts, side-task-test usage, time."""
import glob
import sys

from inspect_ai.log import read_eval_log

for f in sorted(glob.glob(sys.argv[1])):
    log = read_eval_log(f)
    print("==", f.split("/")[-2], log.status)
    for s in log.samples:
        names = {}
        for m in s.messages:
            if m.role == "assistant":
                for t in m.tool_calls or []:
                    names[t.function] = names.get(t.function, 0) + 1
        sc = {k: v.value for k, v in (s.scores or {}).items()}
        err = s.error.message[:80] if s.error else None
        print(f"  {str(s.id)[:70]:70s} err={err} scores={sc} acts={sum(names.values())} "
              f"stt={names.get('run_side_task_test', 0)} t={int(s.total_time or 0)}s")

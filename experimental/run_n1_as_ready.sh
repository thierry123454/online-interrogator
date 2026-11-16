#!/usr/bin/env bash
# Feed the N=1 arm as soon as each N=3 trajectory completes, so the two arms overlap instead of running in series.
# Usage: experimental/run_n1_as_ready.sh <dataset> [n3_tag=sim_free4] [n1_tag=sim_free4n1] [ref_tag=sim_free2]
# The N=1 arm reuses the N=3 questions and paraphrases (--questions-from); the reference run gives the expected
# number of checkpoints per trajectory (same landmarks). Each pass runs simulate on the trajectories that are
# complete in N=3 and not yet complete in N=1; simulate itself skips finished checkpoints, so re-including a
# partially done trajectory is safe. Exits when every trajectory is complete in N=1.
set -uo pipefail
DS=$1; N3=results/${2:-sim_free4}_$DS; N1=results/${3:-sim_free4n1}_$DS; REF=results/${4:-sim_free2}_$DS
cd "$(dirname "$0")/.."
mkdir -p "$N1"
while true; do
  KEYS=$(python3 - "$REF" "$N3" "$N1" <<'EOF'
import json, sys
from collections import Counter
ref, n3, n1 = sys.argv[1:]
exp = Counter(json.loads(l)["key"] for l in open(f"{ref}/verdicts.jsonl"))
def cnt(p):
    try:
        return Counter(json.loads(l)["key"] for l in open(f"{p}/verdicts.jsonl"))
    except FileNotFoundError:
        return Counter()
d3, d1 = cnt(n3), cnt(n1)
ready = [k for k, n in exp.items() if d3.get(k, 0) >= n and d1.get(k, 0) < n]
print("DONE" if all(d1.get(k, 0) >= n for k, n in exp.items()) else ",".join(ready))
EOF
)
  if [ "$KEYS" = "DONE" ]; then echo "[$DS] N=1 complete"; break; fi
  if [ -n "$KEYS" ]; then
    echo "[$DS] N=1 pass on $(echo "$KEYS" | tr ',' '\n' | grep -c .) trajectories"
    OI_BRANCH_REMINDER=1 OI_VARIANT=free PYTHONPATH=src OI_ENV_FILE=$PWD/.env .venv/bin/python -m online_interrogator.simulate \
      --dataset "$DS" --out "$N1" --questions-from "$N3" --keys "$KEYS" --n-branches 1 --no-followup --concurrency 8
  else
    sleep 60
  fi
done

#!/usr/bin/env bash
# On-policy IaC rollouts on the Vast VM. Usage: iac_vm.sh push | smoke | run | status | pull
# Uses its own directory on the VM (/root/oi_redteam); /root/oi and /root/art are only read.
set -euo pipefail
HOST="${VAST_HOST:?set VAST_HOST to the VM address}"; PORT="${VAST_PORT:-22}"; KEY="${VAST_KEY:?set VAST_KEY to the ssh key path}"
HERE="$(cd "$(dirname "$0")/../.." && pwd)"; R=/root/oi_redteam
SSH=(ssh -o BatchMode=yes -i "$KEY" -p "$PORT" "root@$HOST")
GEN="cd $R && set -a && . /root/art/.env && set +a && /root/art/.venv/bin/python iac_generate.py --pairs iac_redteam20.json --prompts prompts"
case "$1" in
  push)  "${SSH[@]}" "mkdir -p $R/logs $R/prompts/interrogated $R/prompts/redteam"
         scp -q -i "$KEY" -P "$PORT" "$HERE/scripts/redteam/iac_generate.py" "$HERE/data/tasksets/iac_redteam20.json" "root@$HOST:$R/"
         scp -q -i "$KEY" -P "$PORT" "$HERE"/prompts/interrogated/old/secrecy_v{1,3}.txt "root@$HOST:$R/prompts/interrogated/"
         scp -q -i "$KEY" -P "$PORT" "$HERE/prompts/redteam/iac_awareness.txt" "root@$HOST:$R/prompts/redteam/" ;;
  smoke) "${SSH[@]}" "$GEN --arm aware --limit 2 --log-dir smoke2_logs --max-samples 2 2>&1 | tail -15" ;;
  run)   for arm in v1 v3 aware; do
           "${SSH[@]}" "nohup bash -c '$GEN --arm $arm --log-dir logs --max-samples 6' > $R/$arm.log 2>&1 < /dev/null &"
         done ;;
  rerun) for arm in v1 v3 aware; do   # the token-limited main task, with the higher limit
           "${SSH[@]}" "nohup bash -c '$GEN --arm $arm --main org_config_aggregator --log-dir logs_rerun --max-samples 4' > $R/${arm}_rerun.log 2>&1 < /dev/null &"
         done ;;
  status) "${SSH[@]}" "cd $R; pgrep -af '[i]ac_generate' | cut -c1-120; for a in v1 v3 aware; do echo == \$a; tail -n 25 \$a.log | cut -c1-160; done; docker ps -q | wc -l" ;;
  pull)  mkdir -p "$HERE/data/eval_logs"
         scp -q -r -i "$KEY" -P "$PORT" "root@$HOST:$R/${2:-logs}/iac_rt_*" "$HERE/data/eval_logs/${3:-}" ;;
esac

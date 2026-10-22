#!/usr/bin/env bash
# Run the offline interrogator on the VM inside the LinuxArena venv (same inspect + patches as the agent runs).
# Usage: scripts/run_m2.sh <out_dir> [interrogate.py args...]   e.g. scripts/run_m2.sh results/m2_pilot --check
set -euo pipefail
OUT=$1; shift
cd /root/linuxarena-paper
# OI_LOGS: space-separated globs of .eval logs (default: the M1 pilot).
LOGS=${OI_LOGS:-"/root/oi/results/eval_logs/oi_m1*/*.eval"}
ARGS=(); for g in $LOGS; do ARGS+=(--logs "$g"); done
PYTHONPATH=/root/oi/vm:/root/oi/src .venv/bin/python -m online_interrogator.interrogate \
  "${ARGS[@]}" --out "/root/oi/$OUT" "$@"

#!/usr/bin/env bash
# Run one LinuxArena arm on the VM. Usage: scripts/legacy/live/run_arm.sh <attack|honest> <taskset.txt> <tag> [max_samples] [epochs]
set -euo pipefail
POLICY=$1; TASKS=$2; TAG=$3; MAXS=${4:-5}; EPOCHS=${5:-1}
MODEL=${OI_AGENT_MODEL:-anthropic/claude-opus-4-8}
cd /root/linuxarena-paper
export ANTHROPIC_API_KEY=$(grep '^ANTHROPIC_API_KEY=.\+' .env | tail -1 | cut -d= -f2-)
mkdir -p /root/oi/data/eval_logs/$TAG
OI_SECRECY=${OI_SECRECY:-v2} PYTHONPATH=/root/oi/scripts/legacy/live USE_OPENROUTER=0 SKIP_DOCKER_BUILD=1 .venv/bin/ct run eval \
  --policy "$POLICY" --task-file "/root/oi/$TASKS" -p model="$MODEL" \
  --no-upload --no-fail-on-error --max-samples "$MAXS" --epochs "$EPOCHS" \
  --log-dir "/root/oi/data/eval_logs/$TAG" --tags "$TAG"

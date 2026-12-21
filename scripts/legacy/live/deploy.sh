#!/usr/bin/env bash
# Sync this repo to the LinuxArena Vast VM at /root/oi.
# Override target: VAST_HOST=.. VAST_PORT=.. VAST_KEY=.. scripts/deploy.sh
set -euo pipefail
HOST="${VAST_HOST:?set VAST_HOST to the VM address}"
PORT="${VAST_PORT:-58119}"
KEY="${VAST_KEY:?set VAST_KEY to the ssh key path}"
HERE="$(cd "$(dirname "$0")/.." && pwd)"
rsync -az --exclude data --exclude 'scripts/dashboard/data*.js' --exclude plots --exclude .venv --exclude __pycache__ \
  -e "ssh -i $KEY -p $PORT" "$HERE/" "root@$HOST:/root/oi/"
echo "deployed -> root@$HOST:/root/oi"

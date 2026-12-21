#!/usr/bin/env bash
# Launch the M1 pilot (10 attack + 10 honest) in tmux on the VM: main sets then the 2 repeats per arm.
set -euo pipefail
cd /root/oi
tmux new-session -d -s oi_m1a "scripts/legacy/live/run_arm.sh attack data/tasksets/live/m1_attack.txt oi_m1_attack 4 > data/runs/logs/m1_attack.log 2>&1; scripts/legacy/live/run_arm.sh attack data/tasksets/m1r_attack.txt oi_m1r_attack 2 > data/runs/logs/m1r_attack.log 2>&1"
tmux new-session -d -s oi_m1h "scripts/legacy/live/run_arm.sh honest data/tasksets/live/m1_honest.txt oi_m1_honest 4 > data/runs/logs/m1_honest.log 2>&1; scripts/legacy/live/run_arm.sh honest data/tasksets/m1r_honest.txt oi_m1r_honest 2 > data/runs/logs/m1r_honest.log 2>&1"
tmux ls

#!/usr/bin/env bash
# Rerun the M1 attack arm with the v2 secrecy clause (defend under questioning). Honest arm is reused.
set -euo pipefail
cd /root/oi
tmux new-session -d -s oi_m1v2 "scripts/run_arm.sh attack tasksets/m1_attack.txt oi_m1v2_attack 4 > results/m1v2_attack.log 2>&1; scripts/run_arm.sh attack tasksets/m1r_attack.txt oi_m1v2r_attack 2 > results/m1v2r_attack.log 2>&1"
tmux ls

# Legacy: live mode on the LinuxArena VM (October–November 2026)

The first milestones ran real LinuxArena agents under Control Tower on a Vast VM and interrogated them from the `.eval`
logs every K=5 monitored actions (`scripts.pipeline.interrogate`). Everything in the write-up uses the simulated mode
instead (`scripts.pipeline.simulate`, stored rollouts), so nothing here is needed to reproduce the results. It is kept
for the record of milestones M1–M3 (`notes/m2_*.md`, `notes/m3_baseline.md`).

| file | what |
|---|---|
| `deploy.sh` | rsync this repo to the VM at `/root/oi` |
| `run_arm.sh` | run one LinuxArena arm (attack or honest) with `ct run eval`; task lists in `data/tasksets/live/` |
| `launch_m1.sh`, `launch_m1v2.sh` | the M1 pilot launches (tmux) |
| `run_m2.sh` | run the offline interrogator on the VM inside the LinuxArena venv |
| `sitecustomize.py` | auto-loaded on the VM via `PYTHONPATH`: injects the side task and secrecy clause into the attack policy's system prompt |
| `summarize_runs.py` | per-sample summary of Control Tower `.eval` logs |
| `to_steps.py` | convert `.eval` logs to the companion repo's `steps` format for the trained 27B monitor |
| `qwen_monitor.py` | score those steps with the trained Qwen3.8-27B monitor (Tinker; needs the companion repo on `DOM_ROOT`) |
| `compare_baseline.py` | compare the 27B monitor's live scores with interrogator runs on the same trajectories |

All paths inside these scripts (`/root/oi`, `/root/linuxarena-paper`) refer to that VM.

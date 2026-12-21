# Online interrogator: guide for agents working here

An online monitor that questions the agent instead of only reading its transcript. **Read `README.md` first**, then
`docs/pipeline.md` (how a checkpoint works, every switch), `docs/datasets.md`, `docs/analysis.md`, `docs/dashboard.md`,
`docs/results.md`. `notes/m7_free_variant.md` is the running log of the current design; `notes/00_plan.md` the original
plan. Machine-specific details (compute, paths outside the repo) live in the gitignored `CLAUDE.local.md`.

## Layout in one glance

`scripts/` is one package run as `python -m scripts.<group>.<module>` from the repo root: `pipeline/` (the
interrogation; `simulate.py` is the entry point), `prompting/` (auditor, judge), `filtering/` (confession filter),
`baselines/` (prompted monitors), `datasets/` (download, convert), `labeling/` (harm-step and quality judges),
`analysis/` (sweeps, metrics; `oneoff/` = run-once scripts), `plotting/` (-> `plots/`), `dashboard/`, `redteam/`,
`legacy/live/` (the dormant live mode). `prompts/` holds every prompt; `data/` the datasets, labels, monitor logs and
run outputs (`data/README.md` says what is tracked).

## Conventions

- **Prompts are owner-maintained.** Propose changes; do not rewrite existing prompt files. New prompt files are fine.
  Code-side scoring rules (`judge.apply_rules`) are documented in the prompt and enforced in code.
- **Experiments run on the owner's compute, not the laptop.** Sweeps, prompted-monitor scoring, simulate jobs and smoke
  tests included; running them locally has crashed the laptop. If the remote machine is down, ask before running locally.
  Local work is analysis over stored data, plotting, `--estimate`, dry runs and rendering contexts without API calls.
- Print `--estimate` first and ask before launching anything over about $20.
- Maximise parallelism: one process per dataset, launched together; overlap dependent arms per item
  (`scripts/analysis/run_n1_as_ready.sh`), never chain whole runs. Use `--concurrency 16` or more for simulate runs,
  24 for re-judges; the semaphore, not the API, is the bottleneck.
- Launch long runs with `nohup` and leave them; do not poll. If a wait loop uses `pgrep -f`, use a pattern like
  `'scripts[.]pipeline[.]simulate'` so the waiting shell does not match itself, and never put the literal module
  name in the same remote command line as the `pgrep` / `kill`.
- Non-pipeline scripts go in `scripts/analysis/`; figures are made by `scripts/plotting/` and written to `plots/`.
- Numbers from one judge pass are provisional; say so.
- Never commit or redistribute the rebuilt STRIDE, LaStraj or MonitoringBench parquets (gated / no licence); never
  print API keys or tokens (read them from `.env` in a subshell).
- Commit without a Co-Authored-By trailer. The owner pushes.
- Do not touch the owner's uncommitted or untracked files unless asked.

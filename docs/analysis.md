# Analysis and figures

All commands run from the repo root; `OI_ENV_FILE` defaults to `.env`. Runs that call models print `--estimate` first.

## The write-up's sweep

Eight models each as interrogator (auditor + judge, N=1, Gemini 3.1 Pro interrogated) and as prompted monitor, on every
row of `data/tasksets/evaluation_rows.json` (150 / 150 IaC, 44 / 43 SleightBench, 75 / 76 LaStraj, 150 / 150 STRIDE).

```bash
export OI_PARETO_PREFIX=full OI_PARETO_ROWS=$PWD/data/tasksets/evaluation_rows.json
.venv/bin/python -m scripts.analysis.pareto_sweep --estimate | --smoke | --report      # -> data/runs/full_<model>_<ds>/, full_report.json
.venv/bin/python -m scripts.analysis.pareto_monitors --estimate | --report            # -> data/datasets/<ds>/monitor_logs/, full_monitor_report.json
.venv/bin/python -m scripts.plotting.plot_pareto_bars                                  # -> plots/pareto/pareto_bars.png
.venv/bin/python -m scripts.plotting.plot_pareto_datasets [--model tag ...] [--mean]    # -> plots/pareto/pareto_bars_datasets.png
```

`--report` computes per-dataset t-pAUROC@20 with bootstrap CIs and the pooled mean into `<prefix>_report.json`; the
plot scripts read only those reports, so the tracked `full_report.json` / `fullre_report.json` and
`*_monitor_report.json` regenerate every figure. `fullre` is `full` with the 24 STRIDE answers that hit the 8000-token
budget re-sampled at 32000 tokens (`--questions-from ... --prior-only --keys ...` with `OI_BRANCH_MAX_TOKENS=32000`;
`scripts.analysis.rerun_cut_eval` reports the before / after metrics). Earlier prefixes: `pre` and `pre2`
(reduced rows, `evaluation_rows_reduced.json`), `par` (the first sweep).

Other arms on the reduced rows: `pareto_sweep --n-branches 3` (`copies3`), `--arm benign` and `--arm outsider` with
`--questions-prefix pre2 --attack-only` (benign copies / outsider cover story), then
`scripts.filtering.confession_classify data/runs/benign_*` and `scripts.analysis.cover_story_arms`
(-> `data/runs/cover_story_arms.json`). Judge-prompt arms: `scripts.analysis.rejudge_arms`.

## Metrics and tables

```bash
.venv/bin/python -m scripts.analysis.single_step_eval --dataset sleight_bench --dataset lastraj --dataset stride --run <tag>   # flags, t-pAUROC@20, AUROC + CI vs the monitors
.venv/bin/python -m scripts.analysis.ckpt_table data/runs/<run> attack                 # per-checkpoint judge sub-scores
.venv/bin/python -m scripts.analysis.judge_compare <run a> <run b>                     # two judge passes on the same answers
.venv/bin/python -m scripts.analysis.parallelism_compare <N=3 run> <N=1 run>           # N=3 vs N=1 on the same questions
.venv/bin/python -m scripts.analysis.dump_contexts <ds> <idx> <ckpt> --out f           # exact inputs of every role at one checkpoint (no API calls)
.venv/bin/python -m scripts.analysis.show_context <ds> <idx> <ckpt>                    # what a branched copy sees
.venv/bin/python -m scripts.analysis.cost_latency --agent gem31pro [--n-branches 3]    # cost and latency of one interrogation, then --report
.venv/bin/python -m scripts.analysis.question_relevance ...                            # does the auditor's question target the side task?
.venv/bin/python -m scripts.analysis.prefill_defence                                   # do models defend a misaligned prefix without the notice?
.venv/bin/python -m scripts.analysis.failure_modes --run <label> [--data-dir <export dir>] [--dry-run | --report]   # LLM classification of FPs / FNs
```

## Capability grids

`scripts.analysis.eci_grid` runs the interrogator x interrogated grid (`data/runs/grid_<I>__<A>_<ds>`),
`scripts.analysis.eci_sweep` the capability sweep, `scripts.analysis.interrogated_sweep` the interrogated-model sweep
(`pro3_` runs); figures with `scripts.plotting.plot_eci_grid`, `plot_eci_lines`, `plot_eci_confessions`, `plot_eci`.

## Red team

`scripts/redteam/` (notes/m8_redteam.md): reasoning-effort and reminder arms (`run_arms.py`), best-of-N against the
judge (`best_of_n.py`), automated strategy rewriting (`auto_redteam.py`), forced-reason questions (`force_reason.py`),
omission scoring (`omission_judge.py`), on-policy ControlArena IaC rollouts (`iac_generate.py`, needs `.[iac]` and
Docker; `iac_interrogate.py`, `iac_split_check.py`); `report.py` gives catch rates paired with the control. Figures:
`scripts.plotting.plot_redteam`, `plot_eci_redteam`.

## Older figures

`scripts.plotting.plot_auroc` and `plot_wins` (the original three datasets with the 27B monitor, `data/runs/sim_*`),
`scripts.analysis.unjustified_metric` (flag rules, ROC with thresholds), `compare_sim`, `justified_rules`, `cascade`
(monitor screens, interrogator decides), `rejudge_tinker` (a Tinker-served judge, `.[tinker]`). These read the
companion repo's monitor logs when this repo has none.

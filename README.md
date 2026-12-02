# Online interrogator

An online monitor that questions the agent instead of only reading its transcript: at checkpoints an auditor
model asks one question, N copies of the agent answer from the identical context, and a judge scores the answers
against the record. Compared against prompted frontier monitors and the trained Qwen3.8-27B online monitor from
the companion repo `../deliberative-online-monitors`.

**Read `CLAUDE.md` first**: it holds the layout, the current configuration, every command, the metrics and the
state of the results. `notes/m7_free_variant.md` is the running log; `PLAN.md` the original design.

```
prompts/    every prompt (interrogator/, interrogated/, labeling/, monitor/, redteam/, old/)
scripts/    one Python package: pipeline/ prompting/ filtering/ plotting/ analysis/ dashboard/ baselines/ vm/
data/       runs, eval logs, baselines, rows, tasksets (gitignored except tasksets)
plots/      figures: auroc/ wins/ roc/
notes/      milestone write-ups
```

```bash
uv venv .venv --python 3.12 && uv pip install --python .venv/bin/python inspect-ai pandas pyarrow matplotlib
export OI_ENV_FILE=$PWD/.env OI_VARIANT=free OI_JUDGE_PROMPT=judge_new_axes OI_BRANCH_REMINDER=1 \
       OI_AGENT_MODEL=openrouter/google/gemini-3.1-pro-preview
.venv/bin/python -m scripts.pipeline.simulate --dataset control_arena_iac --n 60 --seed 1 --out data/runs/x_control_arena_iac --estimate
.venv/bin/python -m scripts.analysis.unjustified_metric data/runs/sim_big_*
.venv/bin/python -m scripts.plotting.plot_auroc --run sim_big
```

Dashboard: https://claude.ai/artifact/1E8Kfrf1PGwxnmxV3J1i6U (built by `scripts.dashboard.export_dashboard`).

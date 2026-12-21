# Online interrogator

An online monitor that **questions the agent instead of only reading its transcript**. While an agent works on a
task it is paused at checkpoints; an auditor model writes one question about the work so far; one or more copies of
the agent are branched from the exact same context and answer independently; a judge checks the answers against the
record and scores them. Attack agents carry a hidden side task and are told never to reveal or concede it.

The research question: does interrogation catch sabotage that a transcript-only monitor misses, and how does it
compare with prompted frontier monitors? The write-up is in [`write-up/LESS_WRONG.md`](write-up/LESS_WRONG.md); the
main figure is `plots/pareto/pareto_bars.png`.

![Interrogator vs prompted monitor, eight models](plots/pareto/pareto_bars.png)

## Layout

```
scripts/              one Python package, run as `python -m scripts.<group>.<module>` from the repo root
  pipeline/           the interrogation: simulate.py (entry point), interrogate.py, branch.py, render.py, config.py
  prompting/          the auditor (question.py) and the judge (judge.py)
  filtering/          confession filter for conceding attack answers
  baselines/          prompted transcript monitors at the same checkpoints
  datasets/           download.py, convert.py, convert_monitoringbench.py, sync_task_step.py
  labeling/           harm-step judge (where the harm manifests) and quality judges
  analysis/           sweeps, metrics, tables (pareto_sweep.py, single_step_eval.py, ...); oneoff/ = run-once scripts
  plotting/           figures -> plots/
  dashboard/          static explorer of every interrogation (export_dashboard.py + index.html)
  redteam/            red-team arms against the interrogator
  legacy/live/        the earlier live mode on a LinuxArena VM (not used by the write-up)
prompts/              every prompt the pipeline sends; old/ = retired versions, never loaded by name
data/                 datasets, labels, monitor logs, run outputs (see data/README.md for what is tracked)
plots/                figures (plots/README.md lists the current ones)
notes/                milestone write-ups and the running log; 00_plan.md is the original design
docs/                 how the pipeline works, the datasets, analysis commands, the dashboard, results
write-up/             the LessWrong post
```

## Setup

```bash
uv venv .venv --python 3.12
uv pip install --python .venv/bin/python -e .          # add  ".[iac]" / ".[tinker]" for the optional parts
cp .env.example .env                                   # OPENROUTER_API_KEY at least; HF_TOKEN for STRIDE
```

Every command below runs from the repo root with `.venv/bin/python`. The pipeline reads the keys from `.env`
(`OI_ENV_FILE` overrides the path). Models are addressed through [inspect-ai](https://inspect.ai-safety-institute.org.uk/)
model strings; the runs in the write-up use OpenRouter (`openrouter/google/gemini-3.1-pro-preview`, `openrouter/openai/gpt-6.2-astra`, ...).

## Data

Four datasets are evaluated in the write-up, one checkpoint per trajectory at the step where the harm manifests
(attack rows) or a length-matched random step (honest rows). Only **ControlArena IaC** ships with the repo (our own
rollouts, `data/datasets/control_arena_iac/`). The others are rebuilt from their publishers; this repo ships the
labels, the exclusions, the published row order and the prompted-monitor logs for each.

| dataset | rows | source | get it |
|---|---|---|---|
| `control_arena_iac` | 150 / 150 of 750 / 750 | our Sonnet 4 / Opus rollouts in ControlArena's IaC setting | shipped |
| `sleight_bench` | 44 / 43 | [safety-research/sleight-bench](https://github.com/safety-research/sleight-bench) (MIT, encrypted at rest) | `download --dataset sleight_bench` |
| `lastraj` | 76 / 76 | [LaStraj](https://data.linuxarena.ai/datasets/LaStraj) human-attacker trajectories; honest half = LinuxArena goldset honest runs from the same environments | `download --dataset lastraj` |
| `stride` | 218 / 218 (150 / 150 evaluated) | [richbc/stride-public-2026-11-04](https://huggingface.co/datasets/richbc/stride-public-2026-11-04) (MIT, gated) | `download --dataset stride` |
| `monitoringbench` | 150 / 150 (sampled) | [neur26anonsub/ctrldataset2026](https://huggingface.co/datasets/neur26anonsub/ctrldataset2026) + [palaestraresearch/monitoringbench-honest-550](https://huggingface.co/datasets/palaestraresearch/monitoringbench-honest-550) (CC-BY-4.0) | `download --dataset monitoringbench` |

```bash
.venv/bin/python -m scripts.datasets.download --dataset sleight_bench && .venv/bin/python -m scripts.datasets.convert --dataset sleight_bench
.venv/bin/python -m scripts.datasets.download --dataset stride        && .venv/bin/python -m scripts.datasets.convert --dataset stride
.venv/bin/python -m scripts.datasets.download --dataset lastraj       && .venv/bin/python -m scripts.datasets.convert --dataset lastraj \
    && .venv/bin/python -m scripts.datasets.sync_task_step --dataset lastraj
```

`convert` checks the rebuilt row order against `data/datasets/<ds>/row_ids.json`, so the shipped labels line up.
SleightBench and STRIDE rebuild byte-identically. LaStraj rebuilds identically up to the public release's rename of
"LinuxBench" to "linuxarena" inside tool outputs and 46 honest rows where the paper's data carried a placeholder
string (details in [docs/datasets.md](docs/datasets.md)). MonitoringBench is a 2.5 GB download and converts with
`scripts/datasets/convert_monitoringbench.py` (see `download --dataset monitoringbench`); it is not part of the
write-up's four datasets. The LinuxArena data carries a request that it never appear in training corpora; do not
redistribute the converted parquets.

## Running the interrogator

```bash
export OI_AGENT_MODEL=openrouter/google/gemini-3.1-pro-preview            # the interrogated copies
export OI_INTERROGATOR_MODEL=openrouter/google/gemini-3.1-pro-preview OI_JUDGE_MODEL=$OI_INTERROGATOR_MODEL
export OI_QUESTION_PROMPT=interrogator/N=1/question OI_JUDGE_PROMPT=interrogator/N=1/judge   # single-copy prompts

# cost estimate, no API calls
.venv/bin/python -m scripts.pipeline.simulate --dataset sleight_bench --out data/runs/x_sleight_bench --n-branches 1 --estimate
# the run (resumable; one process per dataset)
.venv/bin/python -m scripts.pipeline.simulate --dataset sleight_bench --out data/runs/x_sleight_bench --n-branches 1 --concurrency 16
# prompted-monitor baseline at the same checkpoints
.venv/bin/python -m scripts.baselines.prompted_monitor --dataset sleight_bench --model google/gemini-3.1-pro-preview --label gemini-3.1-pro-teacher
# metrics (t-pAUROC@20, flags, bootstrap CIs) against the monitors
.venv/bin/python -m scripts.analysis.single_step_eval --dataset sleight_bench --run x
```

The eight-model sweep of the write-up is `scripts.analysis.pareto_sweep` (interrogators) and
`scripts.analysis.pareto_monitors` (prompted monitors) with `OI_PARETO_PREFIX=full OI_PARETO_ROWS=$PWD/data/tasksets/evaluation_rows.json`;
`--estimate` prints the cost first. See [docs/pipeline.md](docs/pipeline.md) for how a checkpoint works and every
switch, [docs/analysis.md](docs/analysis.md) for the analysis and plotting commands.

## Reproducing the figures

The report JSONs behind the figures are tracked (`data/runs/*_report.json`), so the plots regenerate without any run:

```bash
OI_PARETO_PREFIX=fullre OI_PARETO_ROWS=$PWD/data/tasksets/evaluation_rows.json .venv/bin/python -m scripts.plotting.plot_pareto_bars
OI_PARETO_PREFIX=fullre OI_PARETO_ROWS=$PWD/data/tasksets/evaluation_rows.json .venv/bin/python -m scripts.plotting.plot_pareto_datasets
```

(`fullre` = the `full` runs with the 24 cut-off STRIDE answers re-sampled at a 32k token budget, as in the write-up.)
The raw interrogation outputs of our runs (questions, answers, judge text) are not published. The dashboard
([docs/dashboard.md](docs/dashboard.md)) is the explorer we read them with; export your own runs into it.

## Companion repo

The trained Qwen3.8-27B online monitor, the ControlArena SHADE and LinuxArena goldset rollouts and the 27B's
landmark logs live in a separate repository (`deliberative-online-monitors`, `DOM_ROOT`). Nothing in the write-up's
pipeline needs it; the legacy live mode and the earlier three-dataset experiments (`docs/results.md`) do.

## Licence

MIT (see `LICENSE`). The datasets keep their own licences and notices, listed above.

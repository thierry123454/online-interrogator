# data/

Everything here except `tasksets/` is gitignored: it is produced by the scripts or synced from the VM.

| folder | what | produced by |
|---|---|---|
| `runs/<tag>_<dataset>/` | one interrogator run: `trajectories.json` (row metadata + the 27B landmark scores), `verdicts.jsonl` (one record per checkpoint: question, paraphrases, answers with confession records, judge output), `summary.json`, `usage.json`, `dump/`, `run.log` | `scripts.pipeline.simulate` (simulated) or `scripts.pipeline.interrogate` (live) |
| `runs/logs/` | stdout logs of older runs and VM arms | shell redirects |
| `eval_logs/<tag>/*.eval` | Control Tower trajectories from the LinuxArena VM (live mode) | `scripts/vm/run_arm.sh`, synced with rsync |
| `baselines/` | the trained 27B monitor's live scores (`qwen27b_all/scores.jsonl`), the `steps` conversion of the live logs | `scripts.baselines.qwen_monitor`, `scripts.baselines.to_steps` |
| `datasets/<ds>/` | converted new evaluation sets: `<ds>_segmented.parquet`, `harm_steps.json` (judge output), `monitor_logs/` (prompted monitors, one file per row and label) | `scripts.datasets.convert`, `scripts.labeling.harm_step`, `scripts.baselines.prompted_monitor` |
| `raw/` | raw downloads; only the small SleightBench clone stays here, LaStraj and MonitoringBench live on the pod under `/root/offload/online-interrogator/data/raw/` | downloads |
| `rows/` | saved row selections (`sim_rows_20x20.json`) | hand-written / `simulate --n` |
| `tasksets/` | LinuxArena task lists per live arm (tracked) | hand-written |

The datasets themselves (parquets) and the Gemini / 27B monitor logs live in the companion repo
`../deliberative-online-monitors` (`DOM_ROOT`), not here.

# data/

| folder | what | tracked? |
|---|---|---|
| `datasets/<ds>/` | one converted evaluation set: `<ds>_segmented.parquet`, `harm_steps.json`, `excluded.json`, `row_ids.json`, `monitor_logs/` (prompted monitors, one file per row and label); LaStraj adds `listing.json` and `honest_rows.json`; STRIDE `subset_100.json`; IaC `landmarks/` (the 27B's checkpoints) | everything except the parquets; the IaC parquet is tracked (see docs/datasets.md) |
| `raw/` | the publishers' files fetched by `scripts.datasets.download` | no |
| `runs/<tag>_<dataset>/` | one interrogator run: `trajectories.json`, `verdicts.jsonl` (one record per checkpoint), `summary.json`, `usage.json` | no |
| `runs/*_report.json`, `runs/failure_modes/`, `runs/cover_story_arms.json`, ... | the small result files behind the figures and tables | yes |
| `tasksets/` | `evaluation_rows.json` (the write-up's rows per dataset), `evaluation_rows_reduced.json`, `iac_redteam20.json`; `live/` = LinuxArena task lists of the legacy live mode | yes |
| `eval_logs/`, `baselines/`, `rows/` | legacy live mode: Control Tower `.eval` logs, the 27B's live scores, saved row selections | no |

The ControlArena IaC rollouts and the 27B landmark logs come from the companion project deliberative-online-monitors
(github.com/aksh-n) and are shipped with permission. The LinuxArena data (LaStraj and the goldset honest rows) asks never to appear in training corpora and STRIDE is gated
on HuggingFace: rebuild those parquets locally, do not commit or redistribute them.

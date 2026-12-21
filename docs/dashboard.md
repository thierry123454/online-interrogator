# Dashboard

`scripts/dashboard/index.html` is a static explorer of interrogation runs: trajectory rail, the actions as the
monitor saw them, each checkpoint's question, every copy's paraphrase and answer with its confession label, the judge's
deliberation with per-claim probes, the prompted monitor's score and rationale at the same prefix, a flag-rule toggle,
and an "ask about this verdict" tab that sends the checkpoint's context to a model.

The page loads `data.js` (run labels and parts) and one `data_<label>.js` per run, all generated and gitignored:

```bash
OI_ARG_TRUNC=20000 OI_OUT_TRUNC=8000 .venv/bin/python -m scripts.dashboard.export_dashboard \
    --sim my_run_stride=data/runs/x_stride --sim my_run_sleight_bench=data/runs/x_sleight_bench \
    [--monitor gpt62astra-teacher="GPT-6.2 Astra"] [--keys <json list | verdicts.jsonl>] --out scripts/dashboard/data.js
cd scripts/dashboard && python3 -m http.server 8765 --bind 127.0.0.1      # open http://127.0.0.1:8765/
```

Every run label gets a selector entry by itself; an optional `RUN_INFO` entry in `index.html` adds a title and a
description of at most 75 words. Pass every run that should be in the dashboard: `data.js` is rewritten with only the
runs given. A file above 19 MB is split into `data_<label>_2.js`, ... The baseline panel shows one prompted monitor per
export (`--monitor TAG=Name`, default `gemini-3.1-pro-teacher=Gemini 3.1 Pro`) when that monitor's logs exist under
`data/datasets/<ds>/monitor_logs/`. Since the auditor, judge and monitors share one render, questions, judge text and
monitor rationales refer to render steps ([0] the task, [2k-1] call k, [2k] its result); the page shows the timeline in
that numbering and links [n] to action ceil(n/2).

The ask tab calls OpenRouter with Gemini 3.1 Pro using a key the viewer pastes once (kept in the browser's
localStorage); when the page runs inside claude.ai it uses the artifact `sample` capability instead.

The exports of the write-up's own runs (questions, answers and judge rationales) are not published; the repo ships
the report JSONs behind the figures instead (`docs/analysis.md`).

`scripts/dashboard/redteam.html` + `export_redteam.py` is the same explorer for the red-team arms;
`redteam_notes.json` holds hand-written notes per trajectory.

# plots/

Figures as PNG + SVG, written by `scripts/plotting/`. Current figures (the write-up):

| folder | figure | script |
|---|---|---|
| `pareto/pareto_bars.*` | quality per model as interrogator and as prompted monitor, with token usage | `plot_pareto_bars` (`OI_PARETO_PREFIX=fullre`) |
| `pareto/pareto_bars_datasets.*` | per-dataset t-pAUROC@20 for Gemini 3.1 Pro and GPT-6.2 Astra | `plot_pareto_datasets` |
| `eci/` | interrogator x interrogated capability grids and line plots | `plot_eci_grid`, `plot_eci_lines`, `plot_eci_confessions` |
| `redteam/` | red-team arms against the interrogator | `plot_redteam`, `plot_eci_redteam` |

Older figures kept for the notes: `pareto/old/` (earlier Pareto sweeps), `auroc/` and `wins/` (the original three
datasets, `plot_auroc`, `plot_wins`), `roc/` (ROC curves of the 2026-11 runs, `scripts.analysis.unjustified_metric --plot`).

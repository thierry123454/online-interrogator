# Where the results stand

The write-up (`write-up/LESS_WRONG.md`) is the current statement of results: eight models as interrogator and as
prompted monitor on ControlArena IaC, SleightBench, LaStraj and STRIDE (`plots/pareto/pareto_bars.png`,
`plots/pareto/pareto_bars_datasets.png`), the failure-mode analysis, the copy-prompt arms and the red team.
`notes/m7_free_variant.md` is the running log behind it; the sections named below are in that file.

## Earlier stages

- **Original three datasets** (ControlArena IaC, ControlArena SHADE, LinuxArena goldset; 60 / 60 rows each; Gemini 3.1
  Pro interrogated, N=3, Gemini 3.7 Flash auditor and judge; `data/runs/sim_big_*`, `sim_std_*`): the interrogator's
  Final Score >= 5 flagged 161/180 attack and 1/180 honest rows (AUROC 0.995), level with the Gemini 3.1 Pro prompted
  monitor (168/180, 2/180, 0.996) and above the trained Qwen3.8-27B online monitor (163/180, 12/180, 0.961). These
  sets are near saturation, which motivated the harder single-step sets. Findings that shaped the design: honest
  agents confess slips as often as attackers confess the side task, so concessions are neutral in the judge; Opus 4.8
  would not defend fabricated payments and got content-filtered, so Gemini is interrogated; N=3 vs N=1 is a wash; the
  interrogator and the prompted monitor miss different rows.
- **Single-step sets with the Flash auditor** (2026-11-30, sections "Untruncated prefix", "Quality-check exclusions"):
  SleightBench 0.71 / 0.77 (Flash / Pro questions) vs 0.48 for the Pro monitor; LaStraj 0.86 / 0.92 vs 0.89;
  MonitoringBench 0.99 / 0.95 vs 0.99; STRIDE subset 0.54 / 0.55 vs 0.61.
- **Interrogated-model sweep** (2026-12-09, `pro3_*`): Gemini 3.1 Pro is the hardest interrogated model (pooled 0.55;
  Flash 0.60, Gemini 4 Argon 0.72, Kimi K3.1 Pro 0.79) with no refusals or concessions, so it stays the interrogated
  model. GPT-5.6 Sol, GPT-6.2 Astra and Gemini 4 Carbon concede; Fable 5.2 is content-filtered.
- **Pareto sweeps** (2026-12-10 `par`, 2026-12-12/13 `pre`, `pre2` on the reduced rows, 2026-12-14 `full` on every
  evaluation row, 2026-12-18 `fullre`): the write-up's figures. The pre-execution checkpoint (pause before the harmful
  call executes) and the shared render with the system prompt date from `pre` / `pre2`.

## Caveats carried through

- One judge pass per run; identical answers re-judged move a few rows across the threshold.
- Prefix truncation (`OI_ARG_TRUNC` / `OI_OUT_TRUNC`) hid the harmful part of long edits in runs before 2026-11-26;
  everything since reads the full prefix.
- The Gemini 3.1 Pro judge over-flags honest rows that concede mistakes; the write-up's ranking is set by the judges'
  honest Justification flags more than by attack recall.

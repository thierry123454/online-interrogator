# One-off scripts

Repairs, smoke tests and dataset-subset builders that were run once and are kept for provenance. None is needed to
reproduce the figures; the current analysis tools are one level up in `scripts/analysis/`.

| file | what, when |
|---|---|
| `make_reduced_rows.py` | built `data/tasksets/evaluation_rows_reduced.json` (25 attack + 25 honest rows per dataset) |
| `rescore_judge.py` | re-derive stored judge scores from the judge's text after a code-side rule change (2026-12-13, the N=1 Confidence gate) |
| `grid_refs_fix.py` | repaired question refs in ECI grid cells written before commit 06fca16 and re-judged the affected checkpoints |
| `grid_rerun_attack.py` | re-ran the attack checkpoints of selected grid cells with the current attack-side prompts |
| `eci_smoke.py` | refusal / context-length smoke test of every candidate model in both roles before the ECI grid |
| `min_prompt_smoke.py` | smoke test of the minimal attack-side prompts that became the defaults on 2026-12-12 |

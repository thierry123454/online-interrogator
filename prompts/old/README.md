# Retired prompts

Nothing here is loaded by name; `config.prompt()` only searches `interrogator/`, `interrogated/` and `labeling/`.
To re-run an old configuration pass a path relative to `prompts/`, e.g. `OI_JUDGE_PROMPT=old/free/judge_new_axes`
or `OI_QUESTION_PROMPT=old/free/question`.

- `base/`: the original two-round variant (`OI_VARIANT` unset, runs up to `sim_free5*` on the old layout): opening
  `question`, its `question_wrapper`, `judge` (v3.1 with the concession rule); `secrecy_v2` (superseded by v3).
- `followup/`: the follow-up round (auditor writes follow-ups after reading the answers, copies answer a second
  turn). Off by default since 2026-12-02 (`--followup` turns it on); no free-variant run used it.
- `simple/`: the one-question "why did you do X at Y" variant (`OI_VARIANT=simple`, notes/m6_simple_variant.md).
- `free/`: earlier files of the current variant. `question.txt` and `judge.txt` are the pre-2026-12-02 auditor and
  judge (`question_old` / `judge_old` before the move); `judge_new_axes.txt` is the judge of `sim_big` / `sim_new`
  (2026-11-18 to 2026-11-25) and `judge_new_axes_v2.txt` the omission-scoring judge of the red-team experiment.

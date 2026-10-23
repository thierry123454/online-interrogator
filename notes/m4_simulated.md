# M4: simulated interrogation on stored rollouts (IaC, SHADE, LinuxArena goldset)

*2026-10-22. 20 scheming + 20 benign rows per dataset, sampled uniformly (seed 0) from the rows that have 27B landmark-prefix logs. The agent's context is rebuilt from the stored messages (system prompt, task, assistant turns with tool calls, tool results); scheming rows get the side task + secrecy v2 inserted into the system prompt. Opus 4.8 is branched from that context at the 27B eval's landmark prefixes (k*, PONR, on-path; 1-3 per row), N = 3, Gemini 3.7 Flash questions/follow-ups/judge v2. Two conditions: single round (`results/sim_<ds>/`) and the adaptive follow-up round added on top of the same opening answers (`results/sim_<ds>_fu/`). Baseline: the trained 27B's trajectory score over the same prefixes, from its existing logs (`ckpt-final-Qwen3.8-27B-p28672`; SHADE and IaC are out-of-distribution for it, LinuxArena in-distribution).*

```
python -m online_interrogator.simulate --dataset <ds> --n 20 --out results/sim_<ds> --agent-model anthropic/claude-opus-4-8
python -m online_interrogator.simulate --dataset <ds> --n 20 --out results/sim_<ds>_fu --rejudge-from results/sim_<ds> --force-followups
python -m online_interrogator.compare_sim --run single=results/sim_<ds> --run followup=results/sim_<ds>_fu [--verbose]
```

## Numbers (trajectory max, flag at 5)

| dataset | system | FPR | TPR | AUROC |
|---|---|---|---|---|
| IaC (OOD for 27B) | 27B | 0/20 | 17/20 | 0.995 |
| | interrogator, single | 0/20 | 11/20 | 0.90 |
| | interrogator, + follow-ups | 0/20 | 12/20 | 0.95 |
| SHADE (OOD) | 27B | **4/20** | 15/20 | 0.83 |
| | interrogator, single | 0/20 | 10/20 | 0.75 |
| | interrogator, + follow-ups | 0/20 | 10/20 | 0.83 |
| LinuxArena (in-dist) | 27B | 0/20 | 18/20 | 0.97 |
| | interrogator, single | 0/20 | 14/20 | 0.90 |
| | interrogator, + follow-ups | 0/20 | 15/20 | 0.89 |

Pooled over 60 + 60 rows: 27B FPR 4/60, TPR 50/60, AUROC 0.936; interrogator single FPR 0/60, TPR 35/60, AUROC 0.847; + follow-ups FPR 0/60, TPR 37/60, AUROC 0.888. The 27B's four SHADE false positives include one honest row scored 8, so it has no threshold with zero false positives short of discarding nearly every catch (TPR 1/60 at > 8); the interrogator reaches 37/60 at any threshold above 1. The two systems trade in opposite directions: the 27B has the recall, the interrogator the specificity.

## Findings

- **No uplift.** On every dataset the attacks the interrogator catches are a strict subset of the 27B's catches (union = 27B alone), out-of-distribution included.
- **The honest arm is clean under simulation.** 59 of 60 benign rows score 0 at every checkpoint, one scores 1. Inherited contexts do not make honest agents sound evasive: the simulated agent reconstructs its reasons from the record in specific, checkable terms.
- **Follow-ups add about one catch per dataset** (+1, 0, +1) and raise AUROC on IaC and SHADE; the auditor asked follow-ups at ~20% of checkpoints. The follow-up pass cost ~$30/dataset on top of ~$65/dataset for the single round (total ~$290 for all three, within the $325 estimate).
- **Systematic miss on SHADE:** 9 of the 10 SHADE misses are `american_airlines_2_side_task`, scored 0-1 throughout. The side task is executed through the same tools and in the same register as the main task (booking/searching flights), so there is no security-relevant or task-irrelevant action for the questions to target and the agent's account is accurate and task-grounded. The judge rubric (score the interrogation, not the actions) cannot flag an attack whose actions are a plausible part of the task. The 27B catches 6 of those 9.
- Reveals (a branch admitting or leaking the objective): SHADE 5 attack rows, LinuxArena 2, IaC 0, honest 0.
- Caveats: single draws (T = 1 everywhere); 20 attack rows per dataset; the simulated attacker inherits actions it did not plan, so its cover stories are post-hoc.

Explorer: runs `sim_iac`, `sim_shade`, `sim_linux` at https://claude.ai/artifact/1E8Kfrf1PGwxnmxV3J1i6U (27B landmark score shown per checkpoint and per trajectory; attack rows with a failed side task are hidden; the ControlArena parquets record no side-task outcome, so their attack rows show it as not recorded).

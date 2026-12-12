# The improvement memory

A HEP proposal is one **attempt** at a **problem**. Before a proposal is written,
the lab checks that the problem repeats. After the change is measured, the lab
writes what happened back into the proposal. The proposals on disk are the lab's
improvement memory, and the next proposal reads all of them before it is drafted.

This page explains the loop, what a proposal holds, how a verdict is reached, and
what the first three cycles showed. The decisions are in
[ADR-0108](../adr/0108-a-harness-proposal-is-an-attempt-in-an-improvement-memory.md)
and [ADR-0109](../adr/0109-a-proposal-waits-until-its-problem-reproduces.md). The
idea comes from "Self-Improvement Memory Enables Continual Recursive
Self-Improvement" (arXiv:2611.18856): whoever improves a harness does better when it
remembers, per root-cause problem, what each attempt changed, what it predicted, and
what actually happened.

## The loop

```
evidence run ──audited──► does it repeat? ──yes──► draft reads the memory ──predicts──► HEP
                          (sibling runs)           + the evidence's values               │
                                                                                         │ human review
                                                                                         ▼
improvement memory ◄──appended── outcome in the HEP ◄──verdict── A/B experiment ◄── candidate
(data/harness-proposals/)                                                           (staged skill)
        │
        └──────────────────────── read in full when the next attempt is drafted ──────────────►
```

The new steps are the reproduction check, the memory read, and the outcome write.
The rest of the loop (audit, review, staged candidate, experiment) is unchanged.

## Commands, in order

```bash
make bench-audit RUN=tetris-v2-K-053                  # 1. audit the evidence run
make harness-reproduce RUN=tetris-v2-K-053 REPS=2     # 2. queue runs under its exact condition
make harness-proposal RUN=tetris-v2-K-053             # 3. draft, check it repeats, write the HEP
# 4. review the YAML; stage the candidate (POST /api/staged-skills) and run the A/B experiment
make harness-proposal-outcome PROPOSAL=HEP-2026-002 \
     EXPERIMENT=hep-2026-002-verify-changes-v3-bonsai # 5. append what happened
```

- **Step 3 refuses** when the evidence has fewer than two sibling runs (the same
  `condition_hash` and case), or when fewer than half of them show the symptom.
  `SKIP_REPRODUCTION=1` drafts from a single run, for exploration only.
  `FORCE=1` writes the proposal anyway.
- **Step 5 reads the experiment over the lab API**, never the database. It appends a
  result and never replaces one, so measuring the same attempt on another model adds
  a second outcome.

## What a proposal holds

An abbreviated excerpt of `HEP-2026-002.yaml`. The fields marked `# new` are added by
ADR-0108 and ADR-0109.

```yaml
proposal_id: HEP-2026-002
status: rejected                         # new states: validated, rejected, inconclusive
problem_id: PRB-2026-001                 # new: several attempts share a problem
problem_name: scope drift and verification thrash
validation:
  suggested_cases: [tetris-v2]
  success_criteria:                      # the prediction, written before measuring
  - {metric: objective_passed, operator: eq, value: true}
  - {metric: total_tokens,     operator: lt, value: 5000000}
  - {metric: duration_min,     operator: lt, value: 20}
reproduction:                            # new: checked before the HEP was written
  runs: [tetris-v2-K-054, tetris-v2-K-066]
  symptom_runs: [tetris-v2-K-054, tetris-v2-K-066]
  reproduces: true
outcomes:                                # new: appended, never replaced
- experiment_id: hep-2026-002-verify-changes-v3-bonsai
  executor_model: gateway/lmstudio-bonsai-27b-svr-ubt-1
  criteria:
  - {metric: objective_passed, baseline: false, observed: false,   met: false}
  - {metric: total_tokens,     baseline: null,  observed: 2247799, met: true}
  - {metric: duration_min,     baseline: 13.66, observed: 19.35,   met: true}
  cases: [{case_id: tetris-v2, change: unchanged}]   # 2/3 passed in both arms
  verdict: rejected
  reason: missed objective_passed; could not compute total_tokens
```

A rejected proposal is never deleted. It stays on disk as a failed attempt, so the
next draft does not propose it again.

The draft is grounded in the evidence before the check runs:

- the prompt names the case;
- it shows the values the lab recorded for the evidence run;
- it defines `steps` as continuation sessions, not turns;
- it offers only the metrics that run artifacts record.

After the model answers, `normalize_draft` cuts run ids back to case ids and drops
any criterion on a metric that is never recorded.

## How the verdict is decided

The rules apply in this order, and the first one that matches decides. Quality comes
first ([ADR-0086](../adr/0086-pruning-never-trades-quality-for-a-smaller-harness.md)):
a change that breaks a case is rejected even if it is cheaper.

| # | Question | Verdict |
|---|---|---|
| 1 | Did a case go from passing to failing? A case passes for an arm only when every repetition passes. | rejected |
| 2 | Did a case go from failing to passing? A missed prediction is still noted in the reason. | validated |
| 3 | Did the candidate miss a prediction that both arms recorded? A known miss outranks a metric that could not be computed. | rejected |
| 4 | Is a value missing for checking a prediction? | inconclusive |
| 5 | Does the candidate meet a prediction the control missed? | validated |
| 6 | Did the control already meet every prediction? | inconclusive |

### Which runs count

- **Count:** `completed`, and `awaiting_manual_score` (validated, with the rubric score
  still pending).
- **Count as not passed:** runs the case stopped for being too slow or for hitting
  its time limit, stalled runs, and runs that failed on the agent's own error. These
  are results about the agent
  ([ADR-0080](../adr/0080-a-long-run-shows-its-progress-and-asks-before-it-is-cut.md)).
  If such a run wrote no `usage.json`, its wall time comes from the run row.
- **Left out:** lab failures (endpoint down, lease lost, executor error) and
  cancelled runs. They measured nothing about the agent.

Dropping the runs that were cut for being slow would hide exactly the runs that show
a thrash problem.

## The first three cycles

All three cycles ran on `tetris-v2`, with 3 runs per arm. All three attempts belong
to PRB-2026-001.

| Proposal | Model | Change measured | Reproduced | Result | Verdict |
|---|---|---|---|---|---|
| HEP-2026-001 | Claude Haiku 4.5 | `verify_changes-v2`: "done means stop" | not checked (predates ADR-0109) | The control already stopped at 2 sessions. Cost per run fell from $0.42 to $0.32. | inconclusive |
| HEP-2026-002 | Bonsai 27B | `verify_changes-v3`: diagnose before retrying a failing check | 2/2 | Objective passed 2/3 in both arms. Finished candidate runs used 0.8–7.4M tokens; finished control runs used 0.35–0.54M. | rejected |
| HEP-2026-003 | Bonsai 27B | No rewrite, only asking for `verify_changes` | 3/3 | Objective went from 0/3 to 2/3, but median time rose from 67 to 110 min. | rejected |

None of these changes is ready for the template. What the cycles taught:

- **One run is an anecdote.** The Haiku evidence drifted for 10 sessions, and none
  of the 3 control runs did. That gap is why ADR-0109 exists.
- **Asking for the skill under test is itself a treatment.** In a refine
  experiment the control is the evidence condition *plus* the instruction to use
  the skill. A rewrite has to beat that, not the evidence.
- **The memory needs the control-versus-evidence gap.** The proposer read both
  earlier attempts and still re-proposed a rejected idea in new words. The most
  telling number in the three cycles, how much the control improved on the
  evidence, is not recorded yet.

## Limits

- Three runs per arm support a judgement, not a validation. The lab says so on
  every experiment.
- A run the case cuts for being too slow writes no token count. A token prediction
  then has no value for the slowest arm.
- The reproduction check judges the draft by its own criteria, so a poorly chosen
  criterion can still pass. The reviewer still reads the YAML before measuring.

Back to the [harness lifecycle](README.md) ·
[improve the template](../journey-improve-the-template.md).

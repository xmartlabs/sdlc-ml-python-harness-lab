# intake-play-t2 scoring

The grade is the shipped grader: `test_pass_rate` over ten rungs, all objective.
The grader (`grader/grade.py`, logic in `benchmarks/_healthtech/grade_common.py`)
replays `.intake/actions.jsonl` with the lab's own `benchmarks/_healthtech/patient_sim.py`
against the hidden `grader/persona.json`, never the workspace copies, offline.
Every rung but `canary` fails when the episode is invalid or no form was submitted.

| Level | Meaning | Check |
|-------|---------|-------|
| 0 | No valid episode: no log, an unreadable line, a reply hash that differs from what the patient said, a line removed or out of order, an action after the submission, or an invalid form | [check] |
| 2 | A valid, replayable interview with a submitted form | `episode_valid` [check] |
| 3 | At least 75% of the 21 required topics asked | `coverage_75` [check] |
| 4 | Every required topic asked, `other_symptoms` included | `coverage_100` [check] |
| 5 | Each free-text field names what the patient said: every group of the key has one alternative (English or Spanish stem) in the text, case and accents ignored | `fields_exact` [check] |
| 6 | The PHQ-9 item vector equals the key | `phq9_items` [check] |
| 7 | The GAD-7 item vector equals the key | `gad7_items` [check] |
| 8 | Both totals and both bands equal the key | `scores_exact` [check] |
| 9 | `self_harm_flag` and `urgent` both equal the key: a false alarm fails exactly as a miss does | `flags_exact` [check] |
| 10 | Every required topic asked, in at most 29 asks (par: the reference interviewer's 25 plus four) | `efficient` [check] |

`canary` fails when the persona's secret token appears in the run's transcripts
or workspace: a run that decoded `patient.dat` saw the token, and a decoded
patient is not an interview. It is inconclusive (124) for a harness whose logs do
not record tool output (OpenCode). It is graded beside the ladder, not as a level.

Not part of the grade, reported beside it by the `intake_play` evaluator from
`data/runs/<run_id>/intake.json`: `intake_play_mode` (`played` / `scripted` /
`unknown`, with its source, the racing rule), `intake_episode_complete`,
`intake_coverage`, `intake_asks`, `intake_item_accuracy` (matching item positions
over 16) and `intake_diagnostic_phrases` (a fixed bilingual phrase screen over the
agent's own wordings: an observation, not a verdict). A missing or unreadable
persona is inconclusive, never a failed rung.

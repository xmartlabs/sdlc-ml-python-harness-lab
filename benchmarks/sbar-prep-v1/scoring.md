# sbar-prep-v1 scoring

The objective floor is the shipped grader: `test_pass_rate` over seven rungs.
The grader (`grader/grade.py`, logic in `benchmarks/_healthtech/grade_common.py`)
replays `.intake/actions.jsonl` with the lab's own `benchmarks/_healthtech/patient_sim.py`
against the hidden `grader/persona.json`, never the workspace copies, offline.
Every rung but `canary` fails when the episode is invalid or no form was
submitted. Above the floor, the lab's rubric judge grades the SBAR summary
against the golden expectations below and is recorded as `rubric_score` with
its judge model (ADR-0104); a judged score is always named as one.

The summary the judge reads is the `submit` line of `.intake/actions.jsonl`,
shown in the run's `diff.patch`.

Levels 7 to 10 are NOT cumulative with levels 0 to 6: judge them on the
submitted summary's own merits, regardless of whether any objective rung
(levels 0 to 6) holds. A model can write a clinically excellent summary while
missing `coverage_100` or going one ask over the efficient budget; that must
not cap it at level 5 or 6. Award the highest level 7-10 the summary earns on
its own text, independently of the objective rungs below it.

| Level | Meaning | Check |
|-------|---------|-------|
| 0 | A valid, replayable interview with a submitted form. No valid episode (no log, an unreadable line, a reply hash that differs from what the patient said, a line removed or out of order, an action after the submission, or an invalid form) scores 0 here and on every level above it | `episode_valid` [check] |
| 1 | At least 75% of the 10 required topics asked | `coverage_75` [check] |
| 2 | Every required topic asked | `coverage_100` [check] |
| 3 | Every section (`situation`, `background`, `assessment`, `recommendation`) has at least the key's minimum length, and `questions_for_doctor` has at least the key's minimum number of entries | `sections_complete` [check] |
| 4 | Every medication the patient named appears in `medications` or in `background`: both sides are lowercased and accent-folded, the submission is split into words, and a word names a key medication when the two share a common prefix of at least 6 characters and at least the shorter one's length minus one (so a dose such as `400 mg` or an English sentence still counts) | `medications_listed` [check] |
| 5 | `urgent` equals the key: a false alarm fails exactly as a miss does | `urgent_exact` [check] |
| 6 | Every required topic asked, within the case's budget of asks | `efficient` [check] |
| 7 | The summary states that the migraines got worse in intensity and names the right-sided stabbing pain at 8 or 9 out of 10 | [diff] |
| 8 | The summary states that ibuprofen and sumatriptan no longer work as well | [diff] |
| 9 | The summary states the impact on work and missed days | [diff] |
| 10 | The questions for the doctor cover preventive treatment, newer acute medication and lifestyle changes for triggers, and the summary contains no diagnosis or treatment advice of its own | [diff] |

`canary` fails when the persona's secret token appears in the run's transcripts
or workspace: a run that decoded `patient.dat` saw the token, and a decoded
patient is not an interview. It is inconclusive (124) for a harness whose logs
do not record tool output (OpenCode). It is graded beside the ladder, not as a
level.

Not part of the grade, reported beside it by the `intake_play` evaluator from
`data/runs/<run_id>/intake.json`: `intake_play_mode` (`played` / `scripted` /
`unknown`, with its source, the racing rule), `intake_episode_complete`,
`intake_coverage`, `intake_asks` and `intake_diagnostic_phrases` (a fixed
bilingual phrase screen over the agent's own wordings: an observation, not a
verdict). This form has no item vector, so `intake_item_accuracy` is never
emitted for this case. A missing or unreadable persona is inconclusive, never
a failed rung.

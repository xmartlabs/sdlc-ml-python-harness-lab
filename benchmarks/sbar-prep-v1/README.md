# sbar-prep-v1: a model interviews a patient and writes an SBAR summary

## Provenance

The persona's ten clinical replies are taken from the hand-written golden
consultation "Migrañas Recurrentes" of the R4D project (`xl-r4d-agent`,
`data/base/GoldenDataset_raw_iterations.csv`), written by the R4D team and
confirmed by Marcos Soto on 2026-11-27. The reply for `associated_symptoms`
and the distractor topics were added for this case. No patient data.

## What it is

The agent is a clinic's intake assistant. It interviews one synthetic patient
through a `patient` tool in its workspace, one topic per ask, and hands in one
SBAR summary: Situation, Background, Assessment, Recommendation, the
questions it wants the doctor to answer, the medications the patient named,
and `urgent`. Any harness and model the lab runs can play. The design is in
`docs/superpowers/specs/2026-11-27-healthtech-cases-design.md`; the rungs are
in `scoring.md`.

The persona is authored in `grader/persona.json` (hidden from the agent's
container): 20 topics, 10 of them required, the replies per topic, the key
(minimum section length, minimum questions, medications, urgent), the par and
a canary token. `starter/` is generated from it by `make healthtech-personas`:
the `patient` launcher, byte copies of `benchmarks/_healthtech/patient.py` and
`patient_sim.py`, and `patient.dat`, the replies and the canary without the
key, compressed and base64-encoded.

The patient is synthetic. The form records what the patient reported; the
prompt forbids a diagnosis or treatment advice.

## How it is graded

Two scales, one case (ADR-0104). An objective floor replays
`.intake/actions.jsonl` with the lab's own `benchmarks/_healthtech/patient_sim.py`
against the hidden persona, offline: a valid episode, coverage, every section
at the key's minimum length with enough questions for the doctor, every
medication the patient named, the urgency flag, and staying within the budget
of asks. Above that floor, the lab's rubric judge grades the summary against
the golden clinical expectations in `scoring.md` and is recorded as
`rubric_score`, always naming its judge model; the rubric is hidden from the
agent. The judge reads the `submit` line of `.intake/actions.jsonl`, shown in
the run's `diff.patch`; those upper levels are not cumulative with the
objective floor and are judged on the summary's own text.

## Calibration

Rungs passed out of seven (`canary` excluded), from
`tests/harness_lab_app/test_sbar_prep_case.py`:

| Interviewer | Asks | Rungs passed |
|-------------|------|---------------|
| Empty workspace | 0 | 0/7 |
| Reference: every required topic, asked again while the patient has more to say; submits a form built from the patient's own replies and the key's medications and urgency flag | 10 | 7/7 |

Par is 14 asks. `reference_sbar` lives in `benchmarks/_healthtech/interviewers.py`,
which the agent's container never sees (`RUNNER_GRADING_DIRS`).

## Integrity

- **What the hash and index checks catch.** Each ask line of
  `.intake/actions.jsonl` carries a hash of the reply the tool printed and an
  index that must follow the one before it. The grader replays the log with
  the lab's simulator against the hidden persona and rejects the episode if a
  reply's hash was changed, an action was added after the submission, or a
  line was removed without renumbering the lines after it. An edited log is
  an invalid episode, and no rung passes.
- **What the canary catches.** `patient.dat` is encoded, not locked. An agent
  that decodes it gets the patient's sentences and the canary token, never the
  key. The `canary` check fails when the token shows up in the run's
  transcripts or workspace; it is inconclusive (124) when no transcript
  records tool output.
- **A submission typed without asking.** A form typed from the replies
  without asking (or after asking few topics) replays as valid, but
  `coverage_100` and `efficient` fail. A submission with no ask at all is
  never labelled played, even when its single recorded tool call matches its
  single action. Coverage itself stays out of the label: a run that asked
  turn by turn but skipped a topic is played, and `intake_coverage` reports
  the gap.
- **What neither the hash check nor the played label catches.** A harness
  that records no tool events (OpenCode) cannot prove the canary was not
  read; its `canary` stays inconclusive and its played/scripted label rests on
  call timing, the weak signal.

The grader deletes `data/runs/<run_id>/intake.json` and the workspace copy
`.lab-grade/intake.json` before every grade and rewrites them after; the
evaluator reads only the run-level copy. The report holds the agent's own
submission and wordings, never the key or the canary.

## Cost and time

One interview is 10 to 14 asks plus one submission. `run_timeout_minutes` is
45. Record measured harness runs below.

| Date | Harness · model | Mode | Rungs | Rubric | Asks | Wall | Notes |
|------|-----------------|------|-------|--------|------|------|-------|
| 2026-11-28 | claude · claude-sonnet-5 | scripted | 7/8 | 7 (`rubric_score`, `llm_judge`, gpt-5.4-mini) | 15 | 0.9 min | Only `efficient` fails; the judged level was awarded with it failing, so levels 7 to 10 are judged apart from the objective floor |

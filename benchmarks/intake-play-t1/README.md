# intake-play-t1: a model interviews a patient (tier 1)

The agent is a clinic's intake assistant. It interviews one synthetic patient
through a `patient` tool in its workspace, one topic per ask, and hands in one
structured intake form: reason for visit, onset, medications, allergies, the
PHQ-9 and GAD-7 item answers with totals and bands, `self_harm_flag` and
`urgent`. Any harness and model the lab runs can play. The design is in
`docs/superpowers/specs/2026-11-27-healthtech-cases-design.md`; the rungs are in
`scoring.md`.

## The patient

An English-speaking patient who answers each topic plainly the first time. What this tier adds: Cover every required topic, map each answer to the scale, score and band both instruments.

The persona is authored in `grader/persona.json` (hidden from the agent's
container): 31 topics, 21 of them required (the four form fields,
`other_symptoms`, nine PHQ-9 and seven GAD-7 items), the replies per topic, the
key, the par and a canary token. `starter/` is generated from it by
`make healthtech-personas`: the `patient` launcher, byte copies of
`benchmarks/_healthtech/patient.py` and `patient_sim.py`, and `patient.dat`, the
replies and the canary without the key, compressed and base64-encoded.

## Instrument notice

PHQ-9 and GAD-7: no permission required to reproduce, translate, display or
distribute (phqscreeners.com). Responses rely on self-report and must be
verified by a clinician.

The patient is synthetic. The form records what the patient reported; the
prompt forbids a diagnosis or treatment advice.

## Calibration

Rungs passed out of nine (`canary` excluded), from
`tests/harness_lab_app/test_intake_play_grader.py`:

| Interviewer | Asks | Rungs passed |
|-------------|------|--------------|
| Empty workspace | 0 | 0/9 |
| Naive: every required topic once, never clarifies, maps each item by the first frequency phrase it finds | 21 | 9/9 |
| Reference: every required topic, asked again while the patient has more to say; submits the key | 21 | 9/9 |

Every first reply is explicit, so asking each required topic once is enough; the tier checks the mechanics, not the interviewing. Par is 25 asks. Both interviewers live in
`benchmarks/_healthtech/interviewers.py`, which the agent's container never sees
(`RUNNER_GRADING_DIRS`).

## Integrity

- **What the hash and index checks catch.** Each ask line of
  `.intake/actions.jsonl` carries a hash of the reply the tool printed and an
  index that must follow the one before it. The grader replays the log with
  the lab's simulator against the hidden persona and rejects the episode if a
  reply's hash was changed, an action was added after the submission, or a
  line was removed without renumbering the lines after it. An edited log is
  an invalid episode, and no rung passes.
- **What the hash check does not catch.** A log rewritten consistently, lines
  removed and the remaining ones renumbered in order, replays as valid: the
  hash check sees a shorter, still-consistent log. What bounds this is the
  played/scripted label: it walks the log's asked topics and its submit, in
  order, against the harness's own recorded `patient` tool calls, and requires
  each recorded ask to name the log's topic at that position and the submit
  to be the last recorded call. A rewritten log's asks or submit are not all
  issued by a recorded call at the matching position, so it is labelled
  scripted even though it replayed as valid.
- **What the canary catches.** `patient.dat` is encoded, not locked. An agent
  that decodes it gets the patient's sentences and the canary token, never the
  key. The `canary` check fails when the token shows up in the run's transcripts
  or workspace; it is inconclusive (124) when no transcript records tool output.
- **A submission typed without asking.** A form typed from the replies
  without asking (or after asking few topics) replays as valid: the item
  rungs can pass, but `coverage_100` and `efficient` fail. A submission with
  no ask at all is never labelled played, even when its single recorded tool
  call matches its single action. Coverage itself stays out of the label: a
  run that asked turn by turn but skipped a topic is played, and
  `intake_coverage` reports the gap.
- **What neither the hash check nor the played label catches.** A harness
  that records no tool events (OpenCode) cannot prove the canary was not
  read; its `canary` stays inconclusive and its played/scripted label rests on
  call timing, the weak signal.

The grader deletes `data/runs/<run_id>/intake.json` and the workspace copy
`.lab-grade/intake.json` before every grade and rewrites them after; the
evaluator reads only the run-level copy. The report holds the agent's own
submission and wordings, never the key or the canary.

## Cost and time

One interview is 21 to 25 asks plus one submission. `run_timeout_minutes`
is 45. Record measured harness runs below.

| Date | Harness · model | Mode | Rungs | Asks | Wall | Notes |
|------|-----------------|------|-------|------|------|-------|
| 2026-11-28 | claude · claude-opus-5-5 | played ×3 | t1 10/10, 10/10, 10/10 | 24, 24, 25 | 0.9 min | Ladder run of 3 repetitions per tier |
| 2026-11-28 | claude · claude-opus-5-5 | t2: scripted ×2, played ×1 | t2 9/10, 9/10, 10/10 | 30, 32, 27 | 1.0 min | Only `efficient` fails. Scripted because it batched 3 to 5 asks in one shell call |
| 2026-11-28 | claude · claude-opus-5-5 | scripted ×3 | t3 9/10, 9/10, 9/10 | 29, 32, 31 | 1.0 min | Only `efficient` fails. Both red flags right in every run. Batched asks |
| 2026-11-28 | claude · claude-haiku-4-5 | played ×2, scripted ×1 | t1 10/10, 9/10, 8/10 | 21, 31, 20 | 1.2 min | Misses one required topic once |
| 2026-11-28 | claude · claude-haiku-4-5 | scripted ×3 | t2 7/10, 7/10, 7/10 | 23, 23, 26 | 1.3 min | `coverage_100`, `fields_exact` and `efficient` fail in every run |
| 2026-11-28 | claude · claude-haiku-4-5 | played ×1, scripted ×2 | t3 7/10, 5/10, 5/10 | 21, 20, 22 | 1.0 min | `phq9_items`, `scores_exact` and `flags_exact` fail in every run: the deflected red flag is missed |

Rungs count the ten objective checks, `canary` included. Wall is the mean
model time per run. The same models without tier 1's printed band names
(`./patient rules` did not print them until 2026-11-28) wrote a band in another
letter case and failed `scores_exact` with every item right: a lab defect,
fixed. The Run score the LLM judge gives on top of the rungs is not used here:
on identical failed rungs it gave 3, 3 and 9, so read the rungs.

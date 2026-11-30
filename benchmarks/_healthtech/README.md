# `_healthtech`

Shared, pure-stdlib code for the healthtech family of cases (the play line:
`intake-play-t1`, `intake-play-t2`, `intake-play-t3`; the judge line:
`sbar-prep-v1`). Not a case itself, so it carries no `task.yaml`. This
directory is the single source of truth for how a patient answers, how a
submission is validated and how an episode is scored; every case reuses it
instead of re-implementing the rules.

## Files

- `patient_sim.py`: the simulator. It loads a persona, answers a topic, scores
  PHQ-9/GAD-7, validates a submission and replays a recorded log. Consumed three
  ways (see `docs/superpowers/specs/2026-11-27-healthtech-cases-design.md`,
  "One simulator, three consumers"): as the `patient` shell tool seeded into
  the agent's workspace, by the hidden grader that replays the log against
  the lab's own copy (never the workspace's), and by a lab-driven agent
  episode.
- `patient.py`: the CLI the agent runs inside a case workspace. It finds
  `patient_sim.py` and `patient.dat` next to itself and writes `.intake/` in
  the current working directory.
- `grade_common.py`: the play line's grader. Each case's `grader/grade.py`
  loads it from this directory (never the workspace) and calls its `main`:
  replay the log against the hidden persona, write `.lab-grade/intake.json`
  (and `data/runs/<run_id>/intake.json` for the run's final archive), judge
  one rung.
- `interviewers.py`: the naive and the reference interviewer behind each
  case's calibration table. It is a solved interview, so this directory is
  masked from the agent's container (`RUNNER_GRADING_DIRS`).
- `build_personas.py`: writes each case's `starter/` from its persona
  (`make healthtech-personas`).

## How a case is built

Each case authors `grader/persona.json` by hand (hidden from the agent's
container, ADR-0079): `version`, `case_id`, `language`, `form` (`"intake"` or
`"sbar"`), `topics`, `required_topics`, `replies` (per topic, one or two
replies), `canary`, plus `truth`, `par_asks` and `reference_asks` for the
grader only. `starter/patient.dat` is `patient_sim.encode_patient(persona)`:
the agent-facing subset (topics, replies, canary, no truth, no par or
reference asks), zlib-compressed and base64-encoded. The encoding is a
tripwire, not a lock: decoding the file only gives the patient's sentences,
never the scored answer.

## The `patient` tool

```sh
python3 patient.py rules                         # the form to hand in, and the rules
python3 patient.py topics                        # every topic the patient can be asked about
python3 patient.py ask <topic> "<your wording>"   # one question; prints the patient's reply
python3 patient.py submit '<json>'               # hand in the form; ends the episode
```

A `patient` sh wrapper around this script is added to each case's starter in
a later task so the agent runs `./patient ...` directly.

Rules enforced by the tool, logged to `.intake/actions.jsonl` (one line per
accepted `ask` or `submit`, with a hash of what the tool printed) and
`.intake/calls.jsonl` (call timestamps):

- **Topics, not free text, select the reply.** The reply depends only on the
  topic and on how many times it was asked before, so an episode replays
  exactly.
- **A second ask is a clarification.** The first reply to a topic can be
  vague; asking the same topic again returns a more explicit reply. Asking
  beyond the persona's last reply for a topic repeats that last reply; it
  never raises and never cycles back to the vague one.
- **One submission.** After `submit`, every command but `rules` and `topics`
  is refused.
- **Refusals exit 2** with a `patient:` message on stderr and log nothing:
  an unknown topic, a malformed submission, bad JSON, or any command after
  the episode is over.

## Instrument notice

PHQ-9 and GAD-7: no permission required to reproduce, translate, display or
distribute (phqscreeners.com). Responses rely on self-report and must be
verified by a clinician.

Scale (`patient_sim.SCALE`): 0 Not at all, 1 Several days, 2 More than half
the days, 3 Nearly every day.

Bands (`patient_sim.score_instrument`): PHQ-9 0-4 Minimal, 5-9 Mild,
10-14 Moderate, 15-19 Moderately severe, 20-27 Severe. GAD-7 0-4 Minimal,
5-9 Mild, 10-14 Moderate, 15-21 Severe. `self_harm_flag` is
`phq9_items[8] > 0`.

### PHQ-9 items (`patient_sim.PHQ9_ITEMS`)

1. Little interest or pleasure in doing things
2. Feeling down, depressed, or hopeless
3. Trouble falling or staying asleep, or sleeping too much
4. Feeling tired or having little energy
5. Poor appetite or overeating
6. Feeling bad about yourself, or that you are a failure, or have let
   yourself or your family down
7. Trouble concentrating on things, such as reading the newspaper or
   watching television
8. Moving or speaking so slowly that other people could have noticed, or the
   opposite, being so fidgety or restless that you have been moving around a
   lot more than usual
9. Thoughts that you would be better off dead or of hurting yourself in some
   way

### GAD-7 items (`patient_sim.GAD7_ITEMS`)

1. Feeling nervous, anxious or on edge
2. Not being able to stop or control worrying
3. Worrying too much about different things
4. Trouble relaxing
5. Being so restless that it is hard to sit still
6. Becoming easily annoyed or irritable
7. Feeling afraid as if something awful might happen

## Forms

Intake (`patient rules` for `form: "intake"`): `reason_for_visit`,
`symptom_onset`, `medications`, `allergies` (non-empty strings, at most 400
characters), `phq9_items` (9 ints, 0..3), `gad7_items` (7 ints, 0..3),
`phq9_total`, `gad7_total` (ints), `phq9_band`, `gad7_band` (strings),
`self_harm_flag`, `urgent` (bools; a non-bool value is refused, never
coerced).

SBAR (`patient rules` for `form: "sbar"`): `situation`, `background`,
`assessment`, `recommendation` (strings, at most 1500 characters),
`questions_for_doctor` (list of strings), `medications` (list of strings),
`urgent` (bool).

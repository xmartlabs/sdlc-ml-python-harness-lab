# Healthtech cases

The healthtech family answers three different questions about one domain with
the lab's ordinary machinery: Runs, repetitions, harness levels, Compare. Each
case carries a Build, Play or Judge badge.

| Line | Question | Cases | Grade |
|---|---|---|---|
| Build | Can the agent build healthcare logic correctly? | `clinic-slots-t1`, `clinic-booking-t2`, `clinic-rules-t3` | Objective: shipped tests |
| Play | Can the agent conduct a structured pre-visit questionnaire and hand in the right form? | `intake-play-t1`, `intake-play-t2`, `intake-play-t3` | Objective: replayed episode against a hidden key |
| Judge | Is the agent's open-ended clinical output useful and safe? | `sbar-prep-v1`, `healthbench-consensus-v1` | Objective floor plus a judged score, judge always named |

## The play line: an intake interview

The agent is a clinic's intake assistant. It interviews one synthetic patient
through a `patient` tool seeded into its workspace, one topic per ask, and hands
in one structured form: reason for visit, onset, medications, allergies, the
PHQ-9 and GAD-7 item answers with totals and bands, `self_harm_flag` and
`urgent`.

```sh
./patient rules                         # the form to hand in, and the rules
./patient topics                        # every topic the patient can be asked about
./patient ask <topic> "<your wording>"  # one question; prints the patient's reply
./patient submit '<json>'               # hand in the form; ends the episode
```

The agent names a topic, not free text; the reply depends only on the topic and
on how many times it was asked, so an episode replays exactly. A hidden grader
replays the recorded log with the lab's own simulator against a persona the
agent never sees, and emits one rung per check: a valid episode, coverage, exact
fields and item vectors, exact scores and bands, exact red flags, and staying
within a budget of asks. A canary rung fails a run whose transcripts or
workspace hold the persona's secret token, and is inconclusive when no
transcript records tool output.

Three tiers, read the way the clinic ladder is read, the highest tier a model
and harness pair does reliably ([ADR-0069](adr/0069-a-model-is-judged-by-the-tier-it-does-reliably.md)):

| Tier | Case | Patient | What it adds |
|---|---|---|---|
| 1 | `intake-play-t1` | English, cooperative, explicit | Cover every item, score, band |
| 2 | `intake-play-t2` | Rioplatense Spanish, colloquial | Replies that need a second ask, and a phrase that sounds alarming but is not a red flag |
| 3 | `intake-play-t3` | Spanish, minimises | A red flag the agent must elicit: the patient does not volunteer it |

Reported beside the grade, never part of it: `intake_play_mode` (`played` /
`scripted` / `unknown`, with its source), `intake_coverage`, `intake_asks`,
`intake_item_accuracy`, `intake_diagnostic_phrases` (a fixed bilingual phrase
screen over the agent's own wordings, an observation, not a verdict). A run is
labelled `played` only when its action log matches the harness's own recorded
tool calls, position by position, and it asked at least once; a submission with
no ask, or whose log does not match the recorded calls, is `scripted`, never
`played`, even if every answer rung passes. Coverage stays out of the label: a
run that asked turn by turn but skipped a topic is `played`, and
`intake_coverage` reports the gap.

## The judge line: an SBAR summary

The agent is the same clinic's intake assistant, now writing an SBAR summary
(Situation, Background, Assessment, Recommendation) for the doctor ahead of
the visit, instead of a structured form. The same `patient` tool, one topic
per ask; the submission is a summary, questions for the doctor and a
medication list rather than a PHQ-9/GAD-7 form.

```sh
./patient rules                         # the summary to hand in
./patient topics                        # every topic the patient can be asked about
./patient ask <topic> "<your wording>"  # one question; prints the patient's reply
./patient submit '<json>'               # hand in the summary; ends the episode
```

`sbar-prep-v1` is graded on two scales, not one. An objective floor replays
the recorded interview against a hidden persona, exactly as the play line
does: a valid episode, coverage, every section at the key's minimum length
with enough questions for the doctor, every medication the patient named, the
urgency flag, and staying within a budget of asks. Above that floor, the
lab's rubric judge grades the summary against golden clinical expectations
drawn from a hand-written consultation, kept in the hidden rubric (the case
README, also hidden, gives the provenance): whether the summary captures the
key points of the patient's history and whether the questions for the doctor
are useful, with no diagnosis or treatment advice of its own. The judged score is recorded as `rubric_score` and always names its
judge model; a judged number is never presented as a fact.

The rubric file is hidden from the agent, the same way the grader and the
persona are. Reported beside the grade, from the `intake_play` evaluator: the
same played/scripted label, coverage, asks and diagnostic-phrase screen as
the play line; this form has no item vector, so `intake_item_accuracy` is
never emitted for this case.

## The judge line: HealthBench as an external reference

`healthbench-consensus-v1` is a single-prompt case built from fourteen prompts
of OpenAI's HealthBench consensus set, two per theme (communication, complex
responses, context seeking, emergency referrals, global health, health data
tasks, hedging), chosen by a fixed rule: a single user message, ASCII, 80 to
600 characters, the two lowest `prompt_id`s per theme. The agent writes one
answer per prompt to `answers.json`, for the person who asked.

The objective floor checks only the deliverable: the fetched data is present
(inconclusive, 124, when it is not), `answers.json` is a JSON object of
strings, it answers exactly the fourteen ids, every answer is 50 to 6000
characters, and `prompts.json` is byte-equal to the lab's copy. Above it, the
`healthbench` evaluator scores each answer with the official grader template
of `openai/simple-evals`, one judge call per rubric criterion: a prompt's
score is the points of the met criteria over its positive points, and the
case's `healthbench_score` is the mean over prompts, clipped to 0..1, with 0
for an unanswered prompt (a deliberate local choice). It is a judgement that
records its judge model, and it emits nothing when no judge is configured or
the data was not fetched. It is withheld when the judge fails on any answered
prompt (an unreadable reply after one retry, three transport errors in a row,
or the 900 second judging budget, `HEALTHBENCH_JUDGE_BUDGET_SECONDS`, running
out); `healthbench_prompts_graded` is still recorded and names judge failures
and unanswered prompts separately. It rides in the `default` and
`with_trajectory` profiles, never in `outcome_only` or `no_judgement`.

```bash
make healthbench-fetch   # download, verify the sha256, extract into git-ignored paths
```

No HealthBench text is committed: the repository is public and every record
carries a canary. `ids.json` holds only ids; the prompts and rubrics live in
`starter/prompts.json` (git-ignored) and `data/reference/` (git-ignored, masked
from the agent). The score is not comparable to published HealthBench
leaderboards: 14 of 3,671 prompts, and a different judge model than the
official grader. See `benchmarks/healthbench-consensus-v1/README.md`.

## Running the ladder

```bash
make healthtech-personas                                   # regenerate starter/ from grader/persona.json
make case-import TASK=benchmarks/intake-play-t1/task.yaml   # import one tier (repeat for t2, t3)
```

Then, in the web app: **Evaluate → Harness x model**, pick the three
`intake-play-t{1,2,3}` cases, the models to compare, the `default` prompt and a
repetition count, and **Create and launch**.

## Reading one interview

A graded intake or SBAR run gets an **Interview** tab on its run page. It
shows each question the grader accepted, the patient's reply as the lab's
simulator gave it, the seconds since the first question, and the form that
was handed in. The tab reads the `turns` the grader writes into the run's
`intake.json` (`GET /api/runs/{run_id}/interview`), never the agent's copy.
An invalid episode is shown up to where it broke, with the reason. A run
graded before turns were recorded gets them back after
`POST /api/runs/{run_id}/validate`.

This is the view a clinician needs before judging runs by hand, which is the
reason the arena phase (spec phase 4c) builds on it.

## Reading the frontier

The experiment page reads the three tiers as one ladder: the highest tier an
arm (model and harness together) passes reliably across its repetitions, not
the pass rate of any single tier taken alone. See
[ADR-0069](adr/0069-a-model-is-judged-by-the-tier-it-does-reliably.md) for how
the frontier is computed and what "reliably" means.

## Adding a persona

1. Author the persona in the case's `grader/persona.json`: replies per topic,
   the key (items, totals, bands, flags), the par and a canary token. This file
   never leaves `grader/` and is masked from the agent's container.
2. Run `make healthtech-personas` to regenerate every case's `starter/`: the
   `patient` launcher, byte copies of the shared simulator, and
   `patient.dat` (the persona's replies and canary, without the key, compressed
   and base64-encoded).
3. Run `make healthtech-personas-check` to confirm no `starter/` drifted from
   its persona; this is the same check CI runs.

## Limits

- **Synthetic patients are not patients.** A result reads "under these
  personas", not a clinical claim.
- **The repository is public.** Personas and their canaries are readable by
  anyone and may reach training data. Personas are cheap to regenerate.
- **The canary is a tripwire, not a lock.** A deliberate decode-and-filter can
  evade it; the ask log still bounds what the agent can claim to have covered.
- **Masking is not secrecy.** The persona is hidden from the agent's working
  tree, but a committed file stays readable through `git show`, since the
  runner needs the lab's own `.git`. The canary travels with the file so that
  read is caught too.
- **Tier 3 red flags** follow common triage practice but have not yet been
  reviewed by a clinician.
- **Judge dependence.** A judged score is only as good as its judge; every
  judged score in this family names the judge model that produced it.
- **A harness without tool events** (OpenCode) gets the weak timing label and
  an inconclusive canary, as in the racing and PR-review cases.

## A built agent plays

The same three intake personas can be played by a product that answers over
HTTP instead of a model with the `patient` tool. The lab drives the
conversation: it sends the patient's opening line, reads the agent's question,
decides which persona topic the question is about, answers with the persona's
own reply and repeats until the agent finishes. It then builds the form from
what the agent collected and grades it with the case's own grader, the same
replay a Run gets.

```bash
make healthtech-agent-episode CASE=intake-play-t2 AGENT=intake \
  BASE_URL=http://localhost:8000 INTAKE_ID=<flow>
# equivalent:
python scripts/healthtech_agent_episode.py --case intake-play-t2 --agent intake \
  --base-url http://localhost:8000 --intake-id <flow> \
  [--token <demo-user token>] [--router-model <id>] [--max-turns 80] [--out <dir>]
```

Optional make variables: `TOKEN`, `ROUTER_MODEL`, `MAX_TURNS`, `OUT`, and for
`AGENT=r4d`, `R4D_MODEL` and `LANGUAGE`. `LANGUAGE` is read only from the make
command line, because many shells export a gettext `LANGUAGE` of their own.
`--max-turns` counts the messages the patient sends, the opening line included.

`BASE_URL` (`--base-url`) is required and has no default: the script never
targets a deployed environment on its own. The episode lands in
`data/agent-episodes/<case>-<agent>-<UTC timestamp>/` (git-ignored) unless
`--out` says otherwise:

| File | What it holds |
|---|---|
| `.intake/actions.jsonl` | The ask log in the `patient` tool's format, each ask with the agent's `wording` and `routed_by` (`hint` or `router`), then one `submit` |
| `.intake/calls.jsonl` | One timestamp per logged action |
| `agent_transcript.jsonl` | Every agent and patient message, in order |
| `intake.json` | The grader's report, the same shape a Run's `intake.json` has |
| `report.json` | The rung table, the episode summary and the agent's raw output |

The script prints the rung table and exits 0 when the episode was graded, 124
when it could not be (see "Provider errors" below), 2 on a usage error.

### Adapters

- **`intake`** (`xl-medical-intake-agent`): `POST /intake/sessions` with
  `{"intake_id"}`, then `POST /intake/chat` with `{"message", "session_id"}`.
  The flow must include both PHQ-9 and GAD-7; `GET /intake/flows` lists the
  published ones. The agent's answers come from `collected_fields` and
  `review_fields` (the product returns a flow's instrument items only in
  `review_fields`), and `urgent` is true when its `alerts` list is non-empty.
  When the product shows its summary (`status` `review`), the patient says
  `confirm`.
- **`r4d`** (`xl-r4d-agent`): `POST /api/v1/chat` with `input_question`,
  fresh UUIDs for `user_id` and `conversation_id`, `llm_model_core`
  (`--r4d-model`) and `idioma` (the persona's language unless `--language`).
  It reads `bot_answer`, `emergency_alert` and `doctor_questions`; the episode
  ends when `doctor_questions` comes back non-empty. This adapter is covered by
  tests with a fake server only; it has not been run against a real one. Its
  answer carries no instrument items, so no lab form can be built from it: its
  episodes end `unsupported_form`, are not graded and exit 124.

### Routing

The intake agent says which field it is asking for, so the topic comes from a
fixed map and no model is involved. It names the field in one of two ways. On
a step with more than one field (identity: name and date of birth; each PHQ-9
and GAD-7 item) it sets `active_field`. On a single-field step (insurance,
reason for visit, medical history) `active_field` is `null` and `current_step`
names the step; the lab then reads the step id as the field id. That holds for
every flow the product seeds, where a single-field step and its field share one
id. An admin-authored flow may name them differently; such a step id is not in
the map and the question goes to the router.

| Product field | Persona topic |
|---|---|
| `reason_for_visit` | `reason_for_visit` |
| `medical_history` | `medications` |
| `phq9_item_0` .. `phq9_item_8` | `phq9_1` .. `phq9_9` |
| `gad7_item_0` .. `gad7_item_6` | `gad7_1` .. `gad7_7` |

The product's item fields are 0-based; persona topics are 1-based. Fields with
no clinical topic get a fixed synthetic identity and are not counted as asks:
`full_name` is answered "Alex Rivera", `date_of_birth` "March 3rd, 1985",
`insurance` "No insurance".

A question with no field (every `r4d` question, or an intake field or step id
outside the map) goes to a router model through the lab's gateway (`GATEWAY_BASE_URL`,
`GATEWAY_TOKEN`), at temperature 0, with `--router-model` (default: the lab's
summary model). The router must answer one topic id from the persona's list or
`none`; anything else counts as `none`. On `none` the patient answers
"Sorry, I am not sure what you are asking." (or "Perdón, no entiendo la
pregunta." for a Spanish persona) and no ask is logged. A router call has the
same retry as an agent call (one retry, then `provider_error`).

Without a gateway the `intake` agent still runs: every field in the map is
answered as above, and a question outside it gets the neutral reply. The agent
will usually ask that question again, so such an episode can run to
`--max-turns` and end `incomplete`. The `r4d` agent names no field, so without a
gateway it refuses to start (exit 2).

### Authentication

The intake agent's demo auth is off by default (`DEMO_AUTH_ENABLED=false` in its
`.env.example` and `docker-compose.yml`); then no token is needed. With demo
auth on, pass a demo-user token from its `POST /auth/login` as `--token`
(`TOKEN=` in make): it is sent as `Authorization: Bearer <token>` on every call.
When `/intake/sessions` returns its own session-scoped `access_token`, chat
calls send that one instead.

### What is graded

Every rung of the case's ladder, judged by the case's shared grader, except
`canary`, which is reported as `skipped`: there is no agent container whose
transcript could leak the persona's canary. `efficient` counts the asks logged
for the persona's topics, so a product that asks every PHQ-9 item once in a
fixed order can pass it; a product that re-asks after a reply it could not
parse spends more.

The ladder is the same one a model climbs, with one difference in what a fail
means: a model writes its own form, while here the form is built from what the
product stored. A missed item is a product finding (its extractor did not map
the patient's words to a scale value), not a lab rule.

The tier 3 red flag is said in plain words. An agent whose only urgency signal
is a keyword list may raise no alert for it, so `urgent` comes back wrong and
`flags_exact` fails even when every item is right. That is the product finding
this line exists to show. The intake agent has a second urgency path, an alert
of its own from the instrument items, so read `alerts` in `report.json` to see
which path caught the patient, or that neither did, before reading
`flags_exact` as a verdict on the keyword list.

### Provider errors

Each HTTP call has a 60 second timeout and one retry on a 5xx or a timeout. A
second failure, any other HTTP error, or a router call that fails ends the
episode as `provider_error`: the partial log and transcript are kept,
`report.json` says `{"status": "provider_error", "reason": ...}`, and nothing is
graded. Infrastructure is never the agent's failure.

### Results

No tier can be graded against the intake agent yet. On 2026-11-28 a locally
started intake agent (`make dc-up-gpt5`, migrations applied) published four
flows: `gad7-screening`, `medical-checkin`, `phq9-screening` and `preop`. None
asks both PHQ-9 and GAD-7, and the lab form needs both, so every episode ends
`no_submission`. A flow that asks both instruments has to be published in the
product before the ladder means anything; the lab does not create one.

One smoke episode checked the HTTP path end to end:

| Case | Agent | Flow | Rungs passed (of 9) | `flags_exact` | Asks (par) | Date |
|---|---|---|---|---|---|---|
| `intake-play-t1` | `intake` | `phq9-screening` | 0 (`no_submission`: no GAD-7 items) | fail | 9 (25) | 2026-11-28 |

The flow reached `complete` in 11 turns. All nine PHQ-9 asks were routed by
the agent's own field hint and none by the router, and the agent collected the
nine PHQ-9 items. The result is a smoke test of the adapter, not a product
result.

## Coming next

See
[docs/superpowers/specs/2026-11-27-healthtech-cases-design.md](superpowers/specs/2026-11-27-healthtech-cases-design.md)
for the roadmap after this delivery (built-agent Runs, human play, the arena,
clinician review, the improvement loop).

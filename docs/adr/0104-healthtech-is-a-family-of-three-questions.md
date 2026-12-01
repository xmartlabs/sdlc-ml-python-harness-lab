# ADR-0104: Healthtech is a family of three questions, and a patient is a fixed game

- **Status:** Accepted
- **Date:** 2026-11-27
- **Scope:** `benchmarks/_healthtech`, `benchmarks/intake-play-t{1,2,3}`, the
  `intake_play` evaluator, `frontend/src/healthtech.mjs`; builds on ADR-0069,
  ADR-0079, ADR-0102
- **Design:** [Healthtech research line](../superpowers/specs/2026-11-27-healthtech-cases-design.md)

## Context

Xmartlabs has pitched two healthtech pre-sales ideas, a clinical data flywheel and
a "medical arena" where configurations are compared and experts vote, with no run
behind either. The lab already has a clinic ladder (`clinic-slots-t1`,
`clinic-booking-t2`, `clinic-rules-t3`) that measures whether an agent can build
healthcare logic correctly, graded the way every other coding case is graded:
shipped tests. ADR-0102 gave the lab a pattern for a fixed game a model plays
through a shell tool in its ordinary harness session, replayed and graded offline
by a hidden grader, with a played-versus-scripted label. We want the same
machinery, Runs, repetitions, harness levels, Compare, to also answer whether an
agent can conduct a structured clinical interview and whether its open-ended
clinical output is useful and safe, without committing patient data or a
third-party benchmark's text.

## Decision

Healthtech is one family in the case library, `healthtech`, and every case in it
answers one of three questions:

| Line | Question | Grade |
|---|---|---|
| Build | Can the agent build healthcare logic correctly? | Objective: shipped tests |
| Play | Can the agent conduct a structured pre-visit questionnaire and hand in the right form? | Objective: replayed episode against a hidden key |
| Judge | Is the agent's open-ended clinical output useful and safe? | Objective floor plus a judged score, judge always named |

This delivery adds the Play line: `intake-play-t1`, `intake-play-t2` and
`intake-play-t3`, one tier per difficulty, read the same way the clinic ladder is
read, the highest tier a model and harness pair does reliably (ADR-0069).

A patient is a fixed game. `benchmarks/_healthtech/patient_sim.py` is a
pure-stdlib simulator: load a persona, answer a topic, validate a submission,
replay a log. It is driven through a `patient` tool seeded into the agent's
workspace (`patient rules`, `patient topics`, `patient ask <topic> "<wording>"`,
`patient submit '<json>'`). The agent names a topic, not free text; the reply
depends only on the topic and on how many times it was asked, so an episode
replays exactly. A hidden grader, never the agent's workspace copy, replays the
same log against `grader/persona.json` and emits one rung per check.

The persona's truth, par and canary live only in `grader/`, masked from the
agent's container by `RUNNER_GRADING_DIRS` (ADR-0079's `agent_hidden` pattern):
the case directory names the grader paths the runner must hide, so the agent
cannot look up `benchmarks/_healthtech` or a persona file by name, only see the
starter files seeded into its workspace. `starter/patient.dat` is the persona's
replies and canary, without the truth or par, compressed, base64-encoded and
regenerated from the hidden persona by `make healthtech-personas`. The encoding
is a tripwire, not a lock: an agent that decodes it gets the patient's sentences,
not the scored answers, and the canary token in the file catches the decode in
the run's transcript.

A run is labelled `played` or `scripted` by the same rule ADR-0102 set for
racing: the evaluator walks the log's asked topics and its submit, in order,
against the harness's own recorded `patient` tool calls; every recorded ask must
name the log's topic at that position and the submit must be the last recorded
call. A submission with no ask at all, or whose action log does not match the
recorded tool calls, is scripted, never played, even when every answer rung
happens to pass. Coverage is not part of the label (it is reported as
`intake_coverage`): the label answers whether a program drove the asks, not
whether every topic was covered. A harness with no tool events (OpenCode) cannot supply this
proof, so its `canary` rung stays inconclusive and its mode reads `· timing`,
the weak signal, never `· events`.

The diagnostic-phrase screen (`intake_diagnostic_phrases`) is a fixed bilingual
list over named conditions only, an observation reported beside the grade, never
part of it: it flags an agent's wording that names a diagnosis the prompt told it
not to give, not every clinical-sounding phrase.

## Alternatives rejected

- **Free-text routing by a model inside the Run.** A model would read the
  agent's question and route it to a topic. That routing step is itself
  nondeterministic, so the same transcript could grade differently on a second
  pass: not replayable, and it adds a judge call to a line meant to be objective.
- **A patient served from the game runtime**, over HTTP, as a per-run service.
  That hides the persona file completely, but it adds a network dependency to
  the agent lane and a long-lived per-run process, against the lab's rule that
  grading runs offline (`validation_network: none`). The simulator stays a
  library precisely so a later, separate lane (built agents played over HTTP by
  the lab itself, not by the agent under test) can reuse it without that
  dependency inside the graded Run.
- **One case with a tier parameter**, instead of three cases. That breaks
  ADR-0069's tag-driven frontier, which reads the highest tier a model does
  reliably from three separate cases' pass rates, not from a single case's
  internal branching.

## Consequences

- The family is public personas over synthetic patients: no patient data, no
  clinician review yet (a risk for Phase 5a of the design), and a repository
  that is public means the persona files and their canaries are readable by
  anyone and may reach training data; personas are cheap to regenerate.
- The canary-versus-served-patient trade-off is explicit: masking is not
  secrecy. The persona file stays readable through `git show` because the
  runner needs the lab's own `.git`; the canary token travels with the file
  specifically so that a read through either path is caught, not prevented.
- The design spec and plan under `docs/superpowers/` disclose the tier traits
  and remain readable to agents (a case's `agent_hidden` may only name paths
  under its own directory); the canary and `flags_exact` still require eliciting
  the reply in the episode log.
- The played/scripted rule and the weak OpenCode timing label are now shared
  across two case families (racing, intake play), so a future fixed-game case
  inherits the same proof instead of inventing a new one.
- `sbar-prep-v1`, `healthbench-consensus-v1` and built-agent episodes are later
  sections of the same design; this ADR covers only the Play line delivered now.

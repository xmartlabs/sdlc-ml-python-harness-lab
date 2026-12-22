# ADR-0123: A step graded live is not graded again

- **Status:** Accepted
- **Date:** 2026-12-22
- **Deciders:** Marcos Soto
- **Related:** [ADR-0076](0076-per-step-reward.md),
  [ADR-0080](0080-a-long-run-shows-its-progress-and-asks-before-it-is-cut.md),
  [ADR-0121](0121-a-pending-run-says-what-it-waits-for.md)

## Context

A phased run is graded twice, step by step: as each step ends, to show progress, and
again after the agent stops, to write the per-step curve. Both use the same checks on
the same snapshot. The second pass holds the queue: 10 to 14 minutes on the three
OpenCity Web runs of 2026-12-22.

It was kept as the authoritative pass because the first one runs while the agent uses
the machine, so a slow check could time out. The lab's own data says how often that
changed a grade: **never, on 176 steps of 87 runs in 13 cases** (every step in the
database with both grades). Another 72 steps had no live grade, mostly the last step
of a run, which ends before it can be graded live.

## Decision

- The final pass keeps a step's live grade and grades only what is left: steps with
  no live grade, and steps where some check settled nothing.
- The grades come from the worker's memory, not from `live_steps.json`. The agent's
  container can write in the run directory.
- The curve records where each grade came from: `live_checks` or `snapshot_checks`.
- The final validation of the workspace does not change, and validating a run again by
  hand grades every step.

## Consequences

- A run leaves its queue sooner: up to 14 minutes on OpenCity Web when every step has
  a live grade.
- A check that *failed*, rather than timed out, because the machine was busy would now
  stand. None of the 176 steps shows one. A case that adds a check on speed should
  report it as inconclusive when the machine is loaded.
- Steps kept from an earlier attempt (*Continue from step N*) are graded again, because
  the new worker task did not measure them.

## Expected outcome

- On the next OpenCity Web run, the time between "Run scored" and "Per-step reward"
  falls from 10-14 minutes to under 3.

## Observed outcome

- Pending: to be filled after that run.

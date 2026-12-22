# ADR-0122: A run can be paused where it is

- **Status:** Accepted
- **Date:** 2026-12-22
- **Deciders:** Marcos Soto
- **Related:** [ADR-0080](0080-a-long-run-shows-its-progress-and-asks-before-it-is-cut.md)
  (its first decision is superseded here),
  [ADR-0082](0082-models-are-compared-on-one-case-by-checks-not-pass-rate.md),
  [ADR-0121](0121-a-pending-run-says-what-it-waits-for.md)

## Context

The lab runs on a laptop that gets closed and carried around, and a run takes one
to two hours. On 2026-12-22 closing the lid cut `opencity-web-v1-K-001` at step 4 of
5: its shared-tree lease lapsed while the Mac slept. The only way back was
*Continue from step 4*, which repeats the step and queues behind everything else.

The same day `opencity-web-v1-K-005` was paused by hand, by freezing its container
and its worker. The agent went on from the same command 30 minutes later. The worker
would have failed the run on waking, for a silence that was not the agent's.

## Decision

- **Pause freezes the run's container** (`docker pause`). *Continue* thaws it and is
  enabled only while the run is paused.
- **The worker keeps the task.** The run stays `running`, with `paused_at` set once
  the container is frozen, and it keeps its queue. No code that asks "is this run
  alive?" had to learn a new state.
- **Stopped time is not the run's.** On continuing, every deadline moves by the
  length of the pause: total, silence and slow phase. Step times, the agent's
  reported time and the run's duration exclude it. `pauses.json` in the run
  directory records each pause on both clocks, because the runner times its steps
  on the monotonic one, which stops while the host sleeps.
- **A host that sleeps under an unpaused run is treated the same way.** The worker
  sees the wall clock run ahead of the monotonic one, records the gap and goes on.
  This replaces ADR-0080's "time asleep counts": there it was a missing measurement,
  here it is measured and shown.
- **The shared-tree lease survives a sleep.** A paused run holds it for up to seven
  days. An unpaused run may take a lapsed lease back, but only if no run that could
  have changed what it sees was granted the tree since. Otherwise it is cut, as
  before.
- **If the container is lost** (Docker or the computer restarted), the run is failed
  and *Continue from step N* restores the last finished step (ADR-0083). The lease
  is released.

## Alternatives considered

- **Stop the run and restore the last finished step.** Already possible. It repeats
  up to a whole step and starts a single-step run over, so it is the fallback.
- **Pause at the end of the current step.** It loses nothing, but steps took 12 to 50
  minutes that day, and the reason to pause is leaving now.
- **A new `paused` state.** Eleven places decide on `running` or `pending`. Each would
  have needed the new value, and one missed would treat a paused run as finished.

## Consequences

- A paused run blocks its queue until someone acts. The runs behind it say so.
- **The agent can notice.** Its container's clock jumps, so a command in flight looks
  slow. K-005 repeated one check for that reason. A comparison sensitive to a few
  extra turns should not use a paused run.
- The model request in flight is lost, and the agent's CLI has to send it again.
- A run on another queue that starts within seconds of the computer waking may take
  the tree before an unpaused run takes its lease back. That run is then cut.
- Pausing needs the Docker backend. On the host backend the request is refused with
  a warning and the run goes on.

## Verification

- Two real agents (Claude Code 2.1.355, Haiku 4.5) were frozen for 12 minutes in the
  middle of an answer. One also had its network replaced while frozen. Both sent the
  request again on their own and wrote their file within 25 seconds of thawing.
- With real containers and a 4-second silence limit, a 10-second pause did not cut the
  run, and all its output arrived. Cancelling while paused also worked.
- The lease rules pass on a real Redis as well as on the in-memory model.

## Expected outcome

- The next run paused for a move finishes with no lab failure, and its duration does
  not include the pause.

## Observed outcome

- Pending: to be filled after the next paused run.

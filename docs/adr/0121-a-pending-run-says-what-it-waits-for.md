# ADR-0121: A pending run says what it waits for

- **Status:** Accepted
- **Date:** 2026-12-22
- **Deciders:** Marcos Soto
- **Related:** [ADR-0002](0002-celery-docker-per-run-execution.md),
  [ADR-0076](0076-per-step-reward.md),
  [ADR-0082](0082-models-are-compared-on-one-case-by-checks-not-pass-rate.md),
  [ADR-0111](0111-active-now-reconciles-sandboxes-with-docker.md)

## Context

A run lane does one task at a time, and a run's task includes its grading: the
final checks, the score and the per-step reward all happen before the lane is
free. The run's state changes when its agent stops, before that grading.

On 2026-12-22 `opencity-web-v1-K-003` stopped at 14:44 UTC and held the `runs`
lane until 15:07. In that time the UI showed it as finished and the next run as
`pending`, with nothing connecting the two. The operator cancelled and recreated
the queued run, which only put it behind the same grading again.

## Decision

- A pending run carries a reason: the task holding its lane, how many go before
  it, the other lane's run when the shared tree is taken, that no worker answers,
  or that it is on no lane. The run page and *Active now* show it.
- **The reason is read from the queue, not stored.** Redis has the messages of
  each lane in order, and Celery reports the task each worker executes, grading
  included. A stored "holding the lane" flag would go stale when a worker dies.
- The shared-tree lease was considered as the source and rejected. It lapses when
  the host sleeps, and that morning it was gone while the grading went on.
- While it grades steps, the worker keeps the current one in the run's
  `grading_state.json`, and deletes the file when it ends.
- The API reads the broker at most once every 4 seconds, and only when some run is
  pending. A broker that does not answer gives no reason, never an error.
- "On no lane" is said only after the run has been quiet for 60 seconds, because
  the row is committed before its message is sent.

## Consequences

- The first request of each reading takes about a second (two if a lane with
  work on it is idle), because a Celery inspection waits its whole timeout.
- The lane is still held during the grading. The steps are graded live and then
  again at the end; shortening that is a separate decision, because the second
  pass is the authoritative one (ADR-0076). *(Decided in ADR-0123.)*

## Expected outcome

- A queued run behind a run being graded names it and its step. Check on the next
  two queued runs of a phased case.

## Observed outcome

- Pending: to be filled after the check above.

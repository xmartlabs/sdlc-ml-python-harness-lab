# ADR-0110: A continuation may hand the workspace to another model

## Status

Accepted, 2026-12-12. Amends [ADR-0026](0026-run-continuation-as-child-runs.md).
Amended by [ADR-0113](0113-a-continuation-may-hand-the-workspace-to-another-harness.md):
the harness may change too.

## Context

Under ADR-0026 a continuation inherits the whole arm (harness, models, skills),
so that the follow-up prompt is the only deliberate difference. That left no way
to ask "what does another model do with this workspace?" without starting the
case from scratch. That is the question when a new model ships: on 2026-12-12
the operator wanted `gpt-6.3-astra` to pick up `opencity3d-v1-K-002`, a game
`gpt-6.2-sol` had built in 42 minutes. Retrying from scratch would have measured
a different thing and cost the full five phases again.

## Decision

- `POST /api/runs/{id}/continue` accepts an optional `executor_model`. Left
  empty, the child keeps the parent's model, as before.
- The harness stays the parent's. A model of another harness would need a
  different CLI, session store and event schema, which is a new run, not a
  continuation.
- The reasoning effort is kept only when the model is the same. Levels are per
  model (ADR-0081), so a new model runs at its CLI's default.
- Preflight checks the child's model as for any run. The child's log says
  `Continues run <parent> with <model>`.
- The run page's *Continue* panel gets a *Model* field. It suggests the same
  harness's models (the native catalog, or the gateway's for opencode) and also
  takes a typed id.

## Consequences

- A continuation with another model is still a human intervention and stays out
  of the parent's experiment (ADR-0026). Comparing models this way needs the
  same parent and the same prompt for each, which is what an A/B of two
  continuations gives.
- The child's `condition_hash` already includes its model, so continuations by
  two models never share a bin.
- A model newer than the runner's CLI fails at the CLI, not at preflight. For
  `gpt-6.3-astra` that meant moving codex from 0.171.0 to 0.177.3
  (`docs/harness-adapters.md`).

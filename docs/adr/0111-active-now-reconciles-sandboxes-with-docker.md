# ADR-0111: Active now lists what runs, and reconciles sandboxes with docker

## Status

Accepted, 2026-12-12.

## Context

Nothing in the UI said what the lab had running. Runs could be found in the run
list. A *Play*, *Terminal* or *Desktop* sandbox could be found only on its run's
page, or with `docker ps`. Sandbox rows also drift: a container that dies or is
removed outside the lab leaves its row at `running`. On 2026-12-12 the database
listed nine sandboxes as up, some from November, and docker had none.

## Decision

- **System → Active now** (`/system/active`) lists runs queued or executing and
  sandboxes starting or up, from `GET /api/activity`.
  - It stops each one with the endpoints the run page already uses: cancel for
    a run (graded on the work it left, ADR-0080) and stop for a sandbox.
  - It refreshes every 5 seconds.
- The API still holds no docker socket (ADR-0002). `POST /api/activity/reconcile`
  queues `reconcile_sandboxes` on the interactive lane, where the worker
  compares the rows with docker's `harness-sandbox-*` containers:
  - an active row with no running container is marked stopped, and its
    ephemeral workspace copy is deleted;
  - a `harness-sandbox-` container that no active row expects is removed, but
    only if this lab copy launched it. Each sandbox carries a
    `harness-lab.instance` label with its lab's host repo path, because two
    copies can share one docker host. Another copy's sandboxes, and unlabelled
    ones from before the label, are never removed, though they still keep a
    same-named row alive;
  - a row still starting within 3 minutes is left alone, since its container
    may not exist yet.
- The page asks for that check when it opens, and on **Check containers**.

## Consequences

- What the page shows is the database. Without a reconcile it can still be
  stale. Run rows are reconciled by the existing worker boot and Health's heal
  button.
- Removing an unexpected sandbox container is safe because sandboxes hold only
  a copy of a finished run's workspace.
- The run list gains a *Type* filter with the same groups as the *Which case?*
  step (`frontend/src/caseGroups.mjs`), so 3D games and gameplay runs can be
  found among the others.

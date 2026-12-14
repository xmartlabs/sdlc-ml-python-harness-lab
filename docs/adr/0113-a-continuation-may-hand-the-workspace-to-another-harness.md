# ADR-0113: A continuation may hand the workspace to another harness

## Status

Accepted, 2026-12-14. Amends [ADR-0110](0110-a-continuation-may-hand-the-workspace-to-another-model.md)
and [ADR-0026](0026-run-continuation-as-child-runs.md).

## Context

ADR-0110 let a continuation change the model but kept the parent's harness: "a
model of another harness would need a different CLI, session store and event
schema, which is a new run, not a continuation." So the *Continue* panel of a
claude run offered only claude models. The operator wanted to hand
`racing3d-v1-K-004-C-001-C-001`, built by claude, to codex or gemini.

The reason does not hold. A continuation never resumes the parent's CLI session.
The worker copies the parent's final workspace into the child's
(`_seed_continuation_workspace`), and the runner, launched with `--resume`,
keeps those files and starts a fresh CLI on them. The child already owns its own
logs, `usage.json` and event stream. What carries over is plain files, which any
CLI can read.

## Decision

- `POST /api/runs/{id}/continue` accepts an optional `harness`, one of
  `claude`, `opencode`, `codex`, `gemini` or `antigravity_cli`. Left empty, or
  equal to the parent's, nothing changes from ADR-0110.
- A new harness takes nothing of the parent's that belongs to the old CLI. The
  model is the requested `executor_model` or, empty, the new CLI's default. The
  planner is cleared, and the effort is dropped, as for any new model.
- Preflight checks the child as any run of that harness: the codex or gemini
  login, the Antigravity key, the claude credentials. A missing login fails at
  creation, not mid-run.
- The child's log says `Continues run <parent> with <harness> · <model>`.
- The run page's *Continue* panel replaces the typed *Model* field with one
  menu grouped by harness ("claude · Anthropic", "codex · OpenAI", "gemini ·
  Google", "Antigravity CLI · Gemini API", "opencode · gateway"). The parent's
  harness comes first, and the first entry keeps the parent's harness and model.

## Consequences

- A chain can mix CLIs: claude builds a game, codex makes it realistic, gemini
  adds a mission. The library's chain (ADR-0112) already records the harness
  of each step, so an export's README says which CLI did what.
- A cross-harness continuation is still a human intervention and stays out of
  the parent's experiment (ADR-0026). Its `condition_hash` includes the harness,
  so it never shares a bin with a same-harness continuation.
- The workspace may hold files one CLI wrote for itself, such as a `CLAUDE.md`
  or `AGENTS.md`. The next CLI reads them or ignores them as it would in any
  repository. The lab does not clean them.
- The *Model* field no longer takes a typed id. Every id in the menu comes from
  the native catalog or the gateway; a model missing from them is added to
  `native_models.py`, as when codex 0.177.3 brought `gpt-6.3-astra`.

# Continuing a run

A run is one non-interactive container execution. When its step loop stops —
because the agent signalled it was done, because a SWE instance resolved, or
because the workspace stopped changing — the run finishes and its workspace is
archived. In practice that happens early: across the first 113 runs the loop
used 1 step 19 times and 2 steps 22 times, against a configured budget of 10.

**Continue** takes the state a run left behind and starts a new run from it,
driven by a follow-up prompt you write. The original run is never modified.

## How to continue a run

1. Open the run's detail page. The **Continue** panel appears once the run has
   stopped — `completed`, `awaiting_manual_score`, `failed` or `cancelled`.
2. Write the follow-up prompt. Say what to do next, not what the case was: the
   agent is told, in the prompt, that the workspace is the product of an earlier
   session and is its to build on.
3. Pick a step budget (it defaults to the parent's) and press **Continue run**.

A child run appears immediately, named after its parent:
`tetris-v1-K-063` → `tetris-v1-K-063-C-001`. Continue that one and you get
`tetris-v1-K-063-C-001-C-001`. Continuing the same parent twice gives you two
siblings — `-C-001` and `-C-002` — each starting from the same state, which is
how you compare two directions from one point.

The header of every run in a chain links up to its parent and down to its
continuations.

The run's **Prompt** tab shows what it was told: your instruction as you typed
it, the whole prompt the agent received at step 1 (the lab's preamble, then your
instruction), and the short message each later step got. The header's *see your
instruction* link opens it. Every run has the tab; a run that is not a
continuation shows its case prompt.

## Writing a follow-up that lasts several steps

Only **step 1** receives your prompt. From step 2 on, each step gets the same
generic message: review the workspace, implement one verifiable increment, stop.
The agent then decides what an increment is. On 2026-12-16 a follow-up with a
ten-item queue was done in step 1, and the nine later steps spent about a minute
each on small fixes.

- Ask for the plan to be written into the workspace in step 1 (a `PLAN.md` with
  the rules and the queue), and say that each later step is the next unchecked
  item, whole. The file is the only thing later steps are sure to read.
- Write for an unattended run. Nobody approves a plan, so "wait for my OK" spends
  the budget on nothing. Images cannot be attached. A file you mention must exist
  in the workspace or at a path under `/app`; an agent told to use assets that are
  not there falls back to whatever it has.
- Continue from the run you mean. A follow-up that names files another
  continuation wrote does not get them by being launched from the grandparent.

## What the child inherits

- **The workspace.** Copied from `data/runs/<parent>/workspace/`, or from the
  still-live `workspace/<parent>/` when the parent died before archiving — a
  7200s timeout, a cancel mid-step. That second case is the one most worth
  rescuing.
- **The arm.** Harness, planner and executor models, prompt variant, dry-run
  flag, and the skills ablation. The prompt is the only deliberate difference,
  unless you pick another **Model** in the panel.
- **Another model or harness, if you ask.** The panel's *Model* chooser is the
  one guided runs use: a tab per harness (opencode, claude, codex, gemini,
  Antigravity CLI) that says whether it can run now, and that harness's models
  under it — opencode's local and gateway models by provider, claude with its
  effort. It opens on the parent's arm; pick another card to hand off, or
  *Keep this run's model* to undo. A new model gets the workspace
  one model built: an `opencity3d-v1` run by `gpt-6.2-sol` can be continued by
  `gpt-6.2-astra`, and a claude run by codex or gemini
  ([ADR-0113](adr/0113-a-continuation-may-hand-the-workspace-to-another-harness.md)).
  The reasoning effort is the one picked with the model; the API's
  `executor_effort` left unset keeps the parent's with the same model and the
  CLI default otherwise, since each model takes its own levels. A new harness
  also drops the planner. Preflight checks the
  child as for any run, so a codex or gemini continuation needs that CLI's
  login. The child's log says `Continues run <parent> with <model>`, or
  `with <harness> · <model>` on another harness.
- **Nothing else.** The child owns its own `data/runs/<id>/` with its own step
  logs, `usage.json`, validation and score. Cost and steps are never merged
  across a chain.

## Continue, retry, or run again?

| You want to… | Use | What happens |
|---|---|---|
| Give the agent a **new instruction** on top of what it built | **Continue** | New child run, workspace seeded from this one |
| Re-run **the same prompt** because the run died mid-flight | **Retry** | Same run, same id, resumes its own workspace |
| Get **another independent trial** of the same arm | **Run again** (clone) | New run, empty workspace, original case prompt |

Retry is for a run the lab broke. Continue is for a run the agent finished, or
got far enough into, and that you want to push further.

**Retry from scratch** on a continuation starts again from its parent's
workspace, never from the case's starter files. Before 2026-12-16 it started
from the starter, and the agent rebuilt a whole game from one map file.

**Continue from step N** on a continuation keeps the workspace that step N-1
left, not the parent's. Before 2026-12-16 the parent's copy replaced it, and
the remaining steps worked on the parent's game: step 1's plan and city were
gone.

## What it costs you in measurement

A continuation is a human intervention. Somebody read the workspace and wrote
the next instruction — help a one-shot run never got.

The lab records this rather than hiding it:

- Every leaderboard row carries `chain_depth` (0 for an original run, 1 for its
  continuation, and so on) and `parent_run_id`.
- The **Benchmarks** page **hides continuations by default**. Tick *include
  continuations* to see them; when you do, read the ranking as "how far can this
  harness get with help", not "how good is this harness".
- The run's `effort` dimension records `continuations` alongside `steps` and
  `interventions`.

Use continuations to get work done and to explore what a harness could do with
guidance. Do not use them to build the number you publish.

## Limits

- You continue from a run's **final** state. There are no per-step snapshots, so
  branching from step 2 of a five-step run is not possible.
- A run whose workspace was deleted cannot be continued — the panel will say so.
- Deleting a run that has continuations is refused; delete the children first,
  or force the delete knowingly.
- A continuation of a curated benchmark run (Tetris) uses your prompt for its
  first step and the benchmark's own continuation framing for the rest.

Design rationale: [ADR-0026](adr/0026-run-continuation-as-child-runs.md).

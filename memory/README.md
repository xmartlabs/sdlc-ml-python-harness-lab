# Project memory

Durable, human-readable working memory for this repository. AI agents and humans
read these files at the start of work and append to them when they learn something
worth keeping. This is **compounding knowledge**: every session should leave the
memory slightly richer than it found it.

> Memory is for *operational, project-specific* knowledge that is not obvious from
> the code or git history. Do not duplicate the README, the architecture docs, or
> commit messages here.

## Files

| File | Holds | Update when |
|------|-------|-------------|
| `context.md` | The current state of the project: what is in progress, active goals, constraints, open threads. | At the start and end of a working session, when the focus shifts. |
| `learnings.md` | Non-obvious facts discovered while working: gotchas, why something is the way it is, dead ends to avoid. | The moment you learn something that would have saved you time. |
| `patterns.md` | Recurring conventions and idioms specific to this codebase (naming, layering, test style). | When you notice or establish a pattern others should follow. |

## How to write a memory entry

Keep each entry short and self-contained. Prefer this shape:

```markdown
## <short title> — <YYYY-MM-DD>

<one or two sentences of fact>

**Why it matters:** <the consequence / why you should care>
**How to apply:** <what to do with it next time>
```

Guidelines:

- One fact per entry. If it grows, split it.
- Convert relative dates ("yesterday") to absolute (`YYYY-MM-DD`).
- Correct a fact that turns out to be wrong. Never delete a failed attempt: mark it
  **Refuted** (see below), because it is what stops the next person from trying it
  again.
- Link related architecture decisions: see `docs/adr/`.

## Problems and attempts

Some knowledge is not a single fact but a **problem you keep working on**: a flaky
test, a slow pipeline, a metric that will not move, a mistake the agent keeps
making. Record those as one problem with its attempts, in `learnings.md`:

```markdown
## Problem: <short name of the root cause, not the symptom> — opened <YYYY-MM-DD>

### Attempt <n> — <YYYY-MM-DD> — <Confirmed | Refuted | Inconclusive>

- **Changed:** <what you did, and where>
- **Expected:** <what should change, written before you checked; a value against today's>
- **Compared against:** <the baseline: previous run, main branch, last release>
- **Observed:** <what actually happened, with the command, run or metric>
- **Context:** <where it held: model, dataset, environment, version>
```

Rules:

- **Open a problem when it repeats, or when a fix you expected to work does not
  hold.** A one-off fact is a plain learning. A failed fix is already an attempt,
  so it opens the problem as Attempt 1.
- **Write `Expected` before you check.** Make it checkable and state it against the
  current value ("p95 under 200 ms, today 340 ms"), or it predicts nothing.
- **Read the attempts before trying again.** Do not repeat a refuted attempt
  without writing what is different this time.
- **Keep every attempt.** Refuted and inconclusive attempts stay. A result holds
  for its context; on another model or dataset it is a hypothesis again.

## Why this exists

Agentic coding works best when context survives across sessions. Re-deriving the
same facts every time is slow and error-prone. A small, well-tended memory directory
turns one-off discoveries into a shared, persistent asset. See
`docs/agentic-workflow.md` for how memory fits the overall working loop.

The problem and attempt format follows Yu et al., "Self-Improvement Memory Enables
Continual Recursive Self-Improvement" (arXiv:2611.18856, 2026). The paper's memory
grouped attempts by root-cause problem, and kept each attempt's prediction,
outcome and context. It beat having no memory in every transfer the paper tested.
Keeping only the problem names gave mixed results: the outcomes are what make the
memory useful. See `docs/adr/0004-memory-records-attempts-not-only-conclusions.md`.

---
name: retrospective
description: Use at the end of a unit of work to capture durable, non-obvious knowledge into project memory (memory/) and flag decisions worth an ADR. Turns one-off discoveries into compounding, persistent context.
summary: Persist durable, non-obvious learnings into `memory/` and flag ADR-worthy decisions
family: documentation-memory
visibility: internal
profile: core
auto_trigger: true
maturity: stable
risk: writes-files
small_model_path: false
triggers:
  - retrospective
  - retro
  - record learnings
  - memory/learnings
  - what did we learn
  - close out the work
  - lessons learned
---

# Skill: retrospective

## Purpose

Close out work by persisting what was learned so future sessions (human or agent) do
not re-derive it. Keeps `memory/` a living, trustworthy asset.

## Required Input

- The change or task just completed (diff, branch, or summary).
- Notable surprises, gotchas, decisions, or new conventions encountered.

## Output Format

- Concise entries appended to the correct memory file:
  - `memory/learnings.md` — facts and gotchas (dated entry format), and attempts
    at a recurring problem (problem and attempt format, see `memory/README.md`).
  - `memory/patterns.md` — conventions others should follow.
  - `memory/context.md` — updated active focus / open threads.
- A short summary of what was recorded.
- A note on whether any decision warrants an ADR (`docs/adr/`).

## Execution Rules

1. Record only durable, non-obvious knowledge. Skip anything already clear from the
   code, the README, or commit messages.
2. One fact per entry; keep entries short and self-contained.
3. Use absolute dates (`YYYY-MM-DD`), not relative ones.
4. Correct facts that turned out to be wrong. Never delete a failed attempt: mark
   it `Refuted` with the date and what replaced it.
5. If the work was another try at a problem that already happened before, record
   it as an attempt under that problem: what changed, `Expected` (as it was stated
   before checking), what it was compared against, `Observed`, and the context.
   Open a new problem when it has happened at least twice, or when a fix that was
   expected to work did not hold.
6. If a significant, hard-to-reverse decision was made, recommend writing an ADR.
7. Keep all artifacts in English.

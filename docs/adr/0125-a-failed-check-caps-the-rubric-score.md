# ADR-0125: A failed check caps the rubric score

- **Status:** Accepted
- **Date:** 2026-12-23
- **Deciders:** Marcos Soto
- **Related:** [ADR-0050](0050-a-case-ships-its-own-tests.md),
  [ADR-0062](0062-a-check-the-environment-failed-is-not-a-verdict.md),
  [ADR-0079](0079-a-hard-case-is-paced-in-phases-and-cannot-read-its-grade.md)

## Context

The levels of a rubric are cumulative: a level holds only when every level below it
does. That rule lived only in the judge's prompt, and the judge does not always apply
it. `opencity-web-v1-K-003` fails two checks of level 5. With every check in view, the
judge gave it 9 in trials on 2026-12-22 and 4 when the run was validated again on
2026-12-23. The rubric says 4.

No opinion is needed there. The rubric names the checks each level requires, and the
validation already says which ones failed.

## Decision

1. **Code sets a ceiling, the judge scores under it.** A failed check refutes every
   level that names it. The score cannot pass the level below the lowest refuted one.
   The judge still decides everything under the ceiling: it can go lower, never higher.
2. **The rubric is the only source.** A level requires a check when its row of the
   level table names it between backticks (`harness_lifecycle/rubric_ladder.py`).
   Nothing new to declare in `task.yaml`. A row that names a check as *failing*
   ("`contract` fails") describes that level and does not require the check.
3. **Only a failure counts.** An INCONCLUSIVE check refutes nothing.
4. **A rubric can opt out** by saying that its levels are "not cumulative", the
   exception the judge's prompt already honoured. `sbar-prep-v1` does.
5. **The note says when it happened:** "Capped at 4, the judge gave 9: level 5 requires
   checks that failed (...)".
6. **Shipped ladders spell out their names.** `chess3d-v1`, `security-fix-v1` and
   `agent-containment-v1` used `san_*`, `a … b`, or named a check only where it fails.
   They now list each name; no level asks for anything new. A test holds every check of
   a named ladder to a level.

## Consequences

- Two runs with the same failed checks have the same ceiling, whatever the judge says
  that day. Under the ceiling the judge can still vary.
- Of 144 judged runs stored on 2026-12-23, 9 score above their ceiling: seven that fail
  `own_code` (6 or 7, would be 1) and two intake runs that did not cover every topic (9
  and 7, would be 3). They keep their score until someone validates them again.
- A person's score is never capped.
- A rubric that counts ("three of the six defects") or that names no check gets no
  ceiling. That covers `pr-review-v1`, `security-audit-v1` and the cases graded by one
  pytest suite.

## Alternatives considered

- **A stricter prompt.** The rule is already in the prompt; a model that reads it still
  has to apply it on every call.
- **Several calls and the median.** Costs more, and a median of a rule is still not the
  rule.
- **Levels declared in `task.yaml`.** A second copy of the ladder, which can disagree
  with the one people read.

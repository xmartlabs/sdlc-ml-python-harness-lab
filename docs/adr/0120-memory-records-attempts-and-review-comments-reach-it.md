# ADR-0120: Memory records attempts, and review comments reach it

- **Status:** Accepted
- **Date:** 2026-12-19
- **Deciders:** Marcos Soto
- **Related:** template ADR-0004 (project memory records attempts, not only
  conclusions; ml-python-base v2.3.0),
  [ADR-0085](0085-a-project-carries-a-skill-profile-not-the-whole-catalog.md),
  [ADR-0109](0109-a-proposal-waits-until-its-problem-reproduces.md),
  xmartlabs/sdlc-ml-python-template#9 (`address_review` in the template)

## Context

Template v2.3.0 changed how project memory learns (its ADR-0004, after Yu et
al., arXiv:2611.18856). A problem the team keeps working on is recorded as one
problem with its attempts. Each attempt states what changed, `Expected`
(written before checking), what it was compared against, `Observed`, and the
context. A failed attempt is marked `Refuted` and kept. `retrospective`,
`/retro` and `systematic_debugging` follow that format, and the ADR template
gains `Expected outcome` and `Observed outcome`.

The lab could not adopt v2.3.0 through `make harness-sync-branch REF=v2.3.0`.
The template is at sync protocol 2 and the lab at 1, so the sync refuses
("Adopt the platform (registry) upgrade first"). A full sync would also remove
skills the lab carries and the template does not (`review_pr`,
`sensible_testing`, `xmartlabs-branding`).

Separately, review comments rarely reached memory. A reviewer's comment led to
a fix, the thread closed, and nothing recorded the lesson. `address_review`,
first used in another repository, turns a generalisable comment into a memory
entry in the same PR. It is proposed to the template in
xmartlabs/sdlc-ml-python-template#9.

## Decision

1. **Adopt the attempt format by hand**, the same change as template v2.3.0,
   applied with a three-way merge of its diff (v2.2.0 → v2.3.0):
   - `memory/README.md`, `.claude/commands/retro.md`, `.claude/commands/adr.md`,
     `.github/skills/retrospective.md` and `docs/adr/0000-template.md` take the
     template's change as it is;
   - `.github/skills/systematic_debugging.md` keeps the lab's steps and gains
     the two attempt rules: read earlier attempts before the first hypothesis,
     and record a fix that does not hold (Expected versus Observed) before the
     next one;
   - `memory/learnings.md` keeps every lab entry; its header gains the attempt
     rule and the problem/attempt template.
2. **Carry `address_review` as an external skill** in
   `.github/skills-external/address_review/`, ingested with `make sync-skills`
   like `review_pr`. The lab's `skills_sync` predates internal skill bundles
   (protocol 2), so a skill with scripts lives under `skills-external` here. It
   is the template PR's skill, with its Python formatted to the lab's ruff
   settings.
3. **`make check` runs the skills' own tests** through `make check-skill-tests`
   (`.github/skills*/*/tests`, standard-library `unittest`): `address_review`
   (22 tests) and `review_pr` (28), which no gate ran before.

## Expected outcome

- New entries in `memory/learnings.md` about a problem worked on more than once
  use the problem/attempt format, and refuted attempts stay. Check at the next
  retro after 2026-01-31: at least one problem entry with two or more attempts.
- PRs answered with `address_review` show replies carrying
  `<!-- address_review:v1 -->`, and some of them add a `memory/` entry in the
  same PR. Check the merged PRs of January 2027.

## Consequences

- The lab's memory and the template's now share a format, so a lesson moves
  between them without rewriting.
- The adoption was by hand, so the lab is still at sync protocol 1. Moving to
  protocol 2 is a platform upgrade of its own. When it happens and the template
  ships `address_review` as an internal skill, internal precedence applies:
  remove the external copy in the same change.
- `check-skill-tests` adds about a second to `make check`.

## Observed outcome

Pending.

## Alternatives considered

- **`make harness-sync-branch REF=v2.3.0`.** Refused by the protocol check, and
  it would drop the lab's own skills.
- **Wait for a template release with `address_review` and adopt both
  together.** It needs the protocol upgrade first, and leaves the lab without
  either change until then.
- **`address_review` as an internal skill in `.github/skills/`.** The lab's
  `skills_sync` reads only flat `.md` files there, so the bundle would not be
  projected to any tool.

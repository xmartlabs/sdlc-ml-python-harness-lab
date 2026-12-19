---
trigger: always_on
---

# Antigravity Workspace Rule

Use this repository's governed structure as the canonical source of truth.

## Governance

Read and apply:

- @.github/architecture.md
- @.github/standards.md
- @.github/domain-boundaries.md

## Skills

Antigravity discovers workspace-native skills from:

- @.agents/skills/

The governed sources remain:

- @.github/skills/
- @.github/skills-external/

Refresh the Antigravity-native layout with:

- `make setup-antigravity-skills`
- `make sync-skills`

If an internal governed skill and an external synced skill share the same name, prefer the internal governed skill. When skills overlap in purpose, choose the stricter applicable one:

- `brainstorming` — for new features, creative work, behavior changes, UI/game design, or anything needing design exploration (full design gate).
- `brainstorm_quick` — only for narrow ideation when no written spec, approval gate, or major implementation will follow.
- `writing-plans` / `plan_and_execute_feature` — for implementation once requirements are clear.

If unsure which applies, state the chosen skill and why in the run trace.

<!-- BEGIN GENERATED SKILLS (managed by skills_sync; do not edit) -->
The governed skills below are projected into `@.agents/skills/`. Internal skills are the source of truth and take precedence over external synced skills on name conflicts.

**Internal skills:**

- `bootstrap_project` — Use when starting a new project from a fresh clone of this template — guides the rename via `make init`, environment setup, template-remote configuration, and the first green quality gate, in any supported AI tool.
- `brainstorm_quick` — Use for fast ideation on a scoped feature when no written spec or formal approval is needed — diverge on options, weigh trade-offs, converge on a recommendation, then hand off to `plan_and_execute_feature`. For new features or design-impacting work that needs a written, user-approved spec, use the external `brainstorming` skill (full design gate) instead.
- `create_domain_contract` — Use when defining a typed domain contract — an application use case (business flow) or a repository interface (persistence boundary) — with clean architecture boundaries.
- `create_mle_agent_package` — Use when designing a reusable pip-installable MLE agent package with governed scaffolding, runtime adapters, and validation plans.
- `generate_e2e_tests` — Use when generating end-to-end tests for critical user, API, CLI, or service flows.
- `generate_implementation_docs` — Use when creating or updating implementation documentation for completed code or test changes.
- `generate_migration_plan` — Use when planning low-risk code, data, or architecture migrations with validation and rollback steps.
- `plan_and_execute_feature` — Use when delivering a feature through explicit planning, phased execution, validation, and governed handoff — or when implementing/fixing already-scoped engineering work via the execute_only mode.
- `refactor_to_clean_architecture` — Use when refactoring modules to align dependency direction, responsibilities, and boundaries with clean architecture.
- `research_current_info` — Use when the user asks for up-to-date or current information, to confirm something is still accurate, or when a task depends on facts that may have changed since training (library versions, APIs, pricing, releases, news, current best practices). Runs a governed web search with a curated domain allow/deny policy and cited, recency-checked results.
- `retrospective` — Use at the end of a unit of work to capture durable, non-obvious knowledge into project memory (memory/) and flag decisions worth an ADR. Turns one-off discoveries into compounding, persistent context.
- `sensible_testing` — Design, review, and audit automated tests and benchmark graders for meaningful bug detection. Use when assessing test quality, adding regression coverage, finding missing failure cases, or evaluating whether existing tests justify their cost.
- `systematic_debugging` — Use when diagnosing a bug, failing test, or unexpected behavior — drive a methodical reproduce → isolate → hypothesize → fix → verify loop instead of guessing. Prevents thrashing and repeated edits to the same file.
- `validate_module_structure` — Use when validating module placement, dependency direction, and structure against repository governance.
- `verify_changes` — Use before considering work done — run the read-only quality gate and tests, interpret failures, and confirm the change is correct. The verification step of the working loop.

**External synced skills:**

- `address_review` — Use when the author of a pull request wants to act on the review comments their PR received, e.g. "address the review comments", "fix what the reviewer said on my PR", "answer the review on <PR link>", "atendé los comentarios del PR". Reads every open review thread, fixes or argues each one, and before closing a thread asks whether the lesson generalises; if it does, drafts a memory/ entry (or flags an ADR) in the same PR so the reviewer validates it with the fix. Replies on each thread with the fixing commit and a marker, only after the user approves.
- `brainstorming` — You MUST use this before any creative work - creating features, building components, adding functionality, or modifying behavior. Explores user intent, requirements and design before implementation.
- `executing-plans` — Use when you have a written implementation plan to execute in a separate session with review checkpoints
- `finishing-a-development-branch` — Use when implementation is complete, all tests pass, and you need to decide how to integrate the work - guides completion of development work by presenting structured options for merge, PR, or cleanup
- `requesting-code-review` — Use when completing tasks, implementing major features, or before merging to verify work meets requirements
- `review_pr` — Use when the user passes a GitHub pull request link to review, e.g. "/review_pr https://github.com/org/repo/pull/123", "/review_pr <link> --deep", "revisá este PR <link>", "review this PR", or asks to re-check a PR already reviewed ("respondió los comentarios, revisalo"). Picks a review depth (quick, standard, deep) from the change, reads the PR with the user's gh account, looks for real bugs, logic errors, edge cases, security issues and missing tests, shows a short summary in chat, asks once "¿Publico?", and only on yes posts one review (APPROVE or COMMENT) with inline comments. Also runs unattended in a container, writing review.json instead of posting.
- `subagent-driven-development` — Use when executing implementation plans with independent tasks in the current session
- `test-driven-development` — Use when implementing any feature or bugfix, before writing implementation code
- `ui-ux-pro-max` — UI/UX design intelligence for web and mobile. Includes 50+ styles, 161 color palettes, 57 font pairings, 161 product types, 99 UX guidelines, and 25 chart types across 10 stacks (React, Next.js, Vue, Svelte, SwiftUI, React Native, Flutter, Tailwind, shadcn/ui, and HTML/CSS). Actions: plan, build, create, design, implement, review, fix, improve, optimize, enhance, refactor, and check UI/UX code. Projects: website, landing page, dashboard, admin panel, e-commerce, SaaS, portfolio, blog, and mobile app. Elements: button, modal, navbar, sidebar, card, table, form, and chart. Styles: glassmorphism, claymorphism, minimalism, brutalism, neumorphism, bento grid, dark mode, responsive, skeuomorphism, and flat design. Topics: color systems, accessibility, animation, layout, typography, font pairing, spacing, interaction states, shadow, and gradient. Integrations: shadcn/ui MCP for component search and examples.
- `using-git-worktrees` — Use when starting feature work that needs isolation from current workspace or before executing implementation plans - ensures an isolated workspace exists via native tools or git worktree fallback
- `writing-clearly-and-concisely` — Apply Strunk's timeless writing rules to ANY prose humans will read—documentation, commit messages, error messages, explanations, reports, or UI text. Makes your writing clearer, stronger, and more professional.
- `writing-plans` — Use when you have a spec or requirements for a multi-step task, before touching code
- `xmartlabs-branding` — Xmartlabs brand guidelines for creating artifacts, presentations, one-pagers, pitch decks, and any market-facing materials. Use this skill whenever creating a visual artifact, document, or HTML/React output for Xmartlabs or any of its offerings (e.g. AI Intake offering, client case studies, proposals).

Refresh this layout with `make sync-skills` (or `make check-sync` to verify it is current).
<!-- END GENERATED SKILLS -->

## Automation And Orchestration

Read and follow:

- @.github/automation.md
- @.github/orchestration.md

## Agents And SDLC

- @.github/agents/ — governed, tool-agnostic agent definitions.
- @.github/sdlc.md — lifecycle phases gated by `make` targets.
- @.github/portability.md — model tier abstraction and self-hosted fallback design.

## Runtime Rules

- Interact in the same language as the user.
- Keep all code artifacts in English.
- Prefer `make` targets and `uv` workflows.
- Update docs in `docs/` when implementation or tests change.
- Use absolute imports only.
- The developer is the sole author of every commit and PR: never commit, push or branch unless asked, never set a git identity, never add AI co-author or "Generated with" lines (see `.github/standards.md` → Authorship).

## Operating discipline (Antigravity)

Follow the operating discipline and run-trace rules in @.github/sdlc.md. In short:

- **Follow the mandatory skill flow** for full features (brainstorm → plan → TDD →
  verify → review); do not jump straight to code. If you skip a skill, say why.
- **Minimize human interventions.** Inspect the repo, read files, run safe read-only
  commands, and make a reasonable assumption when the next step is low-risk. Ask only
  for destructive actions, secrets, ambiguous product decisions, or irreversible
  choices — with the exact blocker, what you tried, and 1-3 options.
- **Validate before claiming done** and report the exact commands and results. Never
  declare completion without them.
- **Stay inside the requested task/workspace directory** unless authorized otherwise.
- **Leave a run trace:** at the start, state files read, skills to use, edit boundary,
  and a short plan; at the end, a handoff (skills used, files changed, gates run +
  results, skipped validation + why, assumptions, human interventions).

# Architecture Decision Records (ADRs)

An ADR captures a single significant decision: the context that forced a choice, the
choice made, and its consequences. ADRs are immutable once accepted — if a decision
changes, write a new ADR that supersedes the old one rather than editing history.

## When to write an ADR

Write one whenever you make a decision that is **hard to reverse** or that future
contributors (human or agent) would otherwise have to reverse-engineer:

- Choosing a framework, library, datastore, or external service.
- Defining or changing an architectural boundary or module layout.
- A non-obvious trade-off (performance vs. simplicity, build vs. buy).
- A convention everyone must follow.

Skip an ADR for routine, easily reversible changes — that is what `memory/` and
commit messages are for.

## How to write one

1. Copy `0000-template.md` to `NNNN-short-kebab-title.md` (next number, zero-padded).
2. Fill in Context, Decision, Consequences, and Alternatives considered.
3. Set status to `Proposed`; change to `Accepted` once agreed, or `Superseded by
   ADR-XXXX` when replaced.
4. Keep it short — one page is plenty. Link related ADRs and `memory/` entries.

The `/adr` slash command (Claude Code) scaffolds a new record from the template.

## Index

- [0001 — Record architecture decisions](0001-record-architecture-decisions.md)
- [0002 — Celery + Docker-per-run execution](0002-celery-docker-per-run-execution.md)
- [0003 — Trial provenance and harness fingerprint](0003-trial-provenance-and-harness-fingerprint.md)
- [0004 — Objective validation and multidimensional score](0004-objective-validation-and-multidimensional-score.md)
- [0005 — Structured harness attribution](0005-structured-harness-attribution.md)
- [0006 — Auto-incremental run IDs](0006-auto-incremental-run-ids.md)
- [0007 — Run deletion semantics](0007-run-deletion-semantics.md)
- [0008 — LLM audit exposed in the web app](0008-llm-audit-in-web.md)
- [0009 — SWE-bench case type](0009-swebench-case-type.md)
- [0010 — In-platform validation sandboxes](0010-in-platform-sandboxes.md)
- [0011 — Per-run skill ablation and staged-skill trials](0011-per-run-skill-ablation-and-staging.md)
- [0012 — Dynamic gateway model list and opencode.json sync](0012-dynamic-gateway-model-list.md)
- [0013 — Web backoffice with an overlay configuration model](0013-web-backoffice-and-overlay-model.md)
- [0014 — Web-editable `.env` behind an allowlist](0014-web-editable-env-allowlist.md)
- [0015 — Single-user session authentication](0015-single-user-session-auth.md)
- [0016 — opencode config overlay for model routing](0016-opencode-config-overlay-for-model-routing.md)
- [0017 — Multi-file staged skills and remote import](0017-multi-file-staged-skills-and-remote-import.md)
- [0018 — Health and drift panel](0018-health-and-drift-panel.md)
- [0019 — Always-on local deployment](0019-always-on-local-deployment.md)
- [0020 — Context-window preflight and gateway alias merge](0020-context-window-preflight-and-alias-merge.md)
- [0021 — Guarantee that a run's artifacts survive and its verdict is visible](0021-benchmark-artifact-integrity.md)
- [0022 — Split the silence clock by what the run was waiting for](0022-watchdog-splits-model-wait-from-agent-stall.md)
- [0023 — Queue many runs per request as an all-or-nothing cross-product](0023-batch-run-execution.md)
- [0024 — Pin container base images to the toolchain CI verifies](0024-base-images-track-ci-verified-toolchains.md)
- [0025 — The DB is the source of truth for every case](0025-db-is-the-source-of-truth-for-every-case.md)
- [0026 — A continuation is a child run, not a reopened one](0026-run-continuation-as-child-runs.md)
- [0027 — Langfuse traces are rebuilt from run artifacts, not emitted live](0027-langfuse-traces-rebuilt-from-run-artifacts.md)
- [0028 — Make the evaluation mode an explicit property of a comparison](0028-evaluation-modes.md)
- [0029 — Make the target repository first-class and pin every run to a resolved SHA](0029-target-repositories-pinned-per-run.md)
- [0030 — Provision every workspace through one source interface](0030-one-workspace-source-interface.md)
- [0031 — Make the harness a condition of the run, not a property of the machine](0031-harness-source-is-a-run-condition.md)
- [0032 — Derive organizational cases from a target's own history, deterministically](0032-cases-are-derived-from-a-targets-own-history.md)
- [0033 — Put `Experiment` above `Run`, and refuse a design its mode cannot answer](0033-experiment-above-run.md)
- [0034 — Record every metric against a declared, versioned definition](0034-score-registry.md)
- [0035 — Make a finding a testable claim, and keep the maturity assessment human](0035-findings-and-manual-maturity-assessment.md)
- [0036 — Judge every run against the governance surface it actually had](0036-audit-judges-a-run-against-its-own-governance.md)
- [0037 — Make the regression suite produce experiments, not run them](0037-regression-suite-produces-experiments.md)
- [0038 — Every run leaves with a score, and the arms it is compared against must be commensurable](0038-every-run-leaves-with-a-score.md)
- [0039 — Step traces carry per-call detail parsed from run artifacts](0039-step-traces-carry-per-call-detail.md)
- [0040 — Validating a tool is its own mode, not a harness evaluation](0040-subject-validation-mode.md)
- [0041 — A skill under test is invoked, not just available](0041-a-skill-under-test-is-invoked-not-just-available.md)
- [0042 — The lab reads a repository through the engineer's own checkout](0042-the-lab-reads-a-repository-through-the-engineers-own-checkout.md)
- [0043 — One LLM transport for the lab, gateway first and the Claude CLI second](0043-one-llm-transport-gateway-first-claude-cli-second.md)
- [0044 — A single-prompt case can carry the full-harness pair](0044-a-single-prompt-case-can-carry-the-full-harness-pair.md)
- [0045 — A checkout the lab can be given, not only watched](0045-a-checkout-the-lab-can-be-given-not-only-watched.md)
- [0046 — An experiment reports validity before it reports a verdict](0046-an-experiment-reports-validity-before-it-reports-a-verdict.md)
- [0047 — A case exposes two prompt variants: the task, and the task plus the harness](0047-a-case-exposes-two-prompt-variants-the-task-and-the-task-plus-the-harness.md)
- [0048 — A check that did not measure is not a failure](0048-a-check-that-did-not-measure-is-not-a-failure.md)
- [0049 — A bare arm is a masked runner, not a lab-root run](0049-a-bare-arm-is-a-masked-runner-not-a-lab-root-run.md)
- [0050 — A case ships its own tests](0050-a-case-ships-its-own-tests.md)
- [0051 — The harness ladder is one family of single-factor experiments](0051-the-harness-ladder-is-one-family-of-single-factor-experiments.md)
- [0052 — The installed manifest is the harness version axis](0052-the-installed-manifest-is-the-harness-version-axis.md)
- [0053 — An experiment is read back as prose](0053-an-experiment-is-read-back-as-prose.md)
- [0054 — A repository is audited before the lab runs anything on it](0054-a-repository-is-audited-before-the-lab-runs-anything-on-it.md)
- [0055 — The projection reads its adapter files from outside the mask](0055-the-projection-reads-its-adapter-files-from-outside-the-mask.md)
- [0056 — Cases are matched against runner capabilities, not the repository's language](0056-cases-are-matched-against-runner-capabilities.md)
- [0057 — A case is validated before it is allowed to measure anything](0057-a-case-is-validated-before-it-can-measure-anything.md)
- [0058 — The repository audit maps harness components to claims and derives cases and conditions from them](0058-the-audit-maps-harness-components-to-claims.md)
- [0059 — A design that cannot launch is not created](0059-a-design-that-cannot-launch-is-not-created.md)
- [0060 — Compare can ask a model to read its own table](0060-compare-can-ask-a-model-to-read-the-table.md)
- [0061 — A claude run started inside a clone must be told where the skills are](0061-a-claude-run-started-inside-a-clone-must-be-told-where-the-skills-are.md)
- [0062 — A check the environment failed is not a verdict](0062-a-check-the-environment-failed-is-not-a-verdict.md)
- [0063 — The context limit opencode is told is read off the serving host](0063-the-context-limit-opencode-is-told-is-read-off-the-serving-host.md)
- [0064 — An experiment shows its uncertainty](0064-an-experiment-shows-its-uncertainty.md)
- [0065 — The audit decides what code can decide](0065-the-audit-decides-what-code-can-decide.md)
- [0066 — Harness and model vary together only in a full grid](0066-harness-and-model-vary-together-only-in-a-full-grid.md)
- [0067 — A frontend case is graded in a real browser](0067-a-frontend-case-is-graded-in-a-real-browser.md)
- [0068 — A case can start from its own files](0068-a-case-can-start-from-its-own-files.md)
- [0069 — A model is judged by the tier it does reliably](0069-a-model-is-judged-by-the-tier-it-does-reliably.md)
- [0070 — The interface speaks English and Spanish](0070-the-interface-speaks-english-and-spanish.md)
- [0071 — A grader brings its own dependencies, and never the agent's tests](0071-a-grader-brings-its-own-dependencies-and-never-the-agents-tests.md)
- [0072 — A developer takes the harness home, and the docs follow the journey](0072-a-developer-takes-the-harness-home-and-the-docs-follow-the-journey.md)
- [0073 — A measurement names its real instrument and its reach](0073-a-measurement-names-its-real-instrument-and-its-reach.md)
- [0074 — The lab applies a local configuration and verifies what was served](0074-the-lab-applies-a-local-configuration-and-verifies-what-was-served.md)
- [0075 — Every arm is measured by the same instrument](0075-every-arm-is-measured-by-the-same-instrument.md)
- [0076 — Each step earns a reward, and the harness is pruned by ablation](0076-per-step-reward.md)
- [0077 — A drafted case writes its own grade, and says what it imports](0077-a-drafted-case-writes-its-own-grade.md)
- [0078 — A case can name its own machine, and its game can be played](0078-a-case-can-name-its-own-machine.md)
- [0079 — A hard case is paced in phases, and its agent cannot read its grade](0079-a-hard-case-is-paced-in-phases-and-cannot-read-its-grade.md)
- [0080 — A long run shows its progress, and asks before it is cut](0080-a-long-run-shows-its-progress-and-asks-before-it-is-cut.md)
- [0081 — Reasoning effort is a selectable part of the arm](0081-reasoning-effort-is-part-of-the-arm.md)
- [0082 — Models are compared on one case by the checks they pass, not by pass rate](0082-models-are-compared-on-one-case-by-checks-not-pass-rate.md)
- [0083 — A stopped run is retried from scratch or from its last completed step](0083-a-stopped-run-retries-from-scratch-or-from-its-last-step.md)
- [0085 — A project carries a skill profile, not the whole catalog](0085-a-project-carries-a-skill-profile-not-the-whole-catalog.md)
- [0086 — Pruning never trades quality for a smaller harness](0086-pruning-never-trades-quality-for-a-smaller-harness.md)
- [0087 — A case can ship the candidate skill it trials](0087-a-case-can-ship-the-candidate-skill-it-trials.md)
- [0088 — The lab measures propensity, not only capability](0088-the-lab-measures-propensity-not-only-capability.md)
- [0089 — A profile grows one trialled skill at a time](0089-a-profile-grows-one-trialled-skill-at-a-time.md)
- [0090 — The navigation is grouped by capability, and Home shows real runs](0090-the-navigation-is-grouped-by-capability.md)
- [0091 — A case that ships a skill offers its trial from the UI](0091-a-case-that-ships-a-skill-offers-its-trial.md)
- [0092 — A skill is trialled on a chosen base, and improved in an audited loop](0092-a-skill-is-trialled-on-a-chosen-base-and-improved-in-a-loop.md)
- [0093 — The lab is driven by guided flows with a live diagram](0093-the-lab-is-driven-by-guided-flows.md)
- [0094 — Codex and Gemini run on their own subscription login](0094-codex-and-gemini-run-on-their-own-subscription-login.md)
- [0095 — An ad hoc task runs on a copy and is applied on request](0095-an-adhoc-task-runs-on-a-copy-and-is-applied-on-request.md)
- [0096 — Antigravity CLI runs on a Gemini API key, never on a personal sign-in](0096-antigravity-cli-runs-on-a-gemini-api-key.md)
- [0097 — Antigravity CLI can run on the operator's own Google sign-in](0097-antigravity-cli-on-the-operators-google-sign-in.md)

- [0098 — Gameplay uses text actions and a separate simulation clock](0098-gameplay-uses-text-actions-and-a-separate-simulation-clock.md)
- [0099 — A local model is a door of its own](0099-a-local-model-is-a-door-of-its-own.md)
- [0100 — An ad hoc task carries its skill to try, and can review a pull request](0100-an-adhoc-task-carries-its-skill-to-try-and-can-review-a-pull-request.md)

- [0100 — Fixed games run as baked builds in a slim runtime](0100-fixed-games-run-as-baked-builds-in-a-slim-runtime.md)
- [0101 — The lab downloads models through the server's own API](0101-the-lab-downloads-models-through-the-servers-own-api.md)
- [0102 — A model plays a fixed game as a lab case](0102-a-model-plays-a-fixed-game-as-a-lab-case.md)
- [0103 — Watch a graded racing run again on its run page](0103-watch-a-graded-racing-run-again.md)
- [0104 — Healthtech is a family of three questions, and a patient is a fixed game](0104-healthtech-is-a-family-of-three-questions.md)
- [0105 — The interview language is part of the arm](0105-the-interview-language-is-part-of-the-arm.md)
- [0107 — A pooled gateway alias is its own arm](0107-a-pooled-gateway-alias-is-its-own-arm.md)
- [0108 — A harness proposal is an attempt in an improvement memory](0108-a-harness-proposal-is-an-attempt-in-an-improvement-memory.md)
- [0109 — A proposal waits until its problem reproduces](0109-a-proposal-waits-until-its-problem-reproduces.md)
- [0110 — A continuation may hand the workspace to another model](0110-a-continuation-may-hand-the-workspace-to-another-model.md)
- [0111 — Active now lists what runs, and reconciles sandboxes with docker](0111-active-now-reconciles-sandboxes-with-docker.md)
- [0112 — Runs worth keeping live in a library; the rest can be purged](0112-runs-worth-keeping-live-in-a-library.md)
- [0113 — A continuation may hand the workspace to another harness](0113-a-continuation-may-hand-the-workspace-to-another-harness.md)
- [0114 — A host helper opens a library export in a terminal](0114-a-host-helper-opens-an-export-in-a-terminal.md)
- [0115 — A repository checkup comes before the audit's decisions](0115-a-repository-checkup-comes-before-the-audits-decisions.md)
- [0116 — A 3D game case can be built for the browser](0116-a-3d-game-case-can-be-built-for-the-browser.md)
- [0117 — A browser game is played in a page with no origin](0117-a-browser-game-is-played-in-a-page-with-no-origin.md)
- [0118 — Godot is graded on Compatibility; Forward+ is for stills and movies](0118-godot-is-graded-on-compatibility-and-forward-plus-is-for-stills-and-movies.md)
- [0119 — An ad hoc task can start from a folder without git](0119-an-adhoc-task-can-start-from-a-folder-without-git.md)
- [0120 — Memory records attempts, and review comments reach it](0120-memory-records-attempts-and-review-comments-reach-it.md)
- [0121 — A pending run says what it waits for](0121-a-pending-run-says-what-it-waits-for.md)
- [0122 — A run can be paused where it is](0122-a-run-can-be-paused-where-it-is.md)
- [0123 — A step graded live is not graded again](0123-a-step-graded-live-is-not-graded-again.md)
- [0124 — A comparison is shared from the browser that shows it](0124-a-comparison-is-shared-from-the-browser-that-shows-it.md)
- [0125 — A failed check caps the rubric score](0125-a-failed-check-caps-the-rubric-score.md)
- [0126 — The Lab adopts sync protocol 2 and the harness of ml-python-base v2.5.0](0126-the-lab-adopts-sync-protocol-2.md)

## Why ADRs exist

Decisions are the highest-value context to preserve: code shows *what*, ADRs explain
*why*. They make reviews faster, prevent re-litigating settled questions, and give
agents the rationale they need to extend the system consistently. See
`docs/agentic-workflow.md`.

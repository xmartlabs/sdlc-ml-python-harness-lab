# ADR-0108: A harness proposal is an attempt in an improvement memory

## Status

Accepted, 2026-12-11.

## Context

The HEP proposal (`data/harness-proposals/<year>/HEP-YYYY-NNN.yaml`) is the record
of a change the lab asks the template to make. Before measuring, it already holds
most of what a self-improvement memory needs:

- the failure (`observation.failure_mode`);
- the change and the files it touches (`suggested_change`, `affected_artifacts`);
- a prediction (`validation.success_criteria`);
- provenance (`condition_hash`, a `metadata.json` checksum).

What it did not hold was everything after measuring:

- `links.validations` existed, but nothing wrote it;
- the statuses ended at `released`, so a change that did not help had nowhere to
  go except deletion;
- each proposal stood alone, so two attempts at the same root cause were not
  connected;
- `make harness-proposal` drafted from one audit and never read earlier
  proposals, so it could propose again what had already failed.

"Self-Improvement Memory Enables Continual Recursive Self-Improvement" (Yu et al.,
arXiv:2611.18856) measured this gap on harness optimization. The memory records,
per root-cause problem, every accepted attempt:

- what it changed;
- what it predicted it would fix, written before evaluation;
- what it actually fixed and missed;
- the setting it was measured in.

The full memory goes to the optimizer when the benchmark or the policy model
changes. It beat starting cold or carrying only the final harness in all ten
transfers tested. Recording only the problem names, without attempts and
outcomes, gave mixed results. The lab changes models often (new local models, new
tiers), which is the paper's cross-model setting.

## Decision

- **A proposal belongs to a problem.**
  - Every new HEP carries `problem_id` (`PRB-YYYY-NNN`) and `problem_name`.
  - The proposer chooses: it reuses a listed problem when the root cause matches,
    or answers `new`, and the lab allocates the next id.
  - A known id keeps its recorded name, so the model cannot rename a problem by
    restating it.
- **The proposer reads the memory.**
  - `make harness-proposal` loads every HEP on disk, groups them by problem
    (`improvement_memory.build_ledger`) and puts the ledger, unclipped, in the
    prompt before the audit.
  - For each attempt the ledger shows: what it changed and where, what it
    predicted, and each measured result with its verdict, the cases fixed or
    broken, the criteria for each arm, and the model and harness.
  - The system prompt adds four rules: match the problem, do not repeat a
    rejected change without saying what differs, treat a validated result as
    holding only for its model, and treat inconclusive as untested.
- **The proposer is grounded on real paths.** The proposal command now passes the
  template file listing, as the API path already did, and fails closed (exit 2) on
  a path that does not exist.
- **Measuring writes back.**
  - `make harness-proposal-outcome PROPOSAL=… EXPERIMENT=…` reads a
    baseline-versus-candidate experiment from the running lab API. It never opens
    the database from the host.
  - It reduces each finished run to the catalog metrics its artifacts support,
    takes the strict per-case movement (fixed, broken, unchanged), checks every
    success criterion on both arms, and appends a `ProposalOutcome`.
  - Outcomes are append-only. The same attempt measured on another model adds a
    second outcome instead of replacing the first.
- **The verdict is explicit, and quality comes first (ADR-0086).**
  - **rejected:** a case broke, or no case moved and a criterion was missed on
    values both arms recorded. A known miss outranks a criterion that could not
    be computed.
  - **validated:** a case was fixed, or a criterion the baseline missed is now met
    with every other criterion held.
  - **inconclusive:** the baseline already met every criterion and no case moved,
    or a criterion could not be computed (`repeated_command_max` is not in every
    harness's artifacts).
  - The status follows the newest verdict (`validated`, `rejected`,
    `inconclusive`). A rejected proposal stays on disk as a failed attempt.

## Consequences

- The proposal tree becomes the lab's improvement memory. It is versioned, so the
  memory is reviewed in diffs like code.
- Proposals written before this ADR still load. With no `problem_id` they stay
  out of the ledger, since they hold no outcome to learn from.
- A criterion on a metric the runs do not record reads as `inconclusive`, never
  as a silent pass or fail. The drafting catalog still offers
  `repeated_command_max`, so a reviewer should swap it for a computable metric
  before measuring.
- The public issue is unchanged. Outcomes carry experiment ids and model names,
  and stay private to the lab.
- The memory grows without bound. The paper loads it whole. If it outgrows the
  prompt, summarize per problem; do not drop attempts.

## Alternatives considered

- **Keep failed attempts in `memory/learnings.md`.** Prose with no prediction and
  no setting, read by the coding agent rather than by the proposer. That is the
  paper's problem-only memory, which did not reliably help.
- **A separate SIM JSON file.** It would duplicate the HEP fields and drift from
  them. The HEP already holds the attempt, so the memory is a view over HEPs.
- **Store outcomes in the database.** The proposal YAML is the reviewed source of
  truth (plan §6.1), and the database is disposable (ADR-0019).

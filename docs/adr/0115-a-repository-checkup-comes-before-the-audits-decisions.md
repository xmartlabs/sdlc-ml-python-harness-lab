# ADR-0115: A repository checkup comes before the audit's decisions

## Status

Accepted, 2026-12-15. Builds on [ADR-0065](0065-the-audit-decides-what-code-can-decide.md),
[ADR-0054](0054-a-repository-is-audited-before-the-lab-runs-anything-on-it.md) and
[ADR-0095](0095-an-adhoc-task-runs-on-a-copy-and-is-applied-on-request.md).

## Context

A colleague wanted to audit his team's repository and decide what to cut from its
harness. He first asked whether the lab called Claude's own audit. The lab's audit
wizard (ADR-0054) could answer part of his question, with three problems:

- **It asked for decisions before giving anything.** The wizard's steps set up an
  experiment: pick a case, pick arms, run. The deterministic checks (ADR-0065) cost
  nothing and already carry a fix each, yet they sat inside step 2 of 4, behind an LLM
  reading.
- **Its unit was the experiment.** Someone who does not program cannot choose "skills
  against the lab's minimal harness, five repetitions". They can act on "three guides
  do not say what they are for".
- **Not everything needs measuring.** A missing description or an unpinned tool is
  hygiene. The lab's own measurements of harness changes had given small, costly
  signals (11 runs per arm with an interval of [-0.42, +0.09]; three proposal cycles,
  none validated), so sending every finding to an experiment was the wrong default.

The entry had also become hard to find. ADR-0099 took *Your repo* out of Home's doors
and the sidebar.

## Decision

**The checkup is the entry.** *Repo check* (`/evaluate/checkup/<target>`, in the
sidebar) runs the deterministic checks on a registered repository and shows the result
at once. It calls no model, starts no run and stores nothing.

**Each finding has a kind, from a fixed table in code** (`harness_checkup.KIND_BY_CHECK`):

| Kind | What fixing it changes | Examples | Path |
|---|---|---|---|
| Safe fix | Nothing the agent reads or may do | a skill without a description, an unpinned MCP server | issue, prompt or apply |
| Worth measuring | What the agent reads | trimming the rules file | compare first |
| Team decision | What stops the agent or what it may do | a hook that blocks, permissions, the verify target | a question for the team |

- A model never assigns the kind. It must not be able to label as safe a change that
  alters how the agent works.
- A check the table does not know is a team decision, the most cautious kind.
- One check can describe two situations. A skill with no description is a safe fix. A
  skill with an off-format name is a team decision, because a rename changes how people
  call it. The table is keyed by `<check>:<status>` where they differ.

**The operator chooses what to optimize: token use, speed, quality, security, one or
several.**

- The choice orders the findings: first what helps a chosen objective and works
  against none, then what has to be measured, then the tensions, then what has no
  effect on what was chosen, and last what only works against an objective.
- Each finding says what fixing it does to each chosen objective: improves, worsens,
  to measure, or no effect.
  - A token effect is computed from the files: the tokens above the budget in the
    longest rules file, since each runtime loads its own.
  - A speed or quality effect is a hypothesis and is labelled as one.
- **Several objectives carry no weights.** A change is accepted if it improves at least
  one chosen objective and worsens none. A finding that serves one and works against
  another is flagged as a tension, and a person decides.
- **Success is a floor** for every objective but quality, whose own rule is that
  success rises ([ADR-0086](0086-pruning-never-trades-quality-for-a-smaller-harness.md)).
- *Speed* is the agent's minutes and turns on a task, which a run records. The lab does
  not measure a team's development speed.

**What each runtime reads before a task is shown per runtime**: the rules file it picks
up by itself, the files that one imports with an `@path` line, and the names and
descriptions of the skills for a runtime that lists them.

**Two checks join the eight of ADR-0065**, both decided by code:

- *The agent asks before it runs anything*: a committed permission rule that allows
  every shell command, a mode that skips the prompt, or a Codex config that turns off
  the sandbox or never asks. A comment that mentions the value is not the setting.
- *No credentials in the harness files*: key material in the rules files, skills,
  hooks, agents, commands, settings or `.mcp.json`. The evidence names the file and
  the kind of credential, never the value. Placeholders (`TOKEN=<your token>`),
  variables (`KEY=$KEY`) and code (`API_KEY = os.environ.get(...)`) are not findings.
  - A documentation sample is not a finding either: a password on loopback or on a
    reserved example domain (`postgresql://user:pass@localhost/app`), a placeholder
    where the password goes, a header whose token is a name
    (`Bearer YOUR_ACCESS_TOKEN`), a webhook that ends in `XXXX`. Vendored skills carry
    these, and a check that told a team to rotate one would not be believed the next
    time.
  - The sanitizer below does not make that distinction. It masks samples too, so a
    wrong guess about what is a sample cannot put a credential in an issue.

**The outputs act on what the operator marked.**

- **A sanitized issue** for the audited repository.
  - The lab builds a prefilled GitHub link and the operator opens it. The lab never
    publishes it.
  - Taken out before it is shown: the operator's own terms (a client or product name),
    the lab's hosts, credentials, home paths and private addresses.
  - "Credential" has one definition, shared with the secrets check
    (`harness_checks.secret_spans`): key formats, named secrets with a real-looking
    value, authorization headers, webhook URLs and passwords inside a URL. A long
    opaque string that no pattern named is masked too. This matters because a check's
    evidence quotes the repository, and a hook's command can carry a token.
  - Credentials are masked before the operator's terms. A mask cuts a pattern: a term
    that sits inside a token would leave the rest of the token unrecognized.
  - A finding about a credential never goes into an issue, and the issue does not say
    that one exists. The page tells the operator how many were left out.
- **A prompt for the team's own agent**, to paste into Claude Code, Codex or OpenCode
  inside the repository. It does not pass through the lab and is not sanitized.
- **Apply to my copy** hands that prompt to an ad hoc task (ADR-0095): a run on a
  frozen copy, a diff to review, and *Apply* writing uncommitted changes with *Undo*.
- **Measure first** points at what the lab can compare on a target today. See
  Consequences for what it cannot.

**An assistant explains and suggests, and changes nothing.**

- It is shown the findings, the opening of the rules files and what the operator says
  about the repository.
- That context is sent to the model for one answer. The call is not traced, because a
  trace would keep the context in the observability store. The lab keeps it in the
  browser only, and it is not an input of the issue or the prompt.
- Credentials are masked in everything sent to the model, by the same definition the
  issue uses (`harness_checkup.mask_credentials`), and the repository's text is marked
  as data, not instructions.
- The operator's terms to hide apply to the issue only. The assistant is sent the
  repository's name and text as they are, credentials aside: its job is to reason
  about that repository, and the operator's own context names the client anyway.
- Its suggestions (findings to mark, objectives to choose) are kept only when they name
  something that exists, and they apply only when the operator presses a button.
- The model is chosen per question, defaulting to `AUDITOR_MODEL`.

**One reading serves a burst of requests.** The page asks again whenever the operator
changes an objective, a mark or a term. The tree of a repository at its pin is kept for
two minutes, so those requests do not each fetch the mirror.

**The same classification runs outside the stack.** `make harness-check` prints each
finding's kind. The checks and the checkup use the standard library only.

## Consequences

- A developer or a non-developer gets something to act on before any decision, at no
  model cost.
- **Measuring one of the repository's own pieces away is still not built.** The lab can
  add to a target (extra skills, its own harness injected at `minimal` or `full`). It
  cannot run the repository without one rule section, skill or hook. *Measure first*
  says so and offers the workaround: apply the change on a branch and compare the two
  commits. A removal arm needs a change in the runner and in the experiment validator,
  and is its own decision.
- `make harness-check` now runs ten checks. A credential in a harness file is a
  failure, so a CI job gated on it can start failing. That is the intended effect.
- The plain-language texts live in the backend, in English and Spanish, as one
  catalogue for the page, the issue and the prompt. A new check without its text reads
  as its technical title, and a test fails until it is written.
- The kind table can be wrong. A check filed as safe that changes behaviour would skip
  measurement. The table is small, in one place and covered by a test, so a mistake is
  one line to fix.
- Per-runtime thresholds are not calibrated. Every runtime is compared with the same
  ~2,500-token budget ADR-0065 set.

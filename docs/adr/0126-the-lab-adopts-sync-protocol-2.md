# ADR-0126: The Lab adopts sync protocol 2 and the harness of ml-python-base v2.5.0

- **Status:** Accepted
- **Date:** 2026-12-25
- **Deciders:** Marcos Soto
- **Related:** [ADR-0011](0011-per-run-skill-ablation-and-staging.md),
  [ADR-0052](0052-the-installed-manifest-is-the-harness-version-axis.md),
  [ADR-0085](0085-a-project-carries-a-skill-profile-not-the-whole-catalog.md),
  [lab sync workflow](../harness-lifecycle/lab-sync-workflow.md)

## Context

The Lab carried a harness from an early template generation, at sync protocol 1. Template
v2.5.0 needs protocol 2: its adapter templates read skill metadata that only the newer sync
engine provides. `make harness-sync-preview REF=v2.5.0` stopped with exit code 4, as designed.

The Lab had also changed the engine it copied. It had its own skill profiles, a projection
into other repositories and a Gemini CLI tool, plus its own rules in some governed files.

## Decision

We will move the platform first and bring the governance with the template's own command, in
one reviewed change.

1. **Engine.** `src/ml_python_base/skills_sync/` is the v2.5.0 copy. Two Lab files stay beside
   it: `projection.py`, and `profiles.py`, now a thin layer that turns a harness level into
   the `skills_disabled` list of a run.
2. **Registry.** The v2.5.0 registry at `protocol = 2`, plus the Lab's `gemini` tool and the
   metadata of its own `review_pr` and `xmartlabs-branding` skills.
3. **Governance.** `make template-sync REF=v2.5.0`, then the Lab's own rules put back. The
   sync workflow page lists them.
4. **Callers.** Code that discovers skills passes the registry. Without it the runner writes
   vendored skills with no policy banner. A root with no registry still lists its skills,
   because scoring reads that list.
5. **Names.** `.github/skill-profiles.toml` becomes `.github/harness-levels.toml`. The web, the
   API and stored runs keep the word *profile*.
6. **Not adopted.** The template's permission rules in `.claude/settings.json` and
   `opencode.json`, which ask before a git command. They would act on every benchmark run and
   need their own test. The optional project documents (`docs/PRODUCT.md` and the others) are
   not adopted either, so the checkpoints that name them do nothing in the Lab yet.

`.harness-version.yaml` is written by `make harness-adopt` after the merge, not here.

## Expected outcome

- `make harness-sync-preview` exits 0 for a protocol 2 release.
- A run leaves the governed files unmodified, with and without skills disabled.
- From the merge, runs under the Lab's harness and injected runs carry the v2.5.0 rules, and
  their harness hash changes. Results from before and after are different conditions.

## Consequences

- Runs before and after the merge must not be pooled. `native` and `bare` runs do not change.
- The generated block of each adapter lists 28 skills in layers, with short summaries; the 29th is hidden.
- Generated OpenCode agents ask before a git command that changes history. In a headless run,
  that request has nobody to answer it.
- A future sync overwrites the Lab's rules again. They have to be put back each time.

## Observed outcome

2026-12-26, before the merge, in this repository: `make ci` passes. `make check` reports
4,887 passed and 7 skipped, against 4,703 passed and 7 skipped in the CI run of `main` at `d89789b`.
`make harness-sync-preview REF=v2.4.0`, a published protocol 2 release, exits 0. At `d89789b`
the Lab is at `protocol = 1` with no installed manifest, which the same check refuses with
exit code 4 (read from the code, not run).

Not yet observed: the preview of v2.5.0, which is not published yet; a candidate prepared with
`make harness-sync-branch`; a full, a reduced and a restored set of skills on the Lab's own
tree, which only the gate's tests cover, in temporary repositories; and a run with an agent on
the Lab's own adopted harness.

## Alternatives considered

- **Raise the protocol number only** — the check would pass and the templates would fail to
  render, or render without policies.
- **Keep the Lab's own skill profiles** — two definitions of the same subset would drift.
- **Take the template's governed files as they are** — it would drop the Lab's rules on shared
  usage and accounts, and describe gates the Lab does not have.

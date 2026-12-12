# Proposal workflow (evidence → sanitized issue)

Phase 3 of the harness continuous-improvement cycle turns a run's behavioral audit
into a durable, schema-validated, **versioned** proposal and a sanitized public
issue. Reviewed proposals are the source of truth; they live in a tracked tree,
separate from the git-ignored run data.

## Where proposals live

```
data/harness-proposals/<year>/HEP-<year>-NNN.yaml
```

Unlike `data/runs/` (git-ignored), this tree is **versioned** — it is the reviewed
record. IDs are `HEP-YYYY-NNN`, allocated per year. The YAML schema is the Pydantic
model in `src/harness_lab_app/harness_lifecycle/models.py`.

## Commands

| Target | Purpose |
|---|---|
| `make harness-reproduce RUN=<id> [REPS=2]` | Queue more runs under the evidence's exact condition, so the proposal can tell a repeating problem from a fluke (ADR-0109). |
| `make harness-proposal RUN=<id> [IMPROVE_MODEL=…] [DRY_RUN=1] [SKIP_REPRODUCTION=1] [FORCE=1]` | Draft a proposal from the run's audit; refuse unless the problem reproduces; print a sanitized issue preview. |
| `make harness-proposal-issue PROPOSAL=HEP-YYYY-NNN [CREATE=1] [DRY_RUN=1]` | Preview or file the public issue in `ml-python-base`, idempotently. |
| `make harness-proposal-outcome PROPOSAL=HEP-YYYY-NNN EXPERIMENT=<id> [CONTROL=…] [TREATMENT=…] [DRY_RUN=1]` | Read a baseline-vs-candidate experiment from the running lab and append the measured outcome to the proposal. |

`DRY_RUN=1` writes nothing to git or the filesystem. Issue creation requires an
authenticated `gh` and only runs with `CREATE=1`.

## End-to-end

1. Produce a run and its audit (`make bench-audit RUN=<id>`), then
   `make harness-reproduce RUN=<id>` and wait for those runs to finish.
2. `make harness-proposal RUN=<id>` — synthesizes a draft, allocates the next
   `HEP-<year>-NNN`, extracts run evidence (condition hash + `metadata.json`
   checksum), checks the problem reproduces, writes the YAML, and prints the
   sanitized issue preview.
3. **Review the YAML**: wording, target artifacts under `.github/…`, validation
   criteria, and that the public preview leaks nothing.
4. `make harness-proposal-issue PROPOSAL=<id> CREATE=1` — files the sanitized issue
   in `ml-python-base` (labels `lab-proposal`, `validation-required`), then records
   `links.source_issue` and appends an `issue_created` lifecycle event.
5. Measure the change before it ships: run an experiment with the current harness
   as the control arm and the changed one as the treatment, on the proposal's
   cases (for one skill, the staged v1-vs-v2 swap of ADR-0092), then
   `make harness-proposal-outcome PROPOSAL=<id> EXPERIMENT=<experiment>`.
6. If the verdict is `validated`, implement the change as a small `ml-python-base`
   PR linked to the proposal and issue, then cut a SemVer release (see the
   template's release lifecycle). If it is `rejected`, leave the proposal where it
   is: it is now a failed attempt the next proposer will read.

## Reproduce before proposing (ADR-0109)

One run is an anecdote. Before drafting, `make harness-proposal` counts the
other runs with the evidence's `condition_hash` and case:

- with fewer than two, it refuses; `make harness-reproduce` queues them;
- if two or more exist but have not finished, it says to wait;
- a run folder the lab has no row for is skipped.

`make harness-reproduce` pins a target repository to the evidence's full commit,
because the condition hash records the commit, not the ref.

After drafting, each finished sibling is checked against the draft's success
criteria. A sibling that misses one shows the problem. The problem reproduces
when at least half of the siblings show it. If it does not, the baseline already
meets the prediction and the experiment could only say `inconclusive`, so the
proposal is refused (`FORCE=1` overrides). The check is stored on the HEP as
`reproduction`.

The draft is grounded before that check:

- the prompt names the case and shows the evidence's recorded values;
- `steps` is defined as continuation sessions;
- only metrics the runs record are offered;
- `normalize_draft` cuts run ids back to cases and drops any criterion on an
  unrecorded metric, printing a note for each.

## Improvement memory (ADR-0108)

Each proposal is one **attempt** at a root-cause **problem** (`problem_id`,
`PRB-YYYY-NNN`). Together the proposals on disk are the lab's improvement
memory:

- **Read before proposing.** `make harness-proposal` groups every HEP by problem
  and puts the ledger in the drafting prompt. For each attempt it shows what
  changed, what was predicted, and what each measurement showed, with the model
  and harness it was measured on. The proposer either joins an existing problem
  or opens a new one, and must not repeat a rejected change without saying what
  differs.
- **Written after measuring.** `make harness-proposal-outcome` appends a
  `ProposalOutcome` with:
  - the criteria checked on both arms;
  - the cases fixed, broken or unchanged (a case passes for an arm only if every
    repetition passed);
  - a verdict.

  Outcomes are append-only, so measuring the same attempt on another model adds
  a result instead of replacing one.
- **Verdicts.**
  - `rejected`: a case broke, or no case moved and a criterion was missed. A
    known miss outranks a criterion that could not be computed.
  - `validated`: a case was fixed, or a criterion the baseline missed is now met.
  - `inconclusive`: the baseline already met every criterion, or a criterion
    could not be computed from the run artifacts.

  The proposal status follows the newest verdict.

Only measured runs count, for outcomes and for the reproduction check alike:

- `completed`;
- `awaiting_manual_score` (executed and validated, rubric score pending, so `composite` is unknown);
- `failed` for a reason that is a result about the agent: too slow, stalled, or its own error (ADR-0080). It counts as not passed, and its wall time comes from the run row when it wrote no `usage.json`.

Lab failures (endpoint down, lease lost, executor error) measure nothing and are left out. Dropping runs stopped for being too slow would hide exactly the runs that show a thrash problem. Each criterion is pooled over the
proposal's `suggested_cases` that ran, or over every case if none did:

- a median for amounts;
- the worst value for `interventions` and `repeated_command_max`;
- "every repetition" for `objective_passed`.

`repeated_command_max` is not recorded in every harness's artifacts, so a
criterion on it reads as `inconclusive`. Swap it for a computable metric when you
review the YAML.

## Guarantees

- **Stable identity & lifecycle.** Every proposal carries `schema_version`, a
  `HEP-YYYY-NNN` id, and an append-only `lifecycle` (`observed` → `proposed` →
  `issue_created` → `validated` / `rejected` / `inconclusive`).
- **Evidence integrity.** Each source run records its `condition_hash` and the
  SHA-256 of its `metadata.json`.
- **Idempotent issue linkage.** Once `links.source_issue` is set, re-filing is a
  no-op — public history is never silently rewritten.
- **Sanitized public output.** The issue is built from an explicit field allowlist
  (private run IDs and artifact paths are never surfaced — only aggregate condition
  hashes), then scanned for tokens, key material, home paths, internal endpoints,
  `.env` assignments, and private-repository links. Any hit blocks publication.

## Relationship to `make improve`

Both paths are supported; they answer different needs. `make improve RUN=<id>`
(`scripts/lab_improve.py`, and the **Propose improvements** → **Save** flow on the
run detail) is the light, everyday path: it synthesizes proposals into
`improvements.json`, feeds the cross-run **Improvements** worklist, and files issues
only when you pass `CREATE=1` — see [improvement-cycle.md](../improvement-cycle.md).
`make harness-proposal` is the rigorous HEP form for a proposal that will cross into
the template: stable IDs, schema validation, evidence checksums, lifecycle, and
sanitization.

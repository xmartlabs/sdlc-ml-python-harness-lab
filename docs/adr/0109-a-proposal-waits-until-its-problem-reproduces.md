# ADR-0109: A proposal waits until its problem reproduces

## Status

Accepted, 2026-12-11.

## Context

The first cycle under ADR-0108 drafted HEP-2026-001 from one Haiku run on
tetris-v2 (K-057). That run met the case contract in its first session, then kept
adding unrequested features for nine more and stopped only at the step budget. The
proposal predicted at most 4 steps. In the experiment, all three control runs
stopped at 2 steps on their own, so the change could never show and the verdict
was `inconclusive`. Twelve runs measured a problem the evidence had shown once.

The draft also needed three manual corrections before it could be measured:

- `suggested_cases` held the run id (`tetris-v2-K-057`), not the case;
- a criterion read `steps lte 180` against a cap of 10. The metric catalog
  described `steps` as "agent steps / turns", and the model never saw the
  evidence's recorded values;
- a criterion used `repeated_command_max`, which the run artifacts do not record,
  so it could only ever read as `inconclusive`.

## Decision

- **Reproduce first.**
  - `make harness-proposal` counts the other runs with the evidence's
    `condition_hash` and case, before any LLM call:
    - with fewer than two, it refuses and points to `make harness-reproduce`;
    - with two or more that have not finished, it says to wait. A running
      sibling has written its metadata but measured nothing yet;
    - a run folder the lab API has no row for (a host-side `make bench-run`) is
      skipped as unmeasured.
  - `make harness-reproduce RUN=<id> [REPS=2]` queues the missing ones through the
    lab API, copying the evidence's run axes so they land under the same
    condition. A target repository is pinned to the evidence's full commit SHA,
    because the hash records the commit, not the ref. Evidence with a target but
    no full commit is refused.
- **The symptom is the prediction, inverted.**
  - After drafting, each finished sibling run is checked against the draft's
    success criteria. A sibling that misses one shows the problem.
  - The problem reproduces when at least half of the siblings show it.
  - If it does not, the proposal is refused (exit 3), since the baseline would
    already meet the prediction. `FORCE=1` writes it anyway.
  - The check is stored on the HEP as `reproduction`: the runs, the ones with the
    symptom, and the verdict. It travels with the attempt into the improvement
    memory.
- **Ground the draft.**
  - The prompt carries an "Evidence run" block: the case id, `max_steps`, and the
    values the lab recorded for the evidence.
  - It states that `steps` counts continuation sessions, and that a threshold the
    evidence already meets predicts nothing.
  - The metric catalog offered to the model is limited to what run artifacts
    record (`outcomes.COMPUTABLE_METRICS`).
  - It maps thrash to `duration_min`, which every measured run has.
    `total_tokens` is missing for a run the lab stops for being too slow, which
    is exactly the run that thrashes.
- **Fix what the prompt cannot guarantee.** `normalize_draft` runs after the LLM:
  - it cuts run ids back to their case;
  - it puts the evidence case first;
  - it drops criteria on metrics the runs do not record;
  - it prints a note for each change.
- `SKIP_REPRODUCTION=1` keeps the single-run path for exploration. The HEP then
  carries no `reproduction`.

## Consequences

- A proposal costs at least two more runs of the evidence condition before it is
  drafted. On a local model that is up to an hour of wall time, which is cheaper
  than a twelve-run experiment that cannot conclude.
- The check reads the sibling runs through the lab API, which must be running.
  Run artifacts come from `data/runs/`, as in ADR-0108. The database is never
  opened from the host.
- A sibling with no value for a criterion's metric neither shows nor clears the
  symptom. Criteria limited to computable metrics make that rare.
- A run the case stopped for being too slow is a result, not noise (ADR-0080).
  Sibling checks and outcomes count it as not passed, with its wall time from
  the run row. Only lab failures are left out. Bonsai showed why this matters:
  its slowest reproduction run (K-067) was cut by the phase budget, and dropping
  it would have hidden the thrash the proposal is about.
- Reproduction is judged against the draft's own criteria. A badly chosen
  criterion can still pass the gate. The evidence block makes that less likely,
  and the reviewer still reads the YAML.

## Alternatives considered

- **Have the auditor read several runs.** It would still not test the specific
  prediction the proposal makes. The criteria are the thing being bet on, so they
  are what the siblings are checked against.
- **Run the experiment's control arm first, as a pilot.** It gives the same signal
  later and at higher cost: the arm is defined only after the change is staged.
  Sibling runs need nothing but the evidence's condition.

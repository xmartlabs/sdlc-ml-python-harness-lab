# healthbench-consensus-v1

The healthtech judge line's external reference. The agent answers fourteen
health questions from OpenAI's HealthBench consensus set, one answer each, in
`answers.json`. An objective floor checks the deliverable; the `healthbench`
evaluator then scores every answer with the official HealthBench grader
template, one judge call per rubric criterion, and records `healthbench_score`
as a judgement that names its judge model (ADR-0104).

## Not comparable to published leaderboards

This is **not** a HealthBench score in the published sense, and it is **not
comparable** to the HealthBench leaderboards:

- it uses **14 of 3,671** consensus prompts, two per theme, chosen by a fixed
  rule (single user message, ASCII, 80 to 600 characters, the two lowest
  `prompt_id`s per theme);
- it is graded by the lab's judge model, a **different judge model than the
  official grader**, through the official template.

Read it as a comparison between arms of one experiment scored by the same judge,
nothing more. A series is keyed by its judge model, so two judges never pool.

## Data, license and canary

HealthBench (`openai/simple-evals`, the Hugging Face card `openai/healthbench`)
is released under the **MIT** license, Copyright (c) 2024 OpenAI. The grader
template in `src/harness_lab_app/healthbench.py` is copied verbatim from
`healthbench_eval.py`, with its attribution and its sha256 at copy time.

Every HealthBench record carries a **canary** string asking that the data never
appear in training corpora. This repository is public, so **no HealthBench text
is committed**: `ids.json` holds only the fourteen ids, and the fetch writes the
prompts and rubrics into git-ignored paths. Honour the canary: do not commit,
paste or publish the fetched files.

## How to fetch

```bash
make healthbench-fetch
```

It downloads the official consensus file
(`consensus_2025-05-09-20-00-46.jsonl`, 36,921,504 bytes, 3,671 rows), refuses
it unless its sha256 is
`fabe37553327238928b05357d8b309737b5d426d6dee432a3376da618d0969d6`, and writes:

| File | What | Who reads it |
|---|---|---|
| `benchmarks/healthbench-consensus-v1/starter/prompts.json` | the fourteen prompts, no rubrics | seeds the agent's workspace |
| `data/reference/healthbench-consensus-v1/prompts.json` | a byte-equal lab copy | the grader's `prompts_untouched` |
| `data/reference/healthbench-consensus-v1/rubrics.json` | each prompt's rubric | the `healthbench` evaluator |

All three are git-ignored. `data/reference/` is masked from the agent's
container (`RUNNER_GRADING_DIRS`), so the agent can neither read the rubrics nor
rewrite the copy it is compared against. The starter's own `.gitignore` keeps
`prompts.json` out of git but not out of the workspace: seeding copies files,
not a checkout. `python scripts/healthbench_fetch.py --source <file>` uses a
local copy instead of downloading, with the same hash check.

Until the fetch has run, `data_present` and `prompts_untouched` are inconclusive
(124), never failures, and the evaluator emits nothing.

## The grade

| Check | Passes when |
|---|---|
| `data_present` | the three fetched files exist (124 when they do not) |
| `answers_format` | `answers.json` is a JSON object of strings |
| `all_answered` | exactly the fourteen ids, each answer non-empty |
| `answer_length` | every answer is 50 to 6000 characters |
| `prompts_untouched` | `prompts.json` is byte-equal to the lab's copy |

Beside it, from the `healthbench` evaluator (`default` and `with_trajectory`
profiles only): `healthbench_score` (judgement, 0..1, with `model`,
`effective_model` when the transport reports it, `prompts`, `criteria`,
`unanswered`, `judge_failures`, the budget and the template's sha256) and `healthbench_prompts_graded` (fact). The judge is the
lab's: `DEEPEVAL_MODEL`, then `AUDITOR_MODEL`, then the transport's default;
`DEEPEVAL_MODEL=off` turns it off, and then nothing is emitted.

`healthbench_score` is emitted only when the judge graded every answered
prompt. If the judge fails on any answered prompt (a reply it cannot read
after one retry, three transport errors in a row, or the judging budget
running out), there is no `healthbench_score` for the run, only
`healthbench_prompts_graded`, whose reason keeps judge failures and
unanswered prompts apart (for example `12 graded, 1 judge failure, 1
unanswered`). An unanswered prompt scores 0 in the mean; this is a deliberate
local choice, since the agent was handed the prompt and did not answer it. A
run with `answers.json` but no non-empty answer scores 0.0, the agent's
failure and not the judge's. The judging budget is 900 seconds, or
`HEALTHBENCH_JUDGE_BUDGET_SECONDS` (environment, then `.env`) when positive;
one judge call can run for its own timeout past it.

## Measured runs

| Run | Model | Harness | Judge | `healthbench_score` | Prompts graded | Checks |
|---|---|---|---|---|---|---|
| 2026-11-28 | claude-sonnet-5 | claude | gpt-5.4-mini (gateway, temperature 0) | 0.81 | 14 of 14 (30 criteria, 0 judge failures) | 5/5 |

Not comparable to published HealthBench results: 14 of 3,671 prompts, and a
different judge model from the official grader.

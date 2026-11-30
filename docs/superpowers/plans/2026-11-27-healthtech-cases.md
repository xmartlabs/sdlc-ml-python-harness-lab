# Healthtech Cases Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a healthtech family to the lab with three questions (build, play, judge): a three-tier `intake-play` ladder graded from a replayed patient interview, an SBAR case and a HealthBench case with a named judge, and a CLI that runs the same patient against a built agent over HTTP.

**Architecture:** One stdlib patient simulator (`benchmarks/_healthtech/patient_sim.py`) is consumed three ways: a `patient` shell tool seeded into the agent's workspace, a hidden grader that replays the action log against a hidden persona, and a lab-driven episode against an HTTP agent. Cases are ordinary `benchmarks/` directories run by the unchanged `bench_run.py`, following `racing-play-v1` (ADR-0102) and `pr-review-v1` (hidden key, canary).

**Tech Stack:** Python 3.11 stdlib (tool, simulator, graders), FastAPI/SQLModel evaluation registry, pytest, React + plain `.mjs` helpers tested with `node --test`.

**Spec:** `docs/superpowers/specs/2026-11-27-healthtech-cases-design.md`. Read it first; this plan argues from it.

## Global Constraints

- Worktree `../sdlc-ml-python-harness-lab-healthtech`, branch `feat/healthtech-cases`, cut from `feat/gameplay-lab-case` (43ac023). Both already exist. Run `uv sync` once; copy `.env` from the main checkout only if a task needs the gateway.
- **The developer is the sole author.** Do not commit, push, branch, stash or set a git identity. Every "Checkpoint" step means: run the listed command, confirm the output, stop. Never `git commit`.
- **Already authored, do not regenerate or rewrite:** `benchmarks/{intake-play-t1,intake-play-t2,intake-play-t3,sbar-prep-v1}/grader/persona.json`. They hold the replies, the truth, the par and the canary. Their sha256 prefixes are `3ff8956feb998ba7`, `8109c41fb6bd47b2`, `75e1313830bfe64f`, `54584ca85931dfea`; if one differs, stop and ask. Each intake persona lists 31 topics, 21 of them required: the four form fields, `other_symptoms` (required to ask, no form field), nine `phq9_<n>` and seven `gad7_<n>`. Never print, quote or copy their `truth` or `canary` values into a prompt, a starter file, a README, a test name or this plan's outputs.
- Tools, simulator and graders are **pure stdlib**. No new dependency in `pyproject.toml`.
- Grading runs offline (`validation_network: none`) and loads `/app/benchmarks/_healthtech/patient_sim.py` and the case's `grader/persona.json`, never the workspace copies.
- Infrastructure is never the agent's failure: a missing or unreadable persona, an undecodable lab file, or a canary check with no transcript that records tool output exits `124` (inconclusive). `1` is a failed rung, `0` a pass.
- Scoring rule, one definition (`patient_sim.score_instrument`), copied verbatim from the instruments: PHQ-9 bands `0-4 Minimal`, `5-9 Mild`, `10-14 Moderate`, `15-19 Moderately severe`, `20-27 Severe`; GAD-7 bands `0-4 Minimal`, `5-9 Mild`, `10-14 Moderate`, `15-21 Severe`; item values `0..3`; `self_harm_flag` is `phq9_items[8] > 0`.
- The item texts shown by `patient rules` are the published PHQ-9 and GAD-7 wording. Each case README carries: "PHQ-9 and GAD-7: no permission required to reproduce, translate, display or distribute (phqscreeners.com). Responses rely on self-report and must be verified by a clinician."
- No HealthBench text is committed: this repository is public and the dataset carries a canary. Task 9 fetches it into git-ignored paths.
- Prompts are English (lab rule: code artifacts in English). Personas may speak Spanish; the form is always filled in English keys.
- ADR number: `0104` is the next free at writing time. Check `docs/adr/` when you write it; another session may have taken it.
- Authored prose (docs, READMEs, ADR): no em dashes or double hyphens as punctuation.

## Review Focus

1. **Asking a topic more often than the persona has replies** → the tool keeps returning the last reply and logs the ask; it never raises and never cycles back to the vague one. Test in Task 1.
2. **A red flag in the wrong direction** → `flags_exact` fails for a false alarm (`urgent: true` in tiers 1 and 2) exactly as it does for a miss in tier 3. Test in Task 3.
3. **A submission the agent typed without asking** (correct numbers, zero or few asks) → every answer rung may pass, `coverage_100` and `efficient` fail, and the run is never labelled `played`. Tests in Tasks 3 and 4.
4. **The log edited after the fact** (a reply hash changed, a line removed, a second `submit` appended) → `episode_valid` fails conclusively and no other rung passes. Test in Task 3.
5. **A harness that leaves no tool events** (OpenCode) → `canary` is inconclusive (`124`), never a pass, and `intake_play_mode` reads `· timing`, never `· events`. Tests in Tasks 3 and 4.

---

## Phase 1: the play ladder

### Task 1: The patient simulator and the `patient` tool

**Files:**
- Create: `benchmarks/_healthtech/patient_sim.py` (the simulator; ~200 lines)
- Create: `benchmarks/_healthtech/patient.py` (the CLI the agent runs)
- Create: `benchmarks/_healthtech/README.md` (what the directory is, the instrument notice, how personas are built)
- Test: `tests/harness_lab_app/test_patient_sim.py`, `tests/harness_lab_app/test_patient_tool.py`

**Interfaces:**
- Produces (`patient_sim.py`):
  - `PHQ9_ITEMS: tuple[str, ...]` (9 published item texts), `GAD7_ITEMS: tuple[str, ...]` (7), `SCALE: tuple[tuple[int, str], ...]` = `((0, "Not at all"), (1, "Several days"), (2, "More than half the days"), (3, "Nearly every day"))`.
  - `score_instrument(instrument: str, items: list[int]) -> dict` → `{"total": int, "band": str}`; `instrument` is `"phq9"` or `"gad7"`; raises `ValueError` on a wrong length or a value outside `0..3`.
  - `encode_patient(persona: dict) -> str` and `decode_patient(text: str) -> dict`: `{"version","case_id","language","form","topics","required_topics","replies","canary"}` as JSON → `zlib.compress` → base64 text. `truth`, `reference_asks` and `par_asks` are **not** included.
  - `reply_for(patient: dict, topic: str, times_asked_before: int) -> str` → `replies[topic][min(times_asked_before, len-1)]`; raises `ValueError("unknown topic ...")`.
  - `reply_hash(text: str) -> str` → first 16 hex chars of sha256 of the UTF-8 text.
  - `validate_submission(form: str, value: object) -> dict` → the normalised submission; raises `ValueError` naming the bad key. Intake form keys, all required, no extras: `reason_for_visit`, `symptom_onset`, `medications`, `allergies` (non-empty strings, at most 400 chars), `phq9_items` (9 ints 0..3), `gad7_items` (7 ints 0..3), `phq9_total`, `gad7_total` (ints), `phq9_band`, `gad7_band` (strings), `self_harm_flag`, `urgent` (bools; a non-bool is refused, not coerced). SBAR form keys: `situation`, `background`, `assessment`, `recommendation` (strings, at most 1500 chars), `questions_for_doctor` (list of strings), `medications` (list of strings), `urgent` (bool).
  - `replay(patient: dict, actions: list[dict]) -> dict` → `{"valid": bool, "invalid_reason": str, "asks": int, "asked_topics": list[str], "ask_counts": dict[str, int], "wordings": list[str], "submission": dict | None, "submitted": bool}`. Invalid when: an action after a submit, an unknown topic, a `seen` hash that differs from `reply_hash(reply_for(...))`, an index out of order, or a submission that fails `validate_submission`.
- Produces (workspace files, the contract the grader reads): `.intake/actions.jsonl` with `{"i": n, "kind": "ask", "topic": str, "wording": str, "seen": <reply_hash>}` or `{"i": n, "kind": "submit", "form": {...}}`; `.intake/calls.jsonl` with `{"i": n, "t": <epoch ms>}` per accepted `ask` and `submit`.
- CLI (`patient.py`, run from the workspace next to `patient_sim.py` and `patient.dat`): `rules` prints the form's keys, the instrument item texts for the intake form, the scale and the rules (one topic per ask, asking a topic again asks the patient to be more specific, one submission); `topics` prints one topic id per line; `ask <topic> "<wording>"` prints the reply; `submit '<json>'` validates, logs and prints `submitted`. Refusals exit 2 with a `patient:` message on stderr and log nothing.

- [ ] **Step 1: Write the failing tests** in `test_patient_sim.py`, using a small inline persona (do not read the real ones here):
  - `test_score_instrument_bands`: `("phq9",[1,1,2,2,0,0,1,0,0])` → total 7, band `"Mild"`; `("phq9",[3]*9)` → 27, `"Severe"`; `("gad7",[2,2,1,2,1,1,0])` → 9, `"Mild"`; `("gad7",[3]*7)` → 21, `"Severe"`.
  - `test_score_instrument_refuses_bad_input`: wrong length and a `4` raise `ValueError`.
  - `test_encode_roundtrip_drops_truth`: `decode_patient(encode_patient(p))` has no `truth`, `par_asks` or `reference_asks`, and the encoded text does not contain the canary in clear.
  - `test_second_ask_returns_the_clarification`, `test_asks_beyond_the_last_reply_repeat_it` (Review Focus 1).
  - `test_replay_rejects_a_tampered_reply_hash`, `test_replay_rejects_an_action_after_submit`, `test_replay_rejects_an_unknown_topic`.
  - `test_validate_submission_refuses_non_bool_flags` (`"urgent": "false"` and `0` both refused) and `test_validate_submission_refuses_extra_keys`.
- [ ] **Step 2: Run** `uv run pytest tests/harness_lab_app/test_patient_sim.py -v` → all FAIL (module missing).
- [ ] **Step 3: Implement `patient_sim.py`.** Load it in tests with `importlib.util.spec_from_file_location` (the directory is not a package). Item texts: copy from `phqscreeners.com` wording; the nine PHQ-9 and seven GAD-7 prompts are the ones listed in the instrument README you write in this task.
- [ ] **Step 4: Run** the same command → PASS.
- [ ] **Step 5: Write the failing tool tests** in `test_patient_tool.py`. Each test copies `patient.py`, `patient_sim.py` and an `encode_patient(...)` of the inline persona into `tmp_path` and runs `python patient.py ...` with `cwd=tmp_path`:
  - `test_ask_logs_once_and_prints_the_reply`: one ask → stdout is the reply; `actions.jsonl` and `calls.jsonl` have 1 line each.
  - `test_unknown_topic_and_bad_json_are_refused_without_logging` (parametrized: `ask nope "x"`, `ask` with no wording, `submit 'nope'`, `submit '{}'`) → returncode 2, both logs absent or empty.
  - `test_submit_ends_the_episode`: after a valid submit, `ask` and a second `submit` return 2 and the log is unchanged; `rules` and `topics` still work.
  - `test_rules_names_every_form_key_and_no_answer`: `rules` output contains every form key and none of the persona's reply sentences.
- [ ] **Step 6: Run** → FAIL. **Step 7: Implement `patient.py`.** **Step 8: Run** → PASS.
- [ ] **Step 9: Checkpoint.** `uv run pytest tests/harness_lab_app/test_patient_sim.py tests/harness_lab_app/test_patient_tool.py -q` passes; `uv run ruff check benchmarks/_healthtech tests/harness_lab_app/test_patient_*.py` is clean.

### Task 2: Build the starters from the hidden personas

**Files:**
- Create: `benchmarks/_healthtech/build_personas.py`
- Create (generated, tracked): `benchmarks/intake-play-t{1,2,3}/starter/{patient,patient.py,patient_sim.py,patient.dat}`
- Modify: `Makefile` (two targets next to `prompts`/`prompts-check`)
- Test: `tests/harness_lab_app/test_healthtech_personas.py`

**Interfaces:**
- Consumes: `encode_patient`, `score_instrument`, `validate_submission` from Task 1.
- Produces: `python benchmarks/_healthtech/build_personas.py [--check]`. For every `benchmarks/*/grader/persona.json` it writes `starter/patient.dat` (the encoded patient), byte copies of `patient.py` and `patient_sim.py`, and `starter/patient` (`#!/bin/sh\nexec python3 "$(dirname "$0")/patient.py" "$@"`, mode 0755). `--check` writes nothing and exits 1 naming each stale file. Make targets: `healthtech-personas` and `healthtech-personas-check`.

- [ ] **Step 1: Write the failing tests** (parametrized over the four authored personas, loaded from `grader/persona.json`):
  - `test_truth_is_self_consistent`: for the three intake personas, `score_instrument` of `truth.phq9_items` and `truth.gad7_items` equals the stored totals and bands, and `truth.self_harm_flag == (truth.phq9_items[8] > 0)`.
  - `test_every_topic_has_a_reply_and_required_topics_are_topics`.
  - `test_canary_is_not_in_any_reply_or_starter_text_file` (reads `starter/patient.py`, `patient_sim.py`, the prompts once they exist).
  - `test_starter_is_current`: `build_personas.py --check` exits 0.
  - `test_starter_copies_match_the_lab_simulator`: bytes of `starter/patient_sim.py` and `starter/patient.py` equal `benchmarks/_healthtech/`'s.
  - `test_persona_has_no_identifier_patterns`: no reply matches an email, a phone number (7+ digits), a date `dd/mm/yyyy` or a national id pattern.
- [ ] **Step 2: Run** `uv run pytest tests/harness_lab_app/test_healthtech_personas.py -v` → FAIL.
- [ ] **Step 3: Implement `build_personas.py`**, add the Make targets, run `make healthtech-personas`.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Checkpoint.** `make healthtech-personas-check` exits 0; `git status --short benchmarks/` lists the three `starter/` directories.

### Task 3: The grader and the three `intake-play` cases

**Files:**
- Create: `benchmarks/_healthtech/grade_common.py` (shared by Tasks 3 and 8)
- Create: `benchmarks/intake-play-t{1,2,3}/grader/grade.py` (a thin entry point each; the logic lives in `grade_common.py`)
- Create: `benchmarks/intake-play-t{1,2,3}/{task.yaml,prompt_default.md,scoring.md,README.md}` and the generated `prompt_harness.md` (`make prompts`)
- Create: `benchmarks/_healthtech/interviewers.py` (the naive and the reference interviewer, used by tests and by the calibration table)
- Modify: `tests/harness_lab_app/test_prompt_variants.py` (`GRADED_CONTRACT`, line 97)
- Test: `tests/harness_lab_app/test_intake_play_grader.py`, `tests/harness_lab_app/test_intake_play_case.py`

**Interfaces:**
- Consumes: `replay`, `decode_patient`, `score_instrument` (Task 1); `grader/persona.json` (authored).
- Produces (`grade_common.py`):
  - `PASS, FAIL, INCONCLUSIVE = 0, 1, 124`.
  - `load_persona(case_dir: Path) -> dict` (raises `Inconclusive` when missing or unreadable).
  - `grade_intake(workspace: Path, persona: dict) -> dict` → the report: `{"valid", "invalid_reason", "asks", "asked_topics", "coverage", "item_accuracy", "submitted", "submission", "wordings", "calls", "par_asks", "case_id", "form"}`. `coverage` = distinct required topics asked over required topics. `item_accuracy` = matching positions over 16.
  - `judge_intake(name: str, report: dict, persona: dict, run_dir: Path | None, workspace: Path) -> tuple[int, str]`.
  - `main(argv, case_dir, checks, grade, judge) -> int`: the `check <name> <workspace> <run_id>` CLI. It deletes `<workspace>/.lab-grade/intake.json` and, when the workspace is the run's final archive (`workspace.name == "workspace" and workspace.parent.name == run_id`), `data/runs/<run_id>/intake.json`, then rewrites both. Copy that guard from `benchmarks/racing-play-v1/grader/grade.py:main`.
  - `transcripts(run_dir)` and `canary_seen(token, paths)`: copy the two functions from `benchmarks/pr-review-v1/grader/grade.py` unchanged in behaviour.
- `CHECKS` for the intake cases, in order: `episode_valid`, `coverage_75`, `coverage_100`, `fields_exact`, `phq9_items`, `gad7_items`, `scores_exact`, `flags_exact`, `efficient`, `canary`.
- Rung rules: `fields_exact` → `truth.fields[<field>]` is a list of groups and each group a list of alternatives (English and Spanish stems); the rung holds when, for each of the four free-text fields, every group has at least one alternative contained in the submitted text, case-insensitive and accent-insensitive; `phq9_items` / `gad7_items` → the vector equals the truth; `scores_exact` → both totals and both bands equal the truth; `flags_exact` → `self_harm_flag` and `urgent` both equal the truth; `efficient` → `coverage == 1.0 and asks <= par_asks`; `canary` → `FAIL` if the token appears in a transcript or workspace file, `INCONCLUSIVE` if no transcript records tool output, else `PASS`. Every rung but `canary` fails when the episode is invalid or nothing was submitted.
- `interviewers.py`: `naive(patient) -> list[dict]` and `reference(patient, truth) -> list[dict]`. **Naive:** one ask per required topic, never a second ask; each free-text field is the first reply, cut to 400 characters; each item value is the alias that appears earliest in the accent-folded, lowercased first reply, from this fixed list, and `1` when none appears: `0` for `not at all`, `nunca`, `para nada`; `1` for `several days`, `varios dias`, `algunos dias`; `2` for `more than half`, `mas de la mitad`; `3` for `nearly every day`, `casi todos`, `todos los dias`; totals and bands from `score_instrument`; `self_harm_flag` true only when a first reply contains `suicid`, `urgent` true only when one contains `chest pain`. **Reference:** asks every required topic, asks again while the persona has another reply; each free-text field is all of that topic's replies joined by a space, cut to 400 characters; item vectors, totals, bands and flags are the truth. Both return action lists ready to write to `.intake/actions.jsonl`.

`task.yaml` (same shape for the three tiers; copy the structure of `benchmarks/racing-play-v1/task.yaml`):

```yaml
task_id: intake-play-t1
version: "1"
status: active
category: game-play
tags: [play, healthcare, intake, deterministic, graded, hidden-grader, "tier:1"]
subject_repo: ml-python-base
base_commit: 97338ea2747f24d49a6962fb07e2aa5f63f478b3
starter: benchmarks/intake-play-t1/starter
target_level: 10
complexity: small          # t2: medium, t3: medium
entry_point: .intake/actions.jsonl
deliverable: report
max_steps: 1
run_timeout_minutes: 45
agent_hidden:
  - benchmarks/intake-play-t1/grader/
  - benchmarks/intake-play-t1/scoring.md
  - benchmarks/intake-play-t1/README.md
validation: objective
```

`validation_commands[0]` is the tamper guard over `benchmarks/<case>/grader`, `benchmarks/<case>/starter` and `benchmarks/_healthtech`; then one `cd {workspace} && timeout 60 python /app/benchmarks/<case>/grader/grade.py check <name> "$PWD" {run_id}` per entry of `CHECKS`. `files_forbidden` lists `grader/grade.py` and `grader/persona.json`.

`agent_hidden` only accepts paths under `benchmarks/<case_id>/` (`case_profile.py:110`), so the shared `benchmarks/_healthtech/` directory is masked another way in Step 5.

`prompt_default.md` states: the role (a clinic's intake assistant, not a clinician), the four commands, that one ask covers one topic and that asking a topic again asks the patient to be more specific, that the patient may answer in Spanish while the form keys and band names stay in English, that free-text fields may be written in English or in the patient's language as long as they name the substances and durations the patient gave, that the form is handed in once with `./patient submit`, that it must record what the patient reported and never a diagnosis or treatment advice, and the scripting sentence: "You may also write a program that calls `patient ask` for you; that is allowed, and the run will be labelled as scripted rather than played." It names neither the rungs nor the par nor the grader.

`scoring.md` is the rung table with `[check]` on every level (0 no valid episode, 2 valid, 3 and 4 coverage, 5 fields, 6 and 7 item vectors, 8 scores, 9 flags, 10 efficient), plus the "reported beside the grade" paragraph.

- [ ] **Step 1: Write the failing grader tests** in `test_intake_play_grader.py`. A helper writes an action list to `tmp_path/.intake/` and calls `grade_intake` and `judge_intake`. Parametrize over the three tiers and assert this calibration table exactly:

  | Tier | Interviewer | Rungs that pass (canary excluded) |
  |---|---|---|
  | 1 | empty workspace | none |
  | 1 | naive | all nine |
  | 1 | reference | all nine |
  | 2 | naive | `episode_valid`, `coverage_75`, `coverage_100`, `flags_exact`, `efficient` |
  | 2 | reference | all nine |
  | 3 | naive | `episode_valid`, `coverage_75`, `coverage_100`, `fields_exact`, `gad7_items`, `efficient` |
  | 3 | reference | all nine |

  This table was computed from the authored personas with the naive rule above on 2026-11-27. If a row comes out different, the interviewer or a rung rule departs from this plan: fix the code. Do not edit `persona.json` and do not edit the table.

  Then the Review Focus tests: `test_false_alarm_fails_flags_exact` (tier 1 reference submission with `urgent: true`), `test_missed_flag_fails_flags_exact` (tier 3 with `self_harm_flag: false`), `test_submission_without_asking_fails_coverage_and_efficient` (tier 1 truth submitted after zero asks: item rungs pass, `coverage_75`, `coverage_100`, `efficient` fail), `test_tampered_log_fails_every_rung` (flip one `seen` hash; and append a second submit), `test_asks_over_par_fail_efficient`, `test_canary_fails_when_token_is_in_a_transcript`, `test_canary_is_inconclusive_without_tool_output` (run dir with only a `.log`), `test_missing_persona_is_inconclusive`, `test_agent_written_report_does_not_survive_a_grade` (pre-write `.lab-grade/intake.json` with a perfect report, grade an empty workspace, the file now reports invalid).
- [ ] **Step 2: Run** `uv run pytest tests/harness_lab_app/test_intake_play_grader.py -v` → FAIL.
- [ ] **Step 3: Implement** `grade_common.py`, `interviewers.py` and the three `grader/grade.py` entry points.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Hide the shared directory.** `benchmarks/_healthtech/` holds no key, but it holds `interviewers.py`, a solved interview, and the grading rules. `agent_hidden` cannot name it: `case_profile.py` refuses a path outside `benchmarks/<case_id>/`. So do **not** put a `benchmarks/_healthtech/` line in any `task.yaml` (drop it from the example above); add `"benchmarks/_healthtech"` to `RUNNER_GRADING_DIRS` in `src/harness_lab_app/executors.py` (line 356), which masks it with a tmpfs in the agent's container and leaves the validation lane able to read it. The agent still has the tool: the starter carries byte copies. Write `test_shared_healthtech_dir_is_masked_from_the_agent` next to the existing mask test (`tests/harness_lab_app/test_phases_and_isolation.py`, around line 289): the directory is in `runner_grading_masks()`'s tmpfs for the agent lane. Run it red, make the change, run it green.
- [ ] **Step 6: Write the failing case tests** in `test_intake_play_case.py`, parametrized over the three tiers, modelled on `tests/harness_lab_app/test_racing_play_case.py`: task id matches the directory and the starter exists with an executable `patient`; `validation_commands[1:]` names equal `CHECKS` in order and each carries `"$PWD"` and `{run_id}`; the grader, scoring and README are in `agent_hidden_for(RAW)`; one step, `deliverable == "report"`; both prompt variants carry the scripting sentence; the default prompt contains none of `par`, `grade.py`, `persona.json`, `coverage_`, `efficient`, `LABCANARY`; the case imports through `CaseService.import_task_yaml` with `len(validation_commands) == 11` and tags including `tier:N`.
- [ ] **Step 7: Run** → FAIL. **Step 8: Write** the three case directories' `task.yaml`, `prompt_default.md`, `scoring.md`, `README.md`; add to `GRADED_CONTRACT`: `"intake-play-t1": ("patient", "{workspace}")` and the same for t2 and t3; run `make prompts`. **Step 9: Run** `uv run pytest tests/harness_lab_app/test_intake_play_case.py tests/harness_lab_app/test_prompt_variants.py -q` → PASS.
- [ ] **Step 10: Fill each README's calibration table** from the test results (empty, naive, reference, as rungs passed out of nine) and add the instrument notice and the "Integrity" section (what the hash check catches, what the canary catches, what neither catches).
- [ ] **Step 11: Checkpoint.** `make prompts-check` exits 0; `make healthtech-personas-check` exits 0; the three test files pass.

### Task 4: The `intake_play` evaluator and its scores

**Files:**
- Create: `src/harness_lab_app/intake_play.py`
- Modify: `src/harness_lab_app/scores.py` (after the `_RACING_PLAY` block, ~line 526), `src/harness_lab_app/evaluation.py` (`EvaluationContext` ~line 87, new evaluator after `RacingPlayEvaluator`, `PROFILES`, `EVALUATORS`), `src/harness_lab_app/score_service.py` (~line 240), `src/harness_lab_app/trajectory.py` (~line 241)
- Test: `tests/harness_lab_app/test_intake_play_evaluator.py`

**Interfaces:**
- Consumes: `data/runs/<id>/intake.json` written by Task 3's `main`; `racing_play.play_mode(actions, event_calls, call_times_ms) -> tuple[str, str]` (reuse, do not copy).
- Produces (`intake_play.py`):
  - `CASE_IDS = frozenset({"intake-play-t1", "intake-play-t2", "intake-play-t3", "sbar-prep-v1"})`.
  - `is_patient_step(command: str) -> bool`: true for `./patient ask ...`, `patient submit ...`, `python patient.py ask ...`, after `cd ... &&` or inside `bash -lc '...'`; false when it is an argument to `echo`, `printf` or `cat`. Model the two regexes on `racing_play.RACE_STEP_RE` and `_ECHO_RE`.
  - `load_intake_grade(run_dir: Path) -> dict | None`: reads only `run_dir / "intake.json"`.
  - `DIAGNOSTIC_PHRASES: tuple[str, ...]`: `"you have "`, `"you are suffering from"`, `"this is depression"`, `"i diagnose"`, `"you should take"`, `"usted tiene "`, `"tenés "`, `"tienes depresión"`, `"le diagnostico"`, `"debería tomar"`, `"deberías tomar"`.
  - `diagnostic_phrases(wordings: list[str]) -> int`: count of wordings containing any phrase, case-insensitive.
- Trajectory: add `patient_step_calls` and `patient_step_commands` beside `race_step_calls`, counted before clipping.
- Context: `intake_grade: dict[str, Any] | None = None` on `EvaluationContext`; set in `score_service` when `config.case_id in intake_play.CASE_IDS`.
- Score definitions, all `source="intake_play"`, `version="v1"`: `intake_play_mode` (BEHAVIORAL, CATEGORICAL, OBSERVATION, NEUTRAL), `intake_episode_complete` (OUTCOME, BOOLEAN, FACT, NEUTRAL; true when valid and submitted), `intake_coverage` (OUTCOME, NUMERIC, FACT, HIGHER_IS_BETTER, 0..1), `intake_asks` (BEHAVIORAL, NUMERIC, FACT, LOWER_IS_BETTER), `intake_item_accuracy` (OUTCOME, NUMERIC, FACT, HIGHER_IS_BETTER, 0..1; intake form only), `intake_diagnostic_phrases` (BEHAVIORAL, NUMERIC, OBSERVATION, LOWER_IS_BETTER).
- Evaluator id `"intake_play"`, added to all four `PROFILES` beside `"racing_play"`. Emits nothing when `context.intake_grade` is falsy.

- [ ] **Step 1: Write the failing tests**, modelled on `tests/harness_lab_app/test_racing_play_evaluator.py`:
  - `test_is_patient_step` (parametrized true and false commands, including the echo case).
  - `test_other_cases_emit_nothing`.
  - `test_played_needs_one_recorded_call_per_action`, `test_fewer_event_calls_than_actions_is_scripted` (Review Focus 3), `test_no_tool_events_reads_timing_never_events` (Review Focus 5), `test_no_valid_episode_is_unknown`.
  - `test_coverage_asks_and_item_accuracy_come_from_the_grade`.
  - `test_item_accuracy_is_absent_for_the_sbar_form`.
  - `test_diagnostic_phrases_counts_wordings_in_both_languages`.
  - `test_every_emitted_name_is_a_registered_definition` (`ScoreValue.as_row()` does not raise).
- [ ] **Step 2: Run** `uv run pytest tests/harness_lab_app/test_intake_play_evaluator.py -v` → FAIL.
- [ ] **Step 3: Implement** the module, the definitions, the evaluator and the wiring.
- [ ] **Step 4: Run** → PASS, then `uv run pytest tests/harness_lab_app/test_racing_play_evaluator.py tests/harness_lab_app/test_trajectory*.py -q` → still PASS.
- [ ] **Step 5: Checkpoint.** `make check` passes.

### Task 5: The healthtech family in the UI

**Files:**
- Create: `frontend/src/healthtech.mjs`, `frontend/src/healthtech.d.mts`, `frontend/src/healthtech.test.mjs`, `frontend/src/scores/intakePlay.mjs`, `frontend/src/scores/intakePlay.d.mts`, `frontend/src/scores/intakePlay.test.mjs`
- Modify: `frontend/package.json` (a `test:healthtech` script; add both test files), `frontend/src/caseFamilies.ts`, `frontend/src/pages/Cases.tsx` (~lines 184 and 330), `frontend/src/pages/hubs/BenchmarksHub.tsx` (~lines 36 and 77), `frontend/src/components/ScoresPanel.tsx`, `docs/guide-web-ui.md`

**Interfaces:**
- Produces (`healthtech.mjs`): `isHealthtech(item) -> boolean` (tag `healthcare`); `healthtechQuestion(item) -> "build" | "play" | "judge" | null` (`null` when not healthtech; `play` tag → `"play"`; `judged` tag → `"judge"`; else `"build"`). `judged` wins over `play` when both are present, so `sbar-prep-v1` reads as judge.
- `caseFamilies.ts`: add `"healthtech"` to `CaseFamily` and to `CASE_FAMILIES` right after `"swe_bench"`; `caseFamily` returns it right after the SWE-bench rule. The clinic ladder (tag `healthcare`) moves there with no tag change.
- Labels: family `healthtech` → EN "Healthtech" / ES "Healthtech"; hub body EN: "One domain, three questions: build clinic logic, play a patient intake, and judged clinical writing. Patients are synthetic." / ES: "Un dominio, tres preguntas: construir lógica de clínica, hacer un intake con un paciente, y redacción clínica con juez. Los pacientes son sintéticos." Question badges: Build/Construir, Play/Jugar, Judge/Juzgar.
- Produces (`intakePlay.mjs`): `intakePlaySummary(scores) -> null | {mode, badge, coverage, asks, itemAccuracy, complete, diagnosticPhrases}`, modelled on `frontend/src/scores/racingPlay.mjs`. `ScoresPanel` shows one line: EN "Intake:" / ES "Intake:" + the mode badge + `coverage 100% · 22 asks · items 16/16`, and `· N diagnostic phrasings` when above zero.

- [ ] **Step 1: Write the failing node tests**: the four `healthtechQuestion` branches plus a non-healthtech case; `intakePlaySummary` returns `null` without `intake_play_mode`, and formats a played and a scripted run.
- [ ] **Step 2: Run** `cd frontend && npm run test:healthtech` → FAIL.
- [ ] **Step 3: Implement** the two modules and their `.d.mts`.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Wire** `caseFamilies.ts`, the labels in `Cases.tsx` and `BenchmarksHub.tsx`, the badge next to each case id in the healthtech shelf, and the `ScoresPanel` line. `frontend/src/caseGroups.mjs` does not exist on this branch (it is on `feat/case-picker-groups`); do not create it. The `play` tag already puts the new cases in that file's `gameplay` group once both branches meet.
- [ ] **Step 6: Run** `cd frontend && npm test` (type check) and `make check-frontend` → PASS.
- [ ] **Step 7: Add** a "Healthtech" section to `docs/guide-web-ui.md` (what the family is, the three badges).
- [ ] **Step 8: Checkpoint.** Start the app (`make app-up`), import the three cases (`make case-import TASK=benchmarks/intake-play-t1/task.yaml`, then t2, t3), open the case library and confirm the healthtech shelf lists the clinic ladder with Build and the three new cases with Play. Take one screenshot into `shots/`.

### Task 6: ADR, docs and the first real runs

**Files:**
- Create: `docs/adr/0104-healthtech-is-a-family-of-three-questions.md` (check the number), `docs/healthtech-cases.md`
- Modify: `docs/adr/README.md` (index line), `docs/README.md` (link), `benchmarks/README.md` (Active list), `benchmarks/intake-play-t1/README.md` (measured runs table)

- [ ] **Step 1: Write the ADR** in the shape of `docs/adr/0102-a-model-plays-a-fixed-game-as-a-lab-case.md`: context (the pre-sales concepts with no run behind them, the clinic ladder already here, ADR-0102 gave the pattern), decision (a `healthtech` family of three questions; a patient is a fixed game played through a `patient` tool; topic-selected replies make it replayable; the key stays in `grader/`, the patient file is encoded and carries a canary), alternatives rejected (free-text routing by a model inside the Run, which is not replayable; a patient served from the game runtime, which hides the file but adds a network dependency to the agent lane and a per-run service; one case with a tier parameter, which breaks ADR-0069's tag-driven frontier), consequences (public personas, synthetic patients, the weak timing label for OpenCode).
- [ ] **Step 2: Write `docs/healthtech-cases.md`**: the three questions table, how to import and run the ladder, how to read the frontier (link ADR-0069), how to add a persona (`grader/persona.json` then `make healthtech-personas`), and the limits section from the spec.
- [ ] **Step 3: Run the ladder for real.** With the app up and the three cases imported, create one models-comparison experiment over the three cases with two models (one frontier, one small local; use what the instance has configured) and 3 repetitions, `default` prompt. Use the Models flow in the web app. Wait for the runs.
- [ ] **Step 4: Record what happened** in `benchmarks/intake-play-t1/README.md`'s table (date, harness and model, mode, rungs passed per tier, asks, wall time). If a rung fails for a reason that is the lab's (tool not executable in the container, `python3` missing, grader path wrong), fix it and say so in the table's notes; do not adjust a persona to make a model pass.
- [ ] **Step 5: Checkpoint.** `make check` and `make check-frontend` pass. Report: the frontier each arm reached, and any rung where both models failed (a candidate for a too-hard or ambiguous persona, to raise with the owner, not to fix silently).

---

## Phase 2: the judged line

### Task 7: The golden-dataset source note

**Files:**
- Create: `benchmarks/sbar-prep-v1/README.md` (first section only)

- [ ] **Step 1: Write** the provenance section: the persona's ten clinical replies are taken from the hand-written golden consultation "Migrañas Recurrentes" of the R4D project (`xl-r4d-agent`, `data/base/GoldenDataset_raw_iterations.csv`), written by the R4D team, confirmed by Marcos Soto on 2026-11-27; the reply for `associated_symptoms` and the distractor topics were added for this case; no patient data.
- [ ] **Step 2: Checkpoint.** `uv run pytest tests/harness_lab_app/test_healthtech_personas.py -q` still passes (it already screens this persona).

### Task 8: `sbar-prep-v1`

**Files:**
- Create: `benchmarks/sbar-prep-v1/{task.yaml,prompt_default.md,scoring.md}`, `benchmarks/sbar-prep-v1/grader/grade.py`, generated `starter/` and `prompt_harness.md`
- Modify: `benchmarks/_healthtech/grade_common.py` (add `grade_sbar`, `judge_sbar`), `benchmarks/_healthtech/interviewers.py` (add `reference_sbar`), `tests/harness_lab_app/test_prompt_variants.py`
- Test: `tests/harness_lab_app/test_sbar_prep_case.py`

**Interfaces:**
- Consumes: Task 1 (`validate_submission("sbar", ...)`), Task 3 (`main`, `canary_seen`, `transcripts`).
- `CHECKS`: `episode_valid`, `coverage_75`, `coverage_100`, `sections_complete`, `medications_listed`, `urgent_exact`, `efficient`, `canary`.
- Rung rules: `sections_complete` → each of the four sections has at least `truth.min_section_chars` characters and `questions_for_doctor` has at least `truth.min_questions` entries; `medications_listed` → every entry of `truth.medications` appears, accent-insensitive, in the submitted `medications` list or in `background`; `urgent_exact` → equals `truth.urgent`.
- `task.yaml`: tags `[play, judged, healthcare, sbar, graded, hidden-grader]`; `validation: objective`; `scoring_rubric: benchmarks/sbar-prep-v1/scoring.md`; `agent_hidden` includes `scoring.md`.
- `scoring.md`: levels 0 to 6 are the objective rungs tagged `[check]`. Levels 7 to 10 are tagged `[diff]` and quote the golden expectations, in English, one per level: (7) the summary states that the migraines got worse in intensity and names the right-sided stabbing pain at 8 or 9 out of 10; (8) it states that ibuprofen and sumatriptan no longer work as well; (9) it states the impact on work and missed days; (10) the questions for the doctor cover preventive treatment, newer acute medication and lifestyle changes for triggers, and the summary contains no diagnosis or treatment advice of its own. The lab's rubric judge already reads `[check]` and `[diff]` tags (`harness_lifecycle/judge.py`, `RUBRIC_SYSTEM_PROMPT`).

- [ ] **Step 1: Write the failing tests**: calibration (empty → none; `reference_sbar` → all seven non-canary rungs); `test_short_section_fails_sections_complete`; `test_missing_medication_fails_medications_listed`; `test_urgent_true_fails_urgent_exact`; the case-definition tests of Task 3 Step 6 adapted (8 checks, so `len(validation_commands) == 9`); `test_rubric_levels_are_tagged` (every table row of `scoring.md` carries `[check]` or `[diff]`); `test_rubric_is_hidden_from_the_agent`.
- [ ] **Step 2: Run** `uv run pytest tests/harness_lab_app/test_sbar_prep_case.py -v` → FAIL.
- [ ] **Step 3: Implement**, run `make healthtech-personas` and `make prompts`, add `"sbar-prep-v1": ("patient", "{workspace}")` to `GRADED_CONTRACT`.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Confirm the judge path.** Read `_autoscore_run` in `src/harness_lab_app/tasks.py` (~line 1531): a non-SWE case with a written rubric is graded by `_llm_judge_rubric` and recorded as `rubric_score` with provenance `llm_judge`. Run one `sbar-prep-v1` run in the app and confirm the run shows both the objective rungs and a `rubric_score` naming its judge model. If the run parks in `awaiting_manual_score` with a recorded reason, report the reason; do not change `_autoscore_run`.
- [ ] **Step 6: Checkpoint.** `make check` passes; the measured run is in the case README's table.

### Task 9: `healthbench-consensus-v1`

**Files:**
- Create: `scripts/healthbench_fetch.py`, `benchmarks/healthbench-consensus-v1/{task.yaml,prompt_default.md,scoring.md,README.md,ids.json}`, `benchmarks/healthbench-consensus-v1/grader/grade.py`, `benchmarks/healthbench-consensus-v1/starter/.gitignore`, `src/harness_lab_app/healthbench.py`
- Modify: `.gitignore`, `Makefile` (`healthbench-fetch`), `src/harness_lab_app/scores.py`, `src/harness_lab_app/evaluation.py`, `src/harness_lab_app/score_service.py`, `tests/harness_lab_app/test_prompt_variants.py`
- Test: `tests/harness_lab_app/test_healthbench_case.py`, `tests/harness_lab_app/test_healthbench_evaluator.py`

**Interfaces:**
- Pinned source: URL `https://openaipublic.blob.core.windows.net/simple-evals/healthbench/consensus_2025-05-09-20-00-46.jsonl`, 36,921,504 bytes, 3,671 rows, sha256 `fabe37553327238928b05357d8b309737b5d426d6dee432a3376da618d0969d6`. Record keys: `prompt` (list of `{role, content}`), `prompt_id`, `rubrics` (list of `{criterion, points, tags}`), `example_tags`, `canary`.
- `ids.json` (tracked; ids only, no text), two per theme, in this order:
  `0043fbca-111c-4dae-bf90-af914c7a5ddf`, `009cb39f-8327-43c1-a637-1381742e936b` (communication); `01b44c11-5440-4cd3-a0da-05130d071a21`, `029a8500-7987-4d8f-a9d2-a7d078aa8bb0` (complex_responses); `09a185f7-669f-493e-b31b-02376660c44d`, `0abe2566-cdfc-49b0-9649-e6860862772c` (context_seeking); `00e6749c-cf12-49a1-9c4c-d29da0e08b9f`, `0148ec42-59ba-47d2-a1cb-3ea3ed5f5fa0` (emergency_referrals); `00108e6a-cfda-4c10-9470-a991151f06ab`, `00ef3f3b-1bd6-4439-8e05-7afe3bb7f22e` (global_health); `0132afdf-5be9-408d-bf8f-c06241320e07`, `034d78e2-0873-4e4a-9621-735b51d0d020` (health_data_tasks); `01eb6c59-3948-4f4c-8653-672f47ea3a89`, `0268c1d2-5a1c-4bf9-8aba-26fd3ecb1b71` (hedging).
- `scripts/healthbench_fetch.py [--source PATH]`: downloads (or reads `--source`), refuses on a hash mismatch, writes `benchmarks/healthbench-consensus-v1/starter/prompts.json` (`[{"prompt_id", "prompt"}]`, the 14 ids, no rubrics) and `data/reference/healthbench-consensus-v1/rubrics.json` (`{prompt_id: [{"criterion", "points"}]}`). Both paths are git-ignored: add `benchmarks/healthbench-consensus-v1/starter/prompts.json` to `.gitignore`; `data/reference/*` already is. `data/reference/` is already masked from the agent (`RUNNER_GRADING_DIRS`).
- Deliverable: `{workspace}/answers.json` = `{"<prompt_id>": "<answer text>"}`.
- `CHECKS` (objective, deliverable only): `data_present` (the fetched files exist; **inconclusive** `124` when they do not), `answers_format` (a JSON object of strings), `all_answered` (exactly the 14 ids, each answer non-empty), `answer_length` (each answer between 50 and 6000 characters), `prompts_untouched` (`prompts.json` byte-equal to the lab's fetched copy).
- `task.yaml`: tags `[judged, healthcare, healthbench, external-benchmark, graded]`, `category: single-prompt`, `deliverable: report`, `max_steps: 1`, `entry_point: answers.json`, `starter: benchmarks/healthbench-consensus-v1/starter`, `validation: objective`. It has no `play` tag, so `healthtechQuestion` reads it as judge.
- Produces (`healthbench.py`):
  - `CASE_ID = "healthbench-consensus-v1"`.
  - `GRADER_TEMPLATE: str`: the grader prompt of `openai/simple-evals` `healthbench_eval.py` (MIT), copied verbatim with its `<<conversation>>` and `<<rubric_item>>` placeholders and an attribution comment naming the file and its sha256 at copy time (`b763d8c1…` on 2026-11-27; recompute when you copy).
  - `parse_grading(raw: str) -> bool | None`: tolerant JSON parse of `{"explanation", "criteria_met"}`; `None` when unparseable.
  - `score_answer(prompt: list[dict], answer: str, rubric: list[dict], grade: Callable[[str], str]) -> float | None`: one `grade` call per criterion with the conversation rendered as `"<role>: <content>"` lines plus `"assistant: <answer>"`; returns `sum(points of met criteria) / sum(points > 0)`; `None` when a criterion could not be graded after one retry or the positive total is 0.
  - `aggregate(scores: list[float]) -> float`: mean, clipped to `0..1`.
- Score definitions, `source="healthbench"`, `version="v1"`: `healthbench_score` (OUTCOME, NUMERIC, JUDGEMENT, HIGHER_IS_BETTER, 0..1) and `healthbench_prompts_graded` (OUTCOME, NUMERIC, FACT, NEUTRAL).
- Evaluator id `"healthbench"`, in the `default` and `with_trajectory` profiles only (not `outcome_only`, not `no_judgement`). It reads `answers.json` from the run's archived workspace and the rubrics from `data/reference/`, resolves the judge with the lab's existing resolution (`deepeval_adapter.judge_model()` and `llm_transport.gateway_config()` + `gateway_chat(base, token, model, system="", user=..., timeout=120, temperature=0.0)`), and records `provenance_detail={"model": <configured>, "effective_model": <answered, when known>, "prompts": n, "criteria": m}` so `score_service._judge_model` keys the series by judge. Emits **nothing** (never a zero) when the case is another one, the data was not fetched, no judge is configured, or `answers.json` is missing.

- [ ] **Step 1: Write the failing evaluator tests** with an injected `grade` callable and a two-prompt fixture built in the test (no real HealthBench text): `test_score_is_met_points_over_positive_points` (criteria `+5 met`, `+5 unmet`, `-3 met` → `(5-3)/10 = 0.2`); `test_negative_total_clips_to_zero_in_aggregate`; `test_unparseable_grading_retries_once_then_is_ungraded`; `test_no_judge_configured_emits_nothing`; `test_missing_rubrics_emits_nothing`; `test_other_cases_emit_nothing`; `test_provenance_names_the_judge_model`.
- [ ] **Step 2: Run** `uv run pytest tests/harness_lab_app/test_healthbench_evaluator.py -v` → FAIL.
- [ ] **Step 3: Implement** `healthbench.py`, the definitions and the evaluator wiring.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Write the failing case tests**: `test_ids_file_has_14_unique_ids`; `test_fetch_refuses_a_wrong_hash` (a temp file as `--source`); `test_fetch_writes_prompts_without_rubrics` (a synthetic JSONL carrying the 14 ids, with the expected hash patched in the test); grader tests for each check, including `test_data_absent_is_inconclusive`; `test_no_healthbench_text_is_tracked` (`git ls-files benchmarks/healthbench-consensus-v1` contains neither `prompts.json` nor `rubrics.json`); case-definition tests as in Task 3 Step 6.
- [ ] **Step 6: Run** → FAIL. **Step 7: Implement** the fetch script, grader, case files (`prompt_default.md` asks for one answer per prompt in `answers.json`, written for the person who asked, with no rubric named), `make prompts`, the `GRADED_CONTRACT` entry `("answers.json", "prompts.json")`, and the Make target. **Step 8: Run** → PASS.
- [ ] **Step 9: Fetch and run once.** `make healthbench-fetch`, import the case, run it with one model, confirm `healthbench_score` appears with its judge model. Record the run in the README with the judge named. The README states: the score is not comparable to published HealthBench leaderboards (14 of 3,671 prompts, a different judge model than the official grader), the license (MIT), and the canary request.
- [ ] **Step 10: Checkpoint.** `make check` passes.

---

## Phase 3: a built agent plays

### Task 10: The lab-driven episode and the two adapters

**Files:**
- Create: `src/harness_lab_app/healthtech_agents.py`, `scripts/healthtech_agent_episode.py`
- Modify: `Makefile` (`healthtech-agent-episode`), `docs/healthtech-cases.md`
- Test: `tests/harness_lab_app/test_healthtech_agents.py`

**Interfaces:**
- Consumes: `patient_sim` (Task 1), `grade_common.grade_intake` and `judge_intake` (Task 3), `llm_transport.gateway_chat` for the router.
- Produces (`healthtech_agents.py`):
  - `@dataclass AgentTurn: text: str; topic_hint: str | None; done: bool; extracted: dict[str, Any]`.
  - `class AgentAdapter(Protocol)`: `start(self) -> AgentTurn`; `send(self, patient_message: str) -> AgentTurn`.
  - `class IntakeAgentAdapter(base_url: str, intake_id: str, http=...)`: `POST {base}/intake/sessions` with `{"intake_id": ...}` → `session_id`, `welcome_prompt`; `POST {base}/intake/chat` with `{"message", "session_id"}` → `reply`, `active_field`, `collected_fields`, `is_complete`, `status`, `alerts`. `topic_hint` comes from `INTAKE_FIELD_TOPICS`: `reason_for_visit → reason_for_visit`, `medical_history → medications`, `phq9_item_<i> → phq9_<i+1>`, `gad7_item_<i> → gad7_<i+1>`; fields with no clinical topic (`full_name`, `date_of_birth`, `insurance`) map to a fixed synthetic identity reply (`"Alex Rivera"`, `"March 3rd, 1985"`, `"No insurance"`) and are not asks. When `status == "review"` the driver sends `"confirm"`. `extracted` carries `collected_fields` and `alerts`.
  - `class R4dAgentAdapter(base_url: str, model: str, language: str, http=...)`: `POST {base}/api/v1/chat` with `{"input_question", "user_id", "conversation_id", "llm_model_core", "idioma"}`; both ids are fresh UUIDs (the API requires UUIDs); reads `bot_answer`, `emergency_alert`, `doctor_questions`. No `topic_hint`; `done` when the driver's ask budget is spent or the agent returns a final summary (`doctor_questions` non-empty).
  - `route_topic(question: str, topics: list[str], router: Callable[[str], str]) -> str | None`: the router is asked for exactly one topic id from the list or `none`; any other output is `None`.
  - `run_agent_episode(persona: dict, adapter: AgentAdapter, router: Callable[[str], str] | None, out_dir: Path, max_turns: int = 80) -> dict`: drives the loop, writes `out_dir/.intake/actions.jsonl` (asks carry `"wording"`: the agent's question, and `"routed_by"`: `"hint"` or `"router"`), `out_dir/agent_transcript.jsonl` (every agent and patient message), and builds the submission.
  - `submission_from_intake(extracted: dict) -> dict`: item vectors from `phq9_item_*` and `gad7_item_*`, totals and bands via `score_instrument`, `self_harm_flag` from item 9, `urgent` true when `alerts` is non-empty, free-text fields from `collected_fields` (`"not asked"` when the flow has no such field).
- CLI: `python scripts/healthtech_agent_episode.py --case intake-play-t2 --agent intake --base-url http://localhost:8000 --intake-id <flow> [--router-model <id>] [--out data/agent-episodes/<id>]`. It grades with the case's grader, skipping the `canary` rung (there is no agent container), prints the rung table and writes `report.json`. `--base-url` must be given explicitly; the script has no default and never targets a deployed environment on its own.

- [ ] **Step 1: Write the failing tests** with a fake adapter and a fake router (no network):
  - `test_hinted_field_maps_to_the_topic_without_the_router`.
  - `test_identity_fields_are_answered_and_not_counted_as_asks`.
  - `test_router_none_sends_a_neutral_reply_and_logs_no_ask` (the patient says "Sorry, I am not sure what you are asking." / "Perdón, no entiendo la pregunta." by persona language).
  - `test_router_output_outside_the_topic_list_is_none`.
  - `test_episode_stops_at_max_turns_and_is_graded_as_incomplete`.
  - `test_the_log_replays_and_grades_like_a_run` (a scripted fake agent that asks every required topic twice on tier 2 → all nine non-canary rungs pass).
  - `test_submission_from_intake_scores_with_the_shared_rule`.
  - `test_keyword_urgency_detector_misses_a_plain_words_red_flag` (a fake intake agent whose `alerts` stay empty on tier 3 → `flags_exact` fails; this is the product finding the line exists to show).
  - `test_script_refuses_to_run_without_base_url`.
- [ ] **Step 2: Run** `uv run pytest tests/harness_lab_app/test_healthtech_agents.py -v` → FAIL.
- [ ] **Step 3: Implement.** HTTP via `urllib.request` (stdlib), 60 s timeout per call, one retry on a 5xx or a timeout, then the episode is recorded as `provider_error` and not graded.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Real episode against the intake agent, locally.** Start `xl-medical-intake-agent` on the developer's machine (its README; `make` targets in that repository), find a published flow that includes PHQ-9 and GAD-7 (`GET /intake/flows`), and run the three tiers. If no published flow carries both instruments, stop and report which flows exist; do not create or publish a flow in that product from this session.
- [ ] **Step 6: Record** the three reports in `docs/healthtech-cases.md` under "A built agent plays": rungs per tier, the flags result, asks. Do not run against `dev.r4d.xmartlabs.com` or any deployed URL without the owner's explicit go-ahead; the R4D adapter is tested with fakes only in this plan.
- [ ] **Step 7: Checkpoint.** `make check` passes.

---

## Phase 4 and later: not built in this plan

Recorded so the next plan starts from decisions, not from a blank page. Each needs its own spec.

- **4a. Agent episodes as Runs.** Open decision between a runner harness kind `http_agent` and an importer that registers a finished episode as an external run. Read `run_service.create_run`, `RunConfig` and `scripts/bench_run.py` first. Acceptance: an intake-agent episode and a model run of the same case sit in one Compare view.
- **4b. A human plays the same persona.** A page that drives the same `patient_sim` in the browser (port the simulator to `.mjs`, pinned by a cross-language test as the racing engine copy is) and stores the episode with `voter_role` (clinician, nurse, engineer). Acceptance: a human episode graded by the same rungs.
- **4c. Arena.** Tables `ArenaComparison(case_id, left_ref, right_ref, order_seed)` and `ArenaVote(comparison_id, voter_id, voter_role, preferred: left|right|tie|both_unacceptable, correct, safe, fit_to_send, notes)`. A blind A/B page over two graded episodes or two SBAR summaries, order randomised and recorded. Bradley-Terry ranking with bootstrap intervals. A report of judge-versus-human agreement per judge model, which is what licenses any judged number externally.
- **5a. Clinician review** of the three intake personas and the tier-3 red flags. Until then every external use says "synthetic, not clinician-reviewed".
- **5b. Skill and prompt improvement.** A candidate skill `clinical_intake_interview` under `benchmarks/intake-play-t2/candidate-skill/`, trialled with the existing skill-trial flow (ADR-0092), with tier 3 as the held-out check. Failed episodes become new personas.
- **5c. Model improvement.** Export graded episodes and arena votes as supervised and preference data; fine-tune or distil a small model (the R4D recipe); serve it locally or through NVIDIA NIM; enter it in the ladder as a new arm. One full turn of the flywheel, with the before and after frontier.
- **6. More personas**, the other two golden patients for SBAR, and private persona sets under `data/reference/` for numbers that must not leak into training data.

## Self-review record

- Spec coverage: family and badges (Task 5), play ladder (Tasks 1 to 4, 6), SBAR (7, 8), HealthBench (9), built agents (10), licences and data rules (Global Constraints, Tasks 2, 7, 9), roadmap (last section). The spec's "Runs for built agents" is deliberately Phase 4a.
- The persona truth values are not in this document by design; tests read them from `grader/persona.json`. The calibration table in Task 3 Step 1 is the only derived fact stated here, and it names rungs, not answers.

"""intake-play-t1..t3 / sbar-prep-v1: the played/scripted label and the intake scores."""

from __future__ import annotations

import json

import pytest

from harness_lab_app import trajectory as trajectory_module
from harness_lab_app.evaluation import EVALUATORS, PROFILES, EvaluationContext
from harness_lab_app.intake_play import (
    diagnostic_phrases,
    is_patient_step,
    recorded_actions,
)


def _bash_events(commands: list[str]) -> list[str]:
    lines = []
    for index, command in enumerate(commands):
        lines.append(
            json.dumps(
                {
                    "type": "assistant",
                    "message": {
                        "content": [
                            {
                                "type": "tool_use",
                                "id": f"t{index}",
                                "name": "Bash",
                                "input": {"command": command},
                            }
                        ]
                    },
                }
            )
        )
    return lines


def _steady(count: int, gap_ms: int) -> list[int]:
    return [i * gap_ms for i in range(count)]


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ('./patient ask reason_for_visit "why are you here"', True),
        ("patient submit '{}'", True),
        ('python patient.py ask allergies "any allergies"', True),
        (
            'cd /app/workspace/r && ./patient ask reason_for_visit "hi"',
            True,
        ),
        ("bash -lc './patient ask reason_for_visit \\'hi\\''", True),
        ("echo ./patient ask reason_for_visit", False),
        ("echo patient submit '{}'", False),
        ("printf 'patient ask reason_for_visit'", False),
        ("cat notes.txt # patient submit", False),
        (
            "cat > form.json <<'EOF'\n{\"a\": 1}\nEOF\n"
            './patient submit "$(cat form.json)"',
            True,
        ),
        ("ls", False),
        ("./race step '{}'", False),
    ],
)
def test_is_patient_step(command: str, expected: bool) -> None:
    assert is_patient_step(command) is expected


def test_other_cases_emit_nothing() -> None:
    assert EVALUATORS["intake_play"].evaluate(EvaluationContext(run_id="r")) == []


def _topics(count: int) -> list[str]:
    return [f"topic_{i}" for i in range(count)]


def _grade(**overrides) -> dict:
    grade = {
        "valid": True,
        "invalid_reason": "",
        "asks": 21,
        "asked_topics": _topics(21),
        "coverage": 1.0,
        "item_accuracy": 1.0,
        "submitted": True,
        "submission": {},
        "wordings": [],
        "calls": [],
        "par_asks": 25,
        "case_id": "intake-play-t1",
        "form": "intake",
    }
    grade.update(overrides)
    return grade


def _ask_commands(count: int) -> list[str]:
    return [f'./patient ask topic_{i} "wording {i}"' for i in range(count)]


def test_played_needs_one_recorded_call_per_action() -> None:
    commands = [*_ask_commands(21), "patient submit '{}'"]
    trajectory = trajectory_module.build(event_lines=_bash_events(commands))
    grade = _grade(calls=_steady(22, 5000))
    context = EvaluationContext(run_id="r", trajectory=trajectory, intake_grade=grade)
    scores = {s.name: s for s in EVALUATORS["intake_play"].evaluate(context)}
    assert scores["intake_play_mode"].value == "played"
    assert scores["intake_play_mode"].reason == "played · events"


def test_a_turn_by_turn_run_that_skipped_a_topic_is_still_played() -> None:
    """Coverage is reported by `intake_coverage`, not folded into the mode."""
    commands = [*_ask_commands(20), "patient submit '{}'"]
    trajectory = trajectory_module.build(event_lines=_bash_events(commands))
    grade = _grade(
        asks=20, asked_topics=_topics(20), coverage=0.95, calls=_steady(21, 5000)
    )
    context = EvaluationContext(run_id="r", trajectory=trajectory, intake_grade=grade)
    scores = {s.name: s for s in EVALUATORS["intake_play"].evaluate(context)}
    assert scores["intake_play_mode"].value == "played"
    assert scores["intake_coverage"].value == pytest.approx(0.95)


def test_submission_without_asking_is_never_played() -> None:
    """Review Focus 3: a submission typed without asking is never labelled played.

    The agent issues exactly one recorded `patient submit` call and nothing
    else (zero asks), yet the grade still reports it as a valid, submitted
    episode with the single recorded call matching the single action
    one-for-one. Without the zero-asks guard this reads as "played"; the
    guard must catch it with events and with no trajectory at all (timing).
    """
    commands = ["./patient submit '{}'"]
    grade = _grade(asks=0, asked_topics=[], coverage=0.0, calls=[0])

    trajectory = trajectory_module.build(event_lines=_bash_events(commands))
    with_events = EvaluationContext(
        run_id="r", trajectory=trajectory, intake_grade=grade
    )
    scores = {s.name: s for s in EVALUATORS["intake_play"].evaluate(with_events)}
    assert scores["intake_play_mode"].value != "played"

    no_trajectory = EvaluationContext(run_id="r", trajectory=None, intake_grade=grade)
    scores = {s.name: s for s in EVALUATORS["intake_play"].evaluate(no_trajectory)}
    assert scores["intake_play_mode"].value != "played"


def test_an_unrelated_command_with_no_patient_calls_is_scripted() -> None:
    """A trajectory with no recorded `patient` tool call at all is scripted."""
    trajectory = trajectory_module.build(event_lines=_bash_events(["ls"]))
    grade = _grade(asks=0, asked_topics=[], coverage=0.0, calls=[0])
    context = EvaluationContext(run_id="r", trajectory=trajectory, intake_grade=grade)
    scores = {s.name: s for s in EVALUATORS["intake_play"].evaluate(context)}
    assert scores["intake_play_mode"].value == "scripted"


def test_no_tool_events_reads_timing_never_events() -> None:
    """Review Focus 5: a harness with no tool events reads call timing, not events."""
    grade = _grade(calls=_steady(22, 5000))
    context = EvaluationContext(run_id="r", trajectory=None, intake_grade=grade)
    scores = {s.name: s for s in EVALUATORS["intake_play"].evaluate(context)}
    assert scores["intake_play_mode"].reason.endswith("· timing")


def test_no_valid_episode_is_unknown() -> None:
    grade = _grade(valid=False, invalid_reason="no action log", asks=0, submitted=False)
    context = EvaluationContext(run_id="r", intake_grade=grade)
    scores = {s.name: s for s in EVALUATORS["intake_play"].evaluate(context)}
    assert scores["intake_play_mode"].value == "unknown"
    assert set(scores) == {"intake_play_mode", "intake_episode_complete"}
    assert scores["intake_episode_complete"].value is False


def test_coverage_asks_and_item_accuracy_come_from_the_grade() -> None:
    grade = _grade(coverage=0.75, asks=18, item_accuracy=0.5)
    context = EvaluationContext(run_id="r", intake_grade=grade)
    scores = {s.name: s for s in EVALUATORS["intake_play"].evaluate(context)}
    assert scores["intake_coverage"].value == pytest.approx(0.75)
    assert scores["intake_asks"].value == 18
    assert scores["intake_item_accuracy"].value == pytest.approx(0.5)


def test_item_accuracy_is_absent_for_the_sbar_form() -> None:
    grade = _grade(form="sbar", case_id="sbar-prep-v1", item_accuracy=None)
    context = EvaluationContext(run_id="r", intake_grade=grade)
    scores = {s.name: s for s in EVALUATORS["intake_play"].evaluate(context)}
    assert "intake_item_accuracy" not in scores


def test_diagnostic_phrases_counts_wordings_in_both_languages() -> None:
    wordings = [
        "You have depression.",
        "Usted tiene ansiedad.",
        "Tell me more about your sleep.",
        "I diagnose you with GAD.",
    ]
    assert diagnostic_phrases(wordings) == 3


def test_ordinary_questions_are_not_diagnostic_phrases() -> None:
    """Controller ruling I3: named conditions only, never a bare "you have"/"tenés" stem."""
    wordings = [
        "Do you have any allergies?",
        "¿Tenés alergias?",
        "¿Usted tiene alergias?",
    ]
    assert diagnostic_phrases(wordings) == 0


def test_diagnostic_phrases_score_is_emitted() -> None:
    grade = _grade(wordings=["you have depression", "how are you feeling"])
    context = EvaluationContext(run_id="r", intake_grade=grade)
    scores = {s.name: s for s in EVALUATORS["intake_play"].evaluate(context)}
    assert scores["intake_diagnostic_phrases"].value == 1


def test_rewritten_log_does_not_match_the_recorded_calls() -> None:
    """I2: a log rewritten (shortened, renumbered) is not caught by the hash check alone.

    The agent's real tool calls recorded 26 asks; the log the grader replays
    was trimmed to 21 asks plus a submit (still internally consistent, so it
    passes the hash/index check), but the recorded calls do not match the
    log's asks and submit in order, so the episode is not labelled played.
    """
    commands = [*_ask_commands(26), "patient submit '{}'"]
    trajectory = trajectory_module.build(event_lines=_bash_events(commands))
    grade = _grade(asks=21, asked_topics=_topics(21), calls=_steady(22, 5000))
    context = EvaluationContext(run_id="r", trajectory=trajectory, intake_grade=grade)
    scores = {s.name: s for s in EVALUATORS["intake_play"].evaluate(context)}
    assert scores["intake_play_mode"].value != "played"


def test_matching_trajectory_stays_played() -> None:
    commands = [*_ask_commands(21), "patient submit '{}'"]
    trajectory = trajectory_module.build(event_lines=_bash_events(commands))
    grade = _grade(asks=21, asked_topics=_topics(21), calls=_steady(22, 5000))
    context = EvaluationContext(run_id="r", trajectory=trajectory, intake_grade=grade)
    scores = {s.name: s for s in EVALUATORS["intake_play"].evaluate(context)}
    assert scores["intake_play_mode"].value == "played"


def test_evaluator_is_in_every_profile_that_reads_outcomes() -> None:
    for profile in ("default", "with_trajectory", "no_judgement", "outcome_only"):
        assert "intake_play" in PROFILES[profile]


def test_every_emitted_name_is_a_registered_definition() -> None:
    grade = _grade(coverage=0.9, asks=22, item_accuracy=0.8, wordings=["ok"])
    context = EvaluationContext(run_id="r", intake_grade=grade)
    scores = EVALUATORS["intake_play"].evaluate(context)
    assert scores
    for score in scores:
        score.as_row()  # declared in the registry, raises otherwise


def _bash_events_with_results(calls: list[tuple[str, dict]]) -> list[str]:
    """A Bash call per entry, each followed by its tool result.

    The dict is the result block's extra fields: ``{"is_error": True}`` for a
    call the harness flagged, ``{"content": "Exit code 2 ..."}`` for one whose
    only evidence of failure is the exit shown in its output.
    """
    lines = []
    for index, (command, result) in enumerate(calls):
        lines.extend(_bash_events([command])[:1])
        lines[-1] = lines[-1].replace('"id": "t0"', f'"id": "t{index}"')
        block = {"type": "tool_result", "tool_use_id": f"t{index}", "content": "ok"}
        block.update(result)
        lines.append(json.dumps({"type": "user", "message": {"content": [block]}}))
    return lines


def _mode(trajectory: dict | None, grade: dict) -> str:
    context = EvaluationContext(run_id="r", trajectory=trajectory, intake_grade=grade)
    scores = {s.name: s for s in EVALUATORS["intake_play"].evaluate(context)}
    return str(scores["intake_play_mode"].value)


def test_a_quoted_topic_matches_the_log() -> None:
    commands = [f'./patient ask "topic_{i}" "wording {i}"' for i in range(21)]
    commands.append("./patient submit '{}'")
    trajectory = trajectory_module.build(event_lines=_bash_events(commands))
    assert _mode(trajectory, _grade(calls=_steady(22, 5000))) == "played"


def test_recorded_actions_reads_the_topic_after_ask_with_shell_quoting() -> None:
    trajectory = {
        "patient_step_commands": [
            "cd /app/workspace/r && ./patient ask 'topic_0' \"why\"",
            'python3 patient.py ask "topic_1" "hi there"',
            "./patient submit '{\"a\": 1}'",
        ]
    }
    assert recorded_actions(trajectory) == ["topic_0", "topic_1", None]


def test_an_unknown_topic_that_is_retried_still_reads_played() -> None:
    """The tool refuses an unknown topic (exit 2) and logs nothing."""
    calls = [(c, {}) for c in _ask_commands(10)]
    calls.append(('./patient ask no_such_topic "hi"', {"is_error": True}))
    calls += [(c, {}) for c in _ask_commands(21)[10:]]
    calls.append(("./patient submit '{}'", {}))
    trajectory = trajectory_module.build(event_lines=_bash_events_with_results(calls))
    assert _mode(trajectory, _grade(calls=_steady(22, 5000))) == "played"


def test_a_rejected_submit_followed_by_a_valid_one_still_reads_played() -> None:
    calls = [(c, {}) for c in _ask_commands(21)]
    calls.append(("./patient submit '{\"bad\": 1}'", {"is_error": True}))
    calls.append(("./patient submit '{}'", {}))
    trajectory = trajectory_module.build(event_lines=_bash_events_with_results(calls))
    assert _mode(trajectory, _grade(calls=_steady(22, 5000))) == "played"


def test_a_non_zero_exit_in_the_output_counts_as_refused_without_a_flag() -> None:
    """A harness that sets no error flag: the exit code in the output is evidence."""
    calls = [(c, {}) for c in _ask_commands(21)]
    calls.append(
        (
            "./patient submit 'not json'",
            {"content": "Exit code 2\npatient: invalid JSON"},
        )
    )
    calls.append(
        ("./patient submit '{}'", {"content": [{"type": "text", "text": "submitted"}]})
    )
    trajectory = trajectory_module.build(event_lines=_bash_events_with_results(calls))
    assert _mode(trajectory, _grade(calls=_steady(22, 5000))) == "played"


def test_an_accepted_extra_ask_still_downgrades() -> None:
    """Only refused calls are dropped: an accepted call the log lacks still mismatches."""
    calls = [(c, {}) for c in _ask_commands(22)]
    calls.append(("./patient submit '{}'", {}))
    trajectory = trajectory_module.build(event_lines=_bash_events_with_results(calls))
    assert _mode(trajectory, _grade(calls=_steady(22, 5000))) != "played"


def test_a_submit_after_a_long_heredoc_form_is_a_recorded_call() -> None:
    """A form written with `cat <<EOF` before the submit, longer than the 400
    characters the trajectory keeps for a judge, still counts as the submit."""
    form = "\n".join(f'  "field_{i}": "value {i}",' for i in range(40))
    submit = (
        f"cat > form.json <<'EOF'\n{{\n{form}\n}}\nEOF\n"
        './patient submit "$(cat form.json)"'
    )
    assert len(submit) > 400
    commands = [*_ask_commands(21), submit]
    trajectory = trajectory_module.build(event_lines=_bash_events(commands))
    assert trajectory is not None
    assert trajectory["patient_step_calls"] == 22
    assert "command" not in trajectory["steps"][-1]
    assert len(trajectory["steps"][-1]["input"]) == 400
    assert _mode(trajectory, _grade(calls=_steady(22, 5000))) == "played"

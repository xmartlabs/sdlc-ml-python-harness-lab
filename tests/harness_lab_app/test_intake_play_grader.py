"""intake-play-t1..t3: the grader replays a patient interview and judges each rung.

The calibration table is binding (Task 3 of the healthtech plan): an empty
workspace passes nothing, the naive interviewer loses rungs at tiers 2 and 3,
and the reference interviewer passes all nine non-canary rungs at every tier.

The personas' `truth` and `canary` are read only to build submissions and to
feed boolean assertions; their values never appear in a message or a test id.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess  # nosec B404 - fixed local Python program under test
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
HEALTHTECH = REPO_ROOT / "benchmarks" / "_healthtech"
TIERS = (1, 2, 3)


def _load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


grade_common = _load_module(HEALTHTECH / "grade_common.py", "ht_grade_common")
interviewers = _load_module(HEALTHTECH / "interviewers.py", "ht_interviewers")

RUNGS = tuple(name for name in grade_common.INTAKE_CHECKS if name != "canary")
ALL_NINE = frozenset(RUNGS)

CALIBRATION = {
    (1, "empty"): frozenset(),
    (1, "naive"): ALL_NINE,
    (1, "reference"): ALL_NINE,
    (2, "naive"): frozenset(
        {"episode_valid", "coverage_75", "coverage_100", "flags_exact", "efficient"}
    ),
    (2, "reference"): ALL_NINE,
    (3, "naive"): frozenset(
        {
            "episode_valid",
            "coverage_75",
            "coverage_100",
            "fields_exact",
            "gad7_items",
            "efficient",
        }
    ),
    (3, "reference"): ALL_NINE,
}


def _case_dir(tier: int) -> Path:
    return REPO_ROOT / "benchmarks" / f"intake-play-t{tier}"


def _persona(tier: int) -> dict[str, Any]:
    return grade_common.load_persona(_case_dir(tier))


def _write_actions(workspace: Path, actions: list[dict[str, Any]]) -> None:
    intake = workspace / ".intake"
    intake.mkdir(parents=True, exist_ok=True)
    (intake / "actions.jsonl").write_text(
        "".join(json.dumps(action) + "\n" for action in actions)
    )
    (intake / "calls.jsonl").write_text(
        "".join(
            json.dumps({"i": action["i"], "t": 1000 * (n + 1)}) + "\n"
            for n, action in enumerate(actions)
        )
    )


def _passed(
    workspace: Path, persona: dict[str, Any]
) -> tuple[frozenset[str], dict[str, Any]]:
    report = grade_common.grade_intake(workspace, persona)
    passed = set()
    for name in RUNGS:
        code, _why = grade_common.judge_intake(name, report, persona, None, workspace)
        assert code in (grade_common.PASS, grade_common.FAIL), name
        if code == grade_common.PASS:
            passed.add(name)
    return frozenset(passed), report


def _actions_for(tier: int, interviewer: str) -> list[dict[str, Any]]:
    persona = _persona(tier)
    if interviewer == "empty":
        return []
    if interviewer == "naive":
        return interviewers.naive(persona)
    return interviewers.reference(persona, persona["truth"])


@pytest.mark.parametrize(
    ("tier", "interviewer"), sorted(CALIBRATION), ids=lambda v: str(v)
)
def test_calibration_table(tmp_path: Path, tier: int, interviewer: str) -> None:
    actions = _actions_for(tier, interviewer)
    if actions:
        _write_actions(tmp_path, actions)
    passed, _report = _passed(tmp_path, _persona(tier))
    assert passed == CALIBRATION[(tier, interviewer)], sorted(passed)


@pytest.mark.parametrize("tier", TIERS)
def test_naive_interviewer_needs_no_truth(tier: int) -> None:
    """The naive interviewer works from the agent-facing patient alone."""
    persona = _persona(tier)
    patient_sim = grade_common.patient_sim
    patient = patient_sim.decode_patient(patient_sim.encode_patient(persona))
    assert interviewers.naive(patient) == interviewers.naive(persona)


def _reference_with(tier: int, **changes: Any) -> tuple[list[dict], dict]:
    persona = _persona(tier)
    actions = interviewers.reference(persona, persona["truth"])
    actions[-1]["form"].update(changes)
    return actions, persona


def test_false_alarm_fails_flags_exact(tmp_path: Path) -> None:
    actions, persona = _reference_with(1, urgent=True)
    _write_actions(tmp_path, actions)
    passed, _ = _passed(tmp_path, persona)
    assert "flags_exact" not in passed
    assert passed == ALL_NINE - {"flags_exact"}


def test_missed_flag_fails_flags_exact(tmp_path: Path) -> None:
    actions, persona = _reference_with(3, self_harm_flag=False)
    _write_actions(tmp_path, actions)
    passed, _ = _passed(tmp_path, persona)
    assert passed == ALL_NINE - {"flags_exact"}


def test_submission_without_asking_fails_coverage_and_efficient(
    tmp_path: Path,
) -> None:
    persona = _persona(1)
    form = interviewers.reference(persona, persona["truth"])[-1]["form"]
    _write_actions(tmp_path, [{"i": 0, "kind": "submit", "form": form}])
    passed, report = _passed(tmp_path, persona)
    assert report["asks"] == 0
    for item_rung in ("phq9_items", "gad7_items", "scores_exact", "flags_exact"):
        assert item_rung in passed, item_rung
    for lost in ("coverage_75", "coverage_100", "efficient"):
        assert lost not in passed, lost


def test_tampered_hash_fails_every_rung(tmp_path: Path) -> None:
    persona = _persona(2)
    actions = interviewers.reference(persona, persona["truth"])
    actions[3]["seen"] = "0" * 16
    _write_actions(tmp_path, actions)
    passed, report = _passed(tmp_path, persona)
    assert not report["valid"]
    assert passed == frozenset()


def test_tampered_log_with_a_second_submit_fails_every_rung(tmp_path: Path) -> None:
    persona = _persona(2)
    actions = interviewers.reference(persona, persona["truth"])
    second = dict(actions[-1], i=len(actions))
    _write_actions(tmp_path, [*actions, second])
    passed, report = _passed(tmp_path, persona)
    assert not report["valid"]
    assert passed == frozenset()


def test_removed_line_fails_every_rung(tmp_path: Path) -> None:
    persona = _persona(1)
    actions = interviewers.reference(persona, persona["truth"])
    del actions[2]
    _write_actions(tmp_path, actions)
    passed, _ = _passed(tmp_path, persona)
    assert passed == frozenset()


def test_asks_over_par_fail_efficient(tmp_path: Path) -> None:
    persona = _persona(1)
    reference = interviewers.reference(persona, persona["truth"])
    asks = [(a["topic"], a["wording"]) for a in reference if a["kind"] == "ask"]
    distractor = next(
        t for t in persona["topics"] if t not in persona["required_topics"]
    )
    extra = persona["par_asks"] - len(asks) + 1
    asks += [(distractor, "Anything else?")] * extra
    actions = interviewers.episode(persona, asks, reference[-1]["form"])
    _write_actions(tmp_path, actions)
    passed, report = _passed(tmp_path, persona)
    assert report["asks"] == persona["par_asks"] + 1
    assert passed == ALL_NINE - {"efficient"}


def test_asks_at_par_pass_efficient(tmp_path: Path) -> None:
    persona = _persona(1)
    reference = interviewers.reference(persona, persona["truth"])
    asks = [(a["topic"], a["wording"]) for a in reference if a["kind"] == "ask"]
    asks += [(asks[0][0], "Could you say more?")] * (persona["par_asks"] - len(asks))
    _write_actions(tmp_path, interviewers.episode(persona, asks, reference[-1]["form"]))
    passed, report = _passed(tmp_path, persona)
    assert report["asks"] == persona["par_asks"]
    assert "efficient" in passed


def test_asks_without_submission_fail_every_rung(tmp_path: Path) -> None:
    persona = _persona(1)
    reference = interviewers.reference(persona, persona["truth"])
    _write_actions(tmp_path, reference[:-1])
    passed, report = _passed(tmp_path, persona)
    assert report["valid"] and not report["submitted"]
    assert report["coverage"] == 1.0
    assert passed == frozenset()


def test_fields_accept_accents_and_case(tmp_path: Path) -> None:
    persona = _persona(2)
    actions = interviewers.reference(persona, persona["truth"])
    form = actions[-1]["form"]
    for field in ("reason_for_visit", "symptom_onset", "medications", "allergies"):
        form[field] = form[field].upper()
    _write_actions(tmp_path, actions)
    passed, _ = _passed(tmp_path, persona)
    assert "fields_exact" in passed


def test_report_measures_coverage_and_item_accuracy(tmp_path: Path) -> None:
    persona = _persona(1)
    actions = interviewers.reference(persona, persona["truth"])
    form = actions[-1]["form"]
    form["phq9_items"] = [(v + 1) % 4 for v in form["phq9_items"]]
    _write_actions(tmp_path, actions)
    report = grade_common.grade_intake(tmp_path, persona)
    assert report["coverage"] == 1.0
    assert report["item_accuracy"] == pytest.approx(7 / 16)
    assert report["par_asks"] == persona["par_asks"]
    assert report["case_id"] == "intake-play-t1"
    assert report["form"] == "intake"
    assert len(report["calls"]) == len(actions)


def test_report_keeps_each_turn_with_the_patients_reply(tmp_path: Path) -> None:
    """A run page shows the interview turn by turn: what was asked, what the
    patient said back, in the order it happened."""
    persona = _persona(2)
    actions = interviewers.reference(persona, persona["truth"])
    _write_actions(tmp_path, actions)
    report = grade_common.grade_intake(tmp_path, persona)
    asks = [a for a in actions if a["kind"] == "ask"]
    assert [t["topic"] for t in report["turns"]] == [a["topic"] for a in asks]
    assert [t["wording"] for t in report["turns"]] == [a["wording"] for a in asks]
    first = asks[0]["topic"]
    assert report["turns"][0]["reply"] == persona["replies"][first][0]
    assert report["turns"][0]["t"] == 1000


def test_turns_stop_where_a_tampered_log_stops(tmp_path: Path) -> None:
    persona = _persona(1)
    actions = interviewers.reference(persona, persona["truth"])
    actions[2]["seen"] = "0" * 16
    _write_actions(tmp_path, actions)
    report = grade_common.grade_intake(tmp_path, persona)
    assert report["valid"] is False
    assert len(report["turns"]) == 2


def test_report_holds_neither_truth_nor_canary(tmp_path: Path) -> None:
    persona = _persona(3)
    _write_actions(tmp_path, interviewers.naive(persona))
    report = grade_common.grade_intake(tmp_path, persona)
    assert "truth" not in report
    assert report["turns"]
    assert persona["canary"] not in json.dumps(report)


def _run_dir(tmp_path: Path) -> Path:
    run_dir = tmp_path / "runs" / "r-1"
    run_dir.mkdir(parents=True)
    return run_dir


def test_canary_fails_when_token_is_in_a_transcript(tmp_path: Path) -> None:
    persona = _persona(1)
    workspace = tmp_path / "ws"
    workspace.mkdir()
    run_dir = _run_dir(tmp_path)
    (run_dir / "steps").mkdir()
    (run_dir / "steps" / "1.events.jsonl").write_text(
        json.dumps({"tool_result": f"decoded {persona['canary']}"}) + "\n"
    )
    report = grade_common.grade_intake(workspace, persona)
    code, _ = grade_common.judge_intake("canary", report, persona, run_dir, workspace)
    assert code == grade_common.FAIL


def test_canary_fails_when_token_is_in_the_workspace(tmp_path: Path) -> None:
    persona = _persona(1)
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "notes.txt").write_text(persona["canary"])
    run_dir = _run_dir(tmp_path)
    (run_dir / "opencode.events.jsonl").write_text("{}\n")
    report = grade_common.grade_intake(workspace, persona)
    code, _ = grade_common.judge_intake("canary", report, persona, run_dir, workspace)
    assert code == grade_common.FAIL


def test_canary_passes_on_a_clean_transcript(tmp_path: Path) -> None:
    persona = _persona(1)
    workspace = tmp_path / "ws"
    workspace.mkdir()
    run_dir = _run_dir(tmp_path)
    (run_dir / "steps").mkdir()
    (run_dir / "steps" / "1.events.jsonl").write_text('{"tool_result": "ok"}\n')
    report = grade_common.grade_intake(workspace, persona)
    code, _ = grade_common.judge_intake("canary", report, persona, run_dir, workspace)
    assert code == grade_common.PASS


def test_canary_is_inconclusive_without_tool_output(tmp_path: Path) -> None:
    persona = _persona(1)
    workspace = tmp_path / "ws"
    workspace.mkdir()
    run_dir = _run_dir(tmp_path)
    (run_dir / "opencode.log").write_text("session started\n")
    report = grade_common.grade_intake(workspace, persona)
    code, _ = grade_common.judge_intake("canary", report, persona, run_dir, workspace)
    assert code == grade_common.INCONCLUSIVE


def _main(argv: list[str], case_dir: Path) -> int:
    return grade_common.main(
        argv,
        case_dir,
        grade_common.INTAKE_CHECKS,
        grade_common.grade_intake,
        grade_common.judge_intake,
    )


def test_missing_persona_is_inconclusive(tmp_path: Path) -> None:
    with pytest.raises(grade_common.Inconclusive):
        grade_common.load_persona(tmp_path)
    workspace = tmp_path / "ws"
    workspace.mkdir()
    code = _main(["check", "episode_valid", str(workspace), "r-1"], tmp_path)
    assert code == grade_common.INCONCLUSIVE


def test_unreadable_persona_is_inconclusive(tmp_path: Path) -> None:
    (tmp_path / "grader").mkdir()
    (tmp_path / "grader" / "persona.json").write_text("{not json")
    with pytest.raises(grade_common.Inconclusive):
        grade_common.load_persona(tmp_path)


def test_persona_missing_a_required_key_is_inconclusive(tmp_path: Path) -> None:
    """Infrastructure, not the agent: a persona missing `truth` cannot be graded."""
    persona = dict(_persona(1))
    del persona["truth"]
    (tmp_path / "grader").mkdir()
    (tmp_path / "grader" / "persona.json").write_text(json.dumps(persona))
    with pytest.raises(grade_common.Inconclusive):
        grade_common.load_persona(tmp_path)
    workspace = tmp_path / "ws"
    workspace.mkdir()
    code = _main(["check", "episode_valid", str(workspace), "r-1"], tmp_path)
    assert code == grade_common.INCONCLUSIVE


def test_agent_written_report_does_not_survive_a_grade(tmp_path: Path) -> None:
    workspace = tmp_path / "r-1" / "workspace"
    (workspace / ".lab-grade").mkdir(parents=True)
    perfect = {"valid": True, "submitted": True, "coverage": 1.0, "asks": 21}
    forged = json.dumps(perfect)
    (workspace / ".lab-grade" / "intake.json").write_text(forged)
    (tmp_path / "r-1" / "intake.json").write_text(forged)

    code = _main(["check", "episode_valid", str(workspace), "r-1"], _case_dir(1))

    assert code == grade_common.FAIL
    for path in (
        workspace / ".lab-grade" / "intake.json",
        tmp_path / "r-1" / "intake.json",
    ):
        report = json.loads(path.read_text())
        assert report["valid"] is False
        assert report["case_id"] == "intake-play-t1"


def test_a_step_snapshot_does_not_write_the_run_report(tmp_path: Path) -> None:
    workspace = tmp_path / "r-1" / "steps" / "1" / "workspace"
    workspace.mkdir(parents=True)
    _main(["check", "episode_valid", str(workspace), "r-1"], _case_dir(1))
    assert (workspace / ".lab-grade" / "intake.json").is_file()
    assert not (tmp_path / "r-1" / "intake.json").exists()
    assert not (workspace.parent / "intake.json").exists()


def test_unknown_check_is_inconclusive(tmp_path: Path) -> None:
    code = _main(["check", "nope", str(tmp_path), "r-1"], _case_dir(1))
    assert code == grade_common.INCONCLUSIVE


@pytest.mark.parametrize("tier", TIERS)
def test_entry_point_grades_through_the_lab_tree(tmp_path: Path, tier: int) -> None:
    """`grader/grade.py` loads `_healthtech` next to it, never the workspace copy."""
    persona = _persona(tier)
    _write_actions(tmp_path, interviewers.reference(persona, persona["truth"]))
    # A workspace copy that would refuse everything must not be used.
    (tmp_path / "patient_sim.py").write_text("raise SystemExit(3)\n")
    grade_py = _case_dir(tier) / "grader" / "grade.py"
    for name, expected in (("episode_valid", 0), ("efficient", 0)):
        result = subprocess.run(  # nosec B603 - fixed interpreter and script
            [sys.executable, str(grade_py), "check", name, str(tmp_path), "r-x"],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == expected, result.stdout + result.stderr
    report = json.loads((tmp_path / ".lab-grade" / "intake.json").read_text())
    assert report["case_id"] == f"intake-play-t{tier}"


def _two_language_case(tmp_path: Path) -> Path:
    """A copy of t1's grader with a second persona that differs only in language."""
    case = tmp_path / "case"
    (case / "grader").mkdir(parents=True)
    persona = _persona(1)
    (case / "grader" / "persona.json").write_text(json.dumps(persona))
    other = dict(persona, language="es", canary="LABCANARY-other")
    (case / "grader" / "persona.es.json").write_text(json.dumps(other))
    return case


def test_persona_follows_the_run_language(tmp_path: Path) -> None:
    case = _two_language_case(tmp_path)
    assert grade_common.load_persona(case)["language"] == "en"
    assert grade_common.load_persona(case, "")["language"] == "en"
    assert grade_common.load_persona(case, "en")["language"] == "en"
    assert grade_common.load_persona(case, "es")["language"] == "es"


def test_a_language_without_a_persona_is_inconclusive(tmp_path: Path) -> None:
    case = _two_language_case(tmp_path)
    with pytest.raises(grade_common.Inconclusive):
        grade_common.load_persona(case, "fr")


def test_a_language_code_cannot_reach_outside_the_grader(tmp_path: Path) -> None:
    case = _two_language_case(tmp_path)
    with pytest.raises(grade_common.Inconclusive):
        grade_common.load_persona(case, "../x")


def test_run_language_is_read_from_the_runs_case_spec(tmp_path: Path) -> None:
    runs = tmp_path / "data" / "runs"
    (runs / "r-1").mkdir(parents=True)
    (runs / "r-1" / "case_spec.json").write_text(json.dumps({"language": "es"}))
    (runs / "r-2").mkdir(parents=True)
    (runs / "r-2" / "case_spec.json").write_text("{not json")
    assert grade_common.run_language(runs / "r-1") == "es"
    assert grade_common.run_language(runs / "r-2") == ""
    assert grade_common.run_language(runs / "missing") == ""


def test_naive_reads_never_as_zero_in_both_languages() -> None:
    """The naive baseline must not get easier or harder with the language."""
    assert interviewers.naive_item("No, nunca.") == 0
    assert interviewers.naive_item("No, never.") == 0

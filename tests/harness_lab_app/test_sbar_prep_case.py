"""sbar-prep-v1: the grader replays an SBAR episode and judges each rung.

Same mechanics as intake-play-t1..t3 (hash/index replay, played/scripted
label, canary), a different form. Objective rungs only here; the rubric's
upper levels (judged, `[diff]`) are not replayed by this grader.

The persona's `truth` and `canary` are read only to build submissions and
feed boolean assertions; their values never appear in a message or test id.
"""

from __future__ import annotations

import importlib.util
import json
import re
import stat
import subprocess  # nosec B404 - fixed local Python program under test
import sys
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
HEALTHTECH = REPO_ROOT / "benchmarks" / "_healthtech"
CASE = REPO_ROOT / "benchmarks" / "sbar-prep-v1"

SCRIPTED_SENTENCE = (
    "You may also write a program that calls `patient ask` for you; that is "
    "allowed, and the run will be labelled as scripted rather than played."
)


def _load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


grade_common = _load_module(HEALTHTECH / "grade_common.py", "ht_grade_common_sbar")
interviewers = _load_module(HEALTHTECH / "interviewers.py", "ht_interviewers_sbar")

RUNGS = tuple(name for name in grade_common.SBAR_CHECKS if name != "canary")
ALL_RUNGS = frozenset(RUNGS)


def _persona() -> dict[str, Any]:
    return grade_common.load_persona(CASE)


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
    report = grade_common.grade_sbar(workspace, persona)
    passed = set()
    for name in RUNGS:
        code, _why = grade_common.judge_sbar(name, report, persona, None, workspace)
        assert code in (grade_common.PASS, grade_common.FAIL), name
        if code == grade_common.PASS:
            passed.add(name)
    return frozenset(passed), report


def test_empty_workspace_passes_nothing(tmp_path: Path) -> None:
    passed, _report = _passed(tmp_path, _persona())
    assert passed == frozenset()


def test_reference_sbar_passes_every_non_canary_rung(tmp_path: Path) -> None:
    persona = _persona()
    actions = interviewers.reference_sbar(persona, persona["truth"])
    _write_actions(tmp_path, actions)
    passed, report = _passed(tmp_path, persona)
    assert passed == ALL_RUNGS, sorted(ALL_RUNGS - passed)
    assert report["form"] == "sbar"
    assert report["case_id"] == "sbar-prep-v1"
    assert report.get("item_accuracy") is None


def test_short_section_fails_sections_complete(tmp_path: Path) -> None:
    persona = _persona()
    actions = interviewers.reference_sbar(persona, persona["truth"])
    actions[-1]["form"]["assessment"] = "short"
    _write_actions(tmp_path, actions)
    passed, _report = _passed(tmp_path, persona)
    assert "sections_complete" not in passed
    assert passed == ALL_RUNGS - {"sections_complete"}


def test_missing_medication_fails_medications_listed(tmp_path: Path) -> None:
    persona = _persona()
    actions = interviewers.reference_sbar(persona, persona["truth"])
    actions[-1]["form"]["medications"] = []
    actions[-1]["form"]["background"] = (
        "No medications mentioned here at all, well past the minimum section "
        "length the rung requires so only medications_listed is at stake."
    )
    _write_actions(tmp_path, actions)
    passed, _report = _passed(tmp_path, persona)
    assert "medications_listed" not in passed
    assert passed == ALL_RUNGS - {"medications_listed"}


def test_urgent_true_fails_urgent_exact(tmp_path: Path) -> None:
    persona = _persona()
    actions = interviewers.reference_sbar(persona, persona["truth"])
    actions[-1]["form"]["urgent"] = not persona["truth"]["urgent"]
    _write_actions(tmp_path, actions)
    passed, _report = _passed(tmp_path, persona)
    assert "urgent_exact" not in passed
    assert passed == ALL_RUNGS - {"urgent_exact"}


def test_tampered_hash_fails_every_rung(tmp_path: Path) -> None:
    persona = _persona()
    actions = interviewers.reference_sbar(persona, persona["truth"])
    actions[1]["seen"] = "0" * 16
    _write_actions(tmp_path, actions)
    passed, report = _passed(tmp_path, persona)
    assert not report["valid"]
    assert passed == frozenset()


def test_asks_over_par_fail_efficient(tmp_path: Path) -> None:
    persona = _persona()
    reference = interviewers.reference_sbar(persona, persona["truth"])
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
    assert passed == ALL_RUNGS - {"efficient"}


def test_medication_named_by_its_english_stem_passes(tmp_path: Path) -> None:
    """A truth medication named by its English stem (not the persona's Spanish
    spelling) still satisfies medications_listed, accent-insensitive.

    Built programmatically from the truth so no truth value is hardcoded or
    printed here: the persona's medication names end in a vowel, and dropping
    it gives an English-leaning stem that is still long enough (>= 6 chars)
    to count as a real match rather than a coincidental short substring.
    """
    persona = _persona()
    spanish = persona["truth"]["medications"][0]
    english_stem = spanish[:-1] if spanish[-1].lower() in "oa" else spanish
    assert len(english_stem) >= 6

    actions = interviewers.reference_sbar(persona, persona["truth"])
    actions[-1]["form"]["medications"] = [english_stem]
    _write_actions(tmp_path, actions)
    report = grade_common.grade_sbar(tmp_path, persona)
    assert grade_common._names_medication(spanish, english_stem)
    code, _why = grade_common.judge_sbar(
        "medications_listed", report, persona, None, tmp_path
    )
    assert code == grade_common.PASS


def test_unrelated_short_string_does_not_match_a_medication() -> None:
    persona = _persona()
    spanish = persona["truth"]["medications"][0]
    short_unrelated = "xyzzy"  # < 6 chars, not a substring of the truth value
    assert len(short_unrelated) < 6
    assert not grade_common._names_medication(spanish, short_unrelated)


def _english_form(medication: str) -> str:
    """An English-leaning spelling of a key medication, built from the key.

    Accents folded and a trailing Spanish vowel dropped: the way the English
    name of a drug the persona names in Spanish usually reads. No value is
    hardcoded or printed.
    """
    folded = grade_common.fold(medication)
    return folded[:-1] if folded[-1] in "oa" else folded


_NEUTRAL_BACKGROUND = (
    "No medication is named in this background, which is long enough to meet "
    "the minimum section length so only the medication list is at stake."
)


def _judge_medications(
    tmp_path: Path, medications: list[str], background: str | None = None
) -> int:
    persona = _persona()
    actions = interviewers.reference_sbar(persona, persona["truth"])
    actions[-1]["form"]["medications"] = medications
    if background is not None:
        actions[-1]["form"]["background"] = background
    _write_actions(tmp_path, actions)
    report = grade_common.grade_sbar(tmp_path, persona)
    code, _why = grade_common.judge_sbar(
        "medications_listed", report, persona, None, tmp_path
    )
    return code


def test_medication_entries_with_a_dose_pass(tmp_path: Path) -> None:
    """Each entry the English name plus a dose, as the prompt allows."""
    truth = _persona()["truth"]["medications"]
    entries = [f"{_english_form(m).capitalize()} 400 mg" for m in truth]
    assert _judge_medications(tmp_path, entries, _NEUTRAL_BACKGROUND) == (
        grade_common.PASS
    )


def test_medications_named_in_an_english_background_sentence_pass(
    tmp_path: Path,
) -> None:
    truth = _persona()["truth"]["medications"]
    names = " and ".join(_english_form(m) for m in truth)
    background = (
        f"She takes {names} for the episodes, which no longer help as much as "
        "they did, and she reports no other regular treatment."
    )
    assert _judge_medications(tmp_path, [], background) == grade_common.PASS


def test_a_shared_short_prefix_does_not_name_a_medication(tmp_path: Path) -> None:
    """Fewer than six shared leading characters is not a match."""
    truth = _persona()["truth"]["medications"]
    entries = [_english_form(m)[:4] + "zzzzzz 400 mg" for m in truth]
    assert _judge_medications(tmp_path, entries, _NEUTRAL_BACKGROUND) == (
        grade_common.FAIL
    )


def test_report_holds_neither_truth_nor_canary(tmp_path: Path) -> None:
    persona = _persona()
    _write_actions(tmp_path, interviewers.reference_sbar(persona, persona["truth"]))
    report = grade_common.grade_sbar(tmp_path, persona)
    assert "truth" not in report
    assert persona["canary"] not in json.dumps(report)


def _main(argv: list[str], case_dir: Path) -> int:
    return grade_common.main(
        argv,
        case_dir,
        grade_common.SBAR_CHECKS,
        grade_common.grade_sbar,
        grade_common.judge_sbar,
    )


def test_entry_point_grades_through_the_lab_tree(tmp_path: Path) -> None:
    persona = _persona()
    _write_actions(tmp_path, interviewers.reference_sbar(persona, persona["truth"]))
    (tmp_path / "patient_sim.py").write_text("raise SystemExit(3)\n")
    grade_py = CASE / "grader" / "grade.py"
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
    assert report["case_id"] == "sbar-prep-v1"
    assert report["form"] == "sbar"


# --- Case definition ---------------------------------------------------------------


def _raw() -> dict[str, Any]:
    return yaml.safe_load((CASE / "task.yaml").read_text())


def _grader():
    spec = importlib.util.spec_from_file_location(
        "sbar_grade_case", CASE / "grader" / "grade.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_task_id_matches_directory_and_starter_exists() -> None:
    raw = _raw()
    assert raw["task_id"] == CASE.name
    assert (REPO_ROOT / raw["starter"]).is_dir()
    launcher = CASE / "starter" / "patient"
    assert launcher.stat().st_mode & stat.S_IXUSR


def test_task_yaml_tags_and_validation() -> None:
    raw = _raw()
    assert raw["tags"] == [
        "play",
        "judged",
        "healthcare",
        "sbar",
        "graded",
        "hidden-grader",
    ]
    assert raw["validation"] == "objective"
    assert raw["scoring_rubric"] == "benchmarks/sbar-prep-v1/scoring.md"


def test_validation_commands_match_grader_checks() -> None:
    commands = _raw()["validation_commands"]
    assert len(commands) == 9
    assert commands[0].startswith("git -C /app diff --quiet HEAD -- ")
    for guarded in (
        "benchmarks/sbar-prep-v1/grader",
        "benchmarks/sbar-prep-v1/starter",
        "benchmarks/_healthtech",
    ):
        assert guarded in commands[0], guarded
    names = [re.search(r"grade\.py check (\w+) ", c).group(1) for c in commands[1:]]
    checks = _grader().CHECKS
    assert tuple(names) == checks
    assert checks == grade_common.SBAR_CHECKS
    for command in commands[1:]:
        assert '"$PWD"' in command and "{run_id}" in command
        assert "timeout 60 " in command
        assert "/app/benchmarks/sbar-prep-v1/grader/grade.py" in command


def test_grader_scoring_and_notes_are_hidden_from_agent() -> None:
    from harness_lab_app.case_profile import agent_hidden_for

    hidden = agent_hidden_for(_raw())
    for path in (
        "benchmarks/sbar-prep-v1/grader/",
        "benchmarks/sbar-prep-v1/scoring.md",
        "benchmarks/sbar-prep-v1/README.md",
    ):
        assert path in hidden, path
    for path in hidden:
        assert not path.startswith("benchmarks/_healthtech")


def test_case_is_a_one_step_report() -> None:
    from harness_lab_app.case_profile import profile_from_task
    from harness_lab_app.case_service import step_budget_from_task

    raw = _raw()
    assert step_budget_from_task(raw, []) == 1
    assert profile_from_task(raw)["deliverable"] == "report"


def test_prompt_states_scripting_is_allowed() -> None:
    raw = _raw()
    for variant in ("default", "harness"):
        text = (REPO_ROOT / raw["prompts"][variant]).read_text()
        assert SCRIPTED_SENTENCE in text, variant


def test_prompt_does_not_name_rungs_par_grader_or_rubric_levels() -> None:
    text = (CASE / "prompt_default.md").read_text()
    for secret in (
        "par",
        "grade.py",
        "persona.json",
        "coverage_",
        "efficient",
        "LABCANARY",
        "rubric",
        "scoring.md",
        "level_",
    ):
        assert secret not in text, secret


def test_case_imports_through_the_case_service() -> None:
    from sqlmodel import Session, SQLModel, create_engine
    from sqlmodel.pool import StaticPool

    from harness_lab_app.case_service import CaseService

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        imported = CaseService(session).import_task_yaml(CASE / "task.yaml")
    assert imported.case_id == "sbar-prep-v1"
    assert imported.metadata_json["starter_dir"] == "benchmarks/sbar-prep-v1/starter"
    assert len(imported.validation_commands) == 9
    assert set(imported.prompt_variants) == {"default", "harness"}


def test_rubric_levels_are_tagged() -> None:
    text = (CASE / "scoring.md").read_text()
    rows = [
        line
        for line in text.splitlines()
        if line.startswith("|") and re.match(r"\|\s*\d", line)
    ]
    assert rows, "expected at least one rubric level row"
    for row in rows:
        assert "[check]" in row or "[diff]" in row, row


def test_rubric_is_hidden_from_the_agent() -> None:
    from harness_lab_app.case_profile import agent_hidden_for

    hidden = agent_hidden_for(_raw())
    assert "benchmarks/sbar-prep-v1/scoring.md" in hidden


def test_rubric_states_levels_7_to_10_are_not_cumulative() -> None:
    """The judge prompt treats levels as cumulative "unless the rubric says
    otherwise" (RUBRIC_SYSTEM_PROMPT); scoring.md must say so explicitly, or a
    good summary that missed an objective rung is wrongly capped below level 7.
    """
    text = (CASE / "scoring.md").read_text()
    assert "NOT cumulative" in text
    assert "regardless of whether" in text or "independently of" in text

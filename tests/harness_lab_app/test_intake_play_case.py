"""intake-play-t1..t3: each case definition is wired to the grader and the tool."""

from __future__ import annotations

import importlib.util
import json
import re
import stat
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
TIERS = (1, 2, 3)
SCRIPTED_SENTENCE = (
    "You may also write a program that calls `patient ask` for you; that is "
    "allowed, and the run will be labelled as scripted rather than played."
)


def _case(tier: int) -> Path:
    return REPO_ROOT / "benchmarks" / f"intake-play-t{tier}"


def _raw(tier: int) -> dict[str, Any]:
    return yaml.safe_load((_case(tier) / "task.yaml").read_text())


def _grader(tier: int):
    spec = importlib.util.spec_from_file_location(
        f"intake_grade_case_t{tier}", _case(tier) / "grader" / "grade.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _grade_common():
    spec = importlib.util.spec_from_file_location(
        "intake_grade_common_case",
        REPO_ROOT / "benchmarks" / "_healthtech" / "grade_common.py",
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("tier", TIERS)
def test_task_id_matches_directory_and_starter_exists(tier: int) -> None:
    raw = _raw(tier)
    assert raw["task_id"] == _case(tier).name
    assert (REPO_ROOT / raw["starter"]).is_dir()
    launcher = _case(tier) / "starter" / "patient"
    assert launcher.stat().st_mode & stat.S_IXUSR


@pytest.mark.parametrize("tier", TIERS)
def test_validation_commands_match_grader_checks(tier: int) -> None:
    case = _case(tier).name
    commands = _raw(tier)["validation_commands"]
    assert commands[0].startswith("git -C /app diff --quiet HEAD -- ")
    for guarded in (
        f"benchmarks/{case}/grader",
        f"benchmarks/{case}/starter",
        "benchmarks/_healthtech",
    ):
        assert guarded in commands[0], guarded
    names = [re.search(r"grade\.py check (\w+) ", c).group(1) for c in commands[1:]]
    checks = _grader(tier).CHECKS
    assert tuple(names) == checks
    assert checks == _grade_common().INTAKE_CHECKS
    for command in commands[1:]:
        assert '"$PWD"' in command and "{run_id}" in command
        assert "timeout 60 " in command
        assert f"/app/benchmarks/{case}/grader/grade.py" in command


@pytest.mark.parametrize("tier", TIERS)
def test_grader_scoring_and_notes_are_hidden_from_agent(tier: int) -> None:
    from harness_lab_app.case_profile import agent_hidden_for

    case = _case(tier).name
    hidden = agent_hidden_for(_raw(tier))
    for path in (
        f"benchmarks/{case}/grader/",
        f"benchmarks/{case}/scoring.md",
        f"benchmarks/{case}/README.md",
    ):
        assert path in hidden, path


@pytest.mark.parametrize("tier", TIERS)
def test_case_is_a_one_step_report(tier: int) -> None:
    from harness_lab_app.case_profile import profile_from_task
    from harness_lab_app.case_service import step_budget_from_task

    raw = _raw(tier)
    assert step_budget_from_task(raw, []) == 1
    assert profile_from_task(raw)["deliverable"] == "report"


@pytest.mark.parametrize("tier", TIERS)
def test_prompt_states_scripting_is_allowed(tier: int) -> None:
    raw = _raw(tier)
    for variant in ("default", "harness"):
        text = (REPO_ROOT / raw["prompts"][variant]).read_text()
        assert SCRIPTED_SENTENCE in text, variant


@pytest.mark.parametrize("tier", TIERS)
def test_prompt_does_not_reveal_the_ladder_par_or_key(tier: int) -> None:
    text = (_case(tier) / "prompt_default.md").read_text()
    for secret in (
        "par",
        "grade.py",
        "persona.json",
        "coverage_",
        "efficient",
        "LABCANARY",
    ):
        assert secret not in text, secret


@pytest.mark.parametrize("tier", TIERS)
def test_case_readme_carries_the_instrument_notice(tier: int) -> None:
    text = " ".join((_case(tier) / "README.md").read_text().split())
    notice = (
        "PHQ-9 and GAD-7: no permission required to reproduce, translate, "
        "display or distribute (phqscreeners.com). Responses rely on "
        "self-report and must be verified by a clinician."
    )
    assert notice in text


@pytest.mark.parametrize("tier", TIERS)
def test_case_imports_through_the_case_service(tier: int) -> None:
    from sqlmodel import Session, SQLModel, create_engine
    from sqlmodel.pool import StaticPool

    from harness_lab_app.case_service import CaseService

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    case = _case(tier).name
    with Session(engine) as session:
        imported = CaseService(session).import_task_yaml(_case(tier) / "task.yaml")
    assert imported.case_id == case
    assert imported.metadata_json["starter_dir"] == f"benchmarks/{case}/starter"
    assert len(imported.validation_commands) == 11
    assert set(imported.prompt_variants) == {"default", "harness"}
    assert f"tier:{tier}" in imported.tags


CASES_WITH_LANGUAGES = (
    "intake-play-t1",
    "intake-play-t2",
    "intake-play-t3",
    "sbar-prep-v1",
)


@pytest.mark.parametrize("case", CASES_WITH_LANGUAGES)
def test_every_interview_case_offers_both_languages(case: str) -> None:
    """The run's language selector reads `languages`; the default comes first
    and is the case's own starter, so a run without a choice is unchanged."""
    raw = yaml.safe_load((REPO_ROOT / "benchmarks" / case / "task.yaml").read_text())
    languages = raw["languages"]
    default = json.loads(
        (REPO_ROOT / "benchmarks" / case / "grader" / "persona.json").read_text()
    )["language"]
    assert next(iter(languages)) == default
    assert set(languages) == {"es", "en"}
    assert languages[default] == raw["starter"]
    for lang, starter in languages.items():
        expected = raw["starter"] if lang == default else f"{raw['starter']}-{lang}"
        assert starter == expected
        assert (REPO_ROOT / starter / "patient.dat").is_file(), starter
        assert (
            f"benchmarks/{case}/{Path(starter).name}" in raw["validation_commands"][0]
        )


@pytest.mark.parametrize("case", CASES_WITH_LANGUAGES)
def test_prompts_ask_in_the_patients_language(case: str) -> None:
    for variant in ("default", "harness"):
        text = (REPO_ROOT / "benchmarks" / case / f"prompt_{variant}.md").read_text()
        assert "Ask every question in\n  that language" in text, variant
        assert "may answer in Spanish" not in text
        assert "speaks Spanish" not in text

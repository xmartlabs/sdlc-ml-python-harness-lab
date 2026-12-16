"""A continuation can hand the workspace to another model (RunService.continue_run)."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine

from harness_lab_app import run_service as run_service_module
from harness_lab_app.models import Case, CaseType, RunEvent
from harness_lab_app.run_service import RunService
from harness_lab_app.schemas import RunConfigCreate, RunCreate


@pytest.fixture
def service(monkeypatch):
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr(
        run_service_module, "continuation_source_dir", lambda _run_id: Path("/x")
    )
    with Session(engine) as session:
        session.add(
            Case(
                case_id="opencity3d-v1",
                name="opencity3d-v1",
                type=CaseType.single_prompt,
                prompt_variants={"default": "Build the city."},
                max_steps=5,
            )
        )
        session.commit()
        yield RunService(session)


def _finished_parent(service: RunService) -> str:
    run = service.create_run(
        RunCreate(
            run_id="opencity3d-v1-K-002",
            config=RunConfigCreate(
                case_id="opencity3d-v1",
                prompt_variant="default",
                harness="claude",
                executor_model="claude-sonnet-5-5",
                executor_effort="high",
                dry_run=True,
            ),
        )
    )
    run.state = run_service_module.RunState.completed
    service.session.add(run)
    service.session.commit()
    return run.run_id


def test_a_continuation_keeps_the_parents_model_and_effort_by_default(service):
    parent = _finished_parent(service)

    child = service.continue_run(parent, "Add traffic lights.")

    config = service.get_run_config(child.run_config_id)
    assert (config.harness, config.executor_model, config.executor_effort) == (
        "claude",
        "claude-sonnet-5-5",
        "high",
    )


def test_a_continuation_can_hand_the_workspace_to_another_model(service):
    parent = _finished_parent(service)

    child = service.continue_run(
        parent, "Fix the street layout.", executor_model=" claude-opus-5-5 "
    )

    config = service.get_run_config(child.run_config_id)
    assert config.harness == "claude"
    assert config.executor_model == "claude-opus-5-5"
    # Levels are per model: the new one runs at its CLI's default.
    assert config.executor_effort == ""
    assert config.continuation_prompt == "Fix the street layout."
    assert config.resume is True
    assert child.parent_run_id == parent
    events = [event.message for event in service.session.query(RunEvent).all()]
    assert f"Continues run {parent} with claude-opus-5-5" in events


def test_naming_the_same_model_keeps_the_effort(service):
    parent = _finished_parent(service)

    child = service.continue_run(parent, "Go on.", executor_model="claude-sonnet-5-5")

    assert service.get_run_config(child.run_config_id).executor_effort == "high"


def test_a_continuation_can_hand_the_workspace_to_another_harness(service):
    parent = _finished_parent(service)

    child = service.continue_run(
        parent, "Make it realistic.", executor_model="gpt-6.3-astra", harness="codex"
    )

    config = service.get_run_config(child.run_config_id)
    assert (config.harness, config.executor_model, config.executor_effort) == (
        "codex",
        "gpt-6.3-astra",
        "",
    )
    assert config.resume is True
    events = [event.message for event in service.session.query(RunEvent).all()]
    assert f"Continues run {parent} with codex · gpt-6.3-astra" in events


def test_a_new_harness_never_inherits_the_parents_model(service):
    # claude-sonnet-5-5 means nothing to gemini: empty is the CLI's own default.
    parent = _finished_parent(service)

    child = service.continue_run(parent, "Go on.", harness="gemini")

    config = service.get_run_config(child.run_config_id)
    assert config.harness == "gemini"
    assert config.executor_model is None
    assert config.planner_model is None
    assert config.executor_effort == ""


def test_naming_the_parents_harness_is_the_same_as_leaving_it_unset(service):
    parent = _finished_parent(service)

    child = service.continue_run(parent, "Go on.", harness="claude")

    config = service.get_run_config(child.run_config_id)
    assert (config.executor_model, config.executor_effort) == (
        "claude-sonnet-5-5",
        "high",
    )


def test_the_request_refuses_an_unknown_harness():
    from pydantic import ValidationError

    from harness_lab_app.schemas import RunContinueRequest

    with pytest.raises(ValidationError):
        RunContinueRequest(prompt="Go on.", harness="cursor")


def test_a_continuation_can_pick_another_effort_for_the_same_model(service):
    # The chooser picks a model and its effort together: Sonnet at high can
    # hand the workspace to Sonnet at low.
    parent = _finished_parent(service)

    child = service.continue_run(
        parent, "Go on.", executor_model="claude-sonnet-5-5", executor_effort="low"
    )

    assert service.get_run_config(child.run_config_id).executor_effort == "low"
    events = [event.message for event in service.session.query(RunEvent).all()]
    assert f"Continues run {parent} with claude-sonnet-5-5 · low" in events


def test_an_explicit_empty_effort_runs_at_the_cli_default(service):
    # None inherits; "" is a choice: the CLI's own default level.
    parent = _finished_parent(service)

    child = service.continue_run(
        parent, "Go on.", executor_model="claude-sonnet-5-5", executor_effort=""
    )

    assert service.get_run_config(child.run_config_id).executor_effort == ""


def test_a_new_model_can_carry_its_own_effort(service):
    parent = _finished_parent(service)

    child = service.continue_run(
        parent, "Go on.", executor_model="claude-opus-5-5", executor_effort="max"
    )

    config = service.get_run_config(child.run_config_id)
    assert (config.executor_model, config.executor_effort) == ("claude-opus-5-5", "max")


def test_the_request_refuses_an_unknown_effort():
    from pydantic import ValidationError

    from harness_lab_app.schemas import RunContinueRequest

    with pytest.raises(ValidationError):
        RunContinueRequest(prompt="Go on.", executor_effort="turbo")
    assert RunContinueRequest(prompt="Go on.").executor_effort is None
    assert (
        RunContinueRequest(prompt="Go on.", executor_effort=" HIGH ").executor_effort
        == "high"
    )


def _imported_parent(service: RunService) -> str:
    """A run the lab did not run: a calibration reference imported by hand."""
    parent = _finished_parent(service)
    run = service.get_run(parent)
    config = service.get_run_config(run.run_config_id)
    config.harness = "reference"
    config.executor_model = "reference-solution"
    config.executor_effort = ""
    service.session.add(config)
    service.session.commit()
    return parent


def test_an_imported_run_cannot_hand_down_a_harness_it_does_not_have(service):
    parent = _imported_parent(service)

    with pytest.raises(run_service_module.RunContinueError, match="Pick the model"):
        service.continue_run(parent, "Add missions.")


def test_an_imported_run_continues_with_the_harness_the_operator_picks(service):
    parent = _imported_parent(service)

    child = service.continue_run(
        parent, "Add missions.", harness="claude", executor_model="claude-sonnet-5-5"
    )

    config = service.get_run_config(child.run_config_id)
    assert (config.harness, config.executor_model) == ("claude", "claude-sonnet-5-5")

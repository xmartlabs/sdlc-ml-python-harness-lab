"""The run page's Prompt tab: what a run was told, read back from disk."""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from sqlmodel import Session, SQLModel, create_engine

from harness_lab_app import run_prompts as run_prompts_module
from harness_lab_app.api import create_app
from harness_lab_app.models import Run, RunConfig
from harness_lab_app.run_prompts import run_prompts


def _run_dir(tmp_path):
    run_dir = tmp_path / "chess3d-v1-K-108-C-001"
    (run_dir / "steps").mkdir(parents=True)
    (run_dir / "prompt.md").write_text("# Step one\nBuild the board.\n")
    for step in (2, 10, 3):
        (run_dir / "steps" / f"step-{step}-prompt.md").write_text(f"step {step}\n")
    # Not a prompt: a step's log sits in the same folder.
    (run_dir / "steps" / "step-2.log").write_text("log\n")
    return run_dir


def test_the_prompts_come_back_in_the_order_the_agent_got_them(tmp_path):
    prompts = run_prompts(_run_dir(tmp_path), "Add a drone on V.")

    assert prompts["continuation_prompt"] == "Add a drone on V."
    assert prompts["prompt"].startswith("# Step one")
    assert prompts["prompt_truncated"] is False
    assert [item["step"] for item in prompts["steps"]] == [2, 3, 10]
    assert prompts["steps"][2]["prompt"] == "step 10\n"


def test_a_run_with_no_prompt_on_disk_reads_as_empty(tmp_path):
    prompts = run_prompts(tmp_path / "never-started")

    assert prompts == {
        "continuation_prompt": "",
        "prompt": "",
        "prompt_truncated": False,
        "steps": [],
    }


def test_a_planted_link_is_not_followed(tmp_path):
    run_dir = _run_dir(tmp_path)
    secret = tmp_path / "secret.env"
    secret.write_text("API_KEY=do-not-show\n")
    (run_dir / "prompt.md").unlink()
    (run_dir / "prompt.md").symlink_to(secret)
    (run_dir / "steps" / "step-4-prompt.md").symlink_to(secret)

    prompts = run_prompts(run_dir)

    assert prompts["prompt"] == ""
    assert all("do-not-show" not in item["prompt"] for item in prompts["steps"])
    assert 4 not in [item["step"] for item in prompts["steps"]]


def test_a_runaway_prompt_is_cut_and_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(run_prompts_module, "PROMPT_READ_LIMIT", 8)
    run_dir = _run_dir(tmp_path)

    prompts = run_prompts_module.run_prompts(run_dir)

    assert prompts["prompt"] == "# Step o"
    assert prompts["prompt_truncated"] is True


def _endpoint(app, path: str):
    for route in app.router.routes:
        if getattr(route, "path", None) == path:
            return route.endpoint
    raise AssertionError(f"Route not found: {path}")


@pytest.fixture
def session():
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db:
        yield db


def test_the_endpoint_returns_the_instruction_the_operator_typed(
    tmp_path, monkeypatch, session
):
    from harness_lab_app import api as api_module

    config = RunConfig(
        case_id="chess3d-v1",
        prompt_variant="harness",
        continuation_prompt="Add a drone on V.",
    )
    session.add(config)
    session.commit()
    session.refresh(config)
    session.add(Run(run_id="chess3d-v1-K-108-C-001", run_config_id=config.id or 0))
    session.commit()
    _run_dir(tmp_path)
    app = create_app()

    class _Settings:
        data_runs_dir = tmp_path

    monkeypatch.setattr(api_module, "get_settings", lambda: _Settings())
    prompts = _endpoint(app, "/api/runs/{run_id}/prompts")(
        "chess3d-v1-K-108-C-001", session
    )

    assert prompts["continuation_prompt"] == "Add a drone on V."
    assert prompts["prompt"].startswith("# Step one")
    with pytest.raises(HTTPException) as missing:
        _endpoint(app, "/api/runs/{run_id}/prompts")("nope", session)
    assert missing.value.status_code == 404

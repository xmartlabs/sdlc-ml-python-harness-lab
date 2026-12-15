"""The library keeps runs out of the purges and exports them (ADR-0112)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine

from harness_lab_app import config, library_service, storage_service
from harness_lab_app.library_api import library_router
from harness_lab_app.library_service import LibraryError, LibraryService
from harness_lab_app.models import (
    Case,
    CaseType,
    Run,
    RunConfig,
    RunState,
    Validation,
)
from harness_lab_app.storage_service import StorageService


@pytest.fixture
def lab(monkeypatch, tmp_path: Path):
    root = tmp_path / "lab"
    root.mkdir()
    settings = config.Settings(repo_root=root, host_repo_root="/Users/dev/lab")
    for module in (library_service, storage_service):
        monkeypatch.setattr(module, "get_settings", lambda: settings)
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(
            Case(
                case_id="opencity3d-v1",
                name="opencity3d-v1",
                type=CaseType.single_prompt,
                prompt_variants={"default": "Build the city."},
                max_steps=5,
                metadata_json={"play_command": "godot --path /work"},
            )
        )
        session.commit()
        yield {"session": session, "root": root}


def _run(
    lab,
    run_id: str,
    model: str,
    *,
    parent: str | None = None,
    prompt: str = "",
    state: RunState = RunState.completed,
    workspace: bool = True,
) -> None:
    session = lab["session"]
    run_config = RunConfig(
        case_id="opencity3d-v1",
        prompt_variant="default",
        harness="codex",
        executor_model=model,
        continuation_prompt=prompt,
    )
    session.add(run_config)
    session.commit()
    session.refresh(run_config)
    session.add(
        Run(
            run_id=run_id,
            run_config_id=run_config.id,
            state=state,
            parent_run_id=parent,
        )
    )
    session.commit()
    if workspace:
        ws = lab["root"] / "data" / "runs" / run_id / "workspace"
        (ws / "scripts").mkdir(parents=True)
        (ws / "scripts" / "city.gd").write_text("extends Node3D\n")
        (ws / ".godot").mkdir()
        (ws / ".godot" / "cache.bin").write_bytes(b"x" * 64)
        (ws / ".local" / "share").mkdir(parents=True)
        (ws / ".local" / "share" / "godot.log").write_text("log\n")


def test_keeping_a_finished_run_titles_it_by_case_and_model(lab):
    _run(lab, "city-K-002", "gpt-6.2-sol")

    entry = LibraryService(lab["session"]).keep("city-K-002")

    assert entry.title == "opencity3d-v1 · gpt-6.2-sol"
    row = LibraryService(lab["session"]).entries()[0]
    assert row["run_id"] == "city-K-002"
    assert row["playable"] is True
    assert row["has_workspace"] is True


def test_keeping_again_updates_title_and_note_without_a_duplicate(lab):
    _run(lab, "city-K-002", "gpt-6.2-sol")
    service = LibraryService(lab["session"])
    service.keep("city-K-002")

    service.keep("city-K-002", title="Neon city", note="Best drift so far")

    rows = service.entries()
    assert len(rows) == 1
    assert (rows[0]["title"], rows[0]["note"]) == ("Neon city", "Best drift so far")


def test_a_running_run_or_one_without_workspace_cannot_be_kept(lab):
    _run(lab, "city-K-003", "gpt-6.2-sol", state=RunState.running)
    _run(lab, "city-K-004", "gpt-6.2-sol", workspace=False)
    service = LibraryService(lab["session"])

    with pytest.raises(LibraryError, match="running"):
        service.keep("city-K-003")
    with pytest.raises(LibraryError, match="no workspace"):
        service.keep("city-K-004")
    with pytest.raises(LookupError):
        service.keep("nope-K-001")


def test_the_chain_lists_the_continuations_oldest_first(lab):
    _run(lab, "city-K-002", "gpt-6.2-sol")
    _run(
        lab,
        "city-K-002-C-001",
        "gpt-6.3-astra",
        parent="city-K-002",
        prompt="Make it neon.",
    )

    chain = LibraryService(lab["session"]).chain("city-K-002-C-001")

    assert [(step["run_id"], step["model"]) for step in chain] == [
        ("city-K-002", "gpt-6.2-sol"),
        ("city-K-002-C-001", "gpt-6.3-astra"),
    ]
    assert chain[1]["prompt"] == "Make it neon."


def test_the_cover_prefers_a_hero_shot_over_before_pictures(lab):
    _run(lab, "city-K-002", "gpt-6.2-sol")
    shots = lab["root"] / "data" / "runs" / "city-K-002" / "workspace" / "shots"
    service = LibraryService(lab["session"])
    assert service.cover_path("city-K-002") is None

    shots.mkdir()
    (shots / "before.png").write_bytes(b"png")
    (shots / "01_night.png").write_bytes(b"png")

    assert service.cover_path("city-K-002") == shots / "01_night.png"


def test_export_copies_the_game_without_caches_and_writes_where_it_came_from(lab):
    _run(lab, "city-K-002", "gpt-6.2-sol")
    _run(
        lab,
        "city-K-002-C-001",
        "gpt-6.3-astra",
        parent="city-K-002",
        prompt="Make it neon.",
    )
    lab["session"].add(
        Validation(
            run_id="city-K-002-C-001", objective={"summary": "45/46 checks passed"}
        )
    )
    lab["session"].commit()
    service = LibraryService(lab["session"])
    with pytest.raises(LibraryError, match="keep it first"):
        service.export("city-K-002-C-001")
    service.keep("city-K-002-C-001", title="Neon city")

    result = service.export("city-K-002-C-001")

    target = lab["root"] / "data" / "exports" / "city-K-002-C-001"
    assert result["path"] == "/Users/dev/lab/data/exports/city-K-002-C-001"
    assert (target / "scripts" / "city.gd").is_file()
    assert not (target / ".godot").exists()
    assert not (target / ".local").exists()
    readme = (target / "README.md").read_text()
    assert "# Neon city" in readme
    assert "45/46 checks passed" in readme
    assert "godot --path ." in readme
    assert "Make it neon." in readme
    meta = json.loads((target / "lab-run.json").read_text())
    assert [step["run_id"] for step in meta["chain"]] == [
        "city-K-002",
        "city-K-002-C-001",
    ]


def test_the_workspace_purge_never_touches_a_kept_run(lab):
    _run(lab, "city-K-002", "gpt-6.2-sol")
    _run(lab, "city-K-005", "gpt-6.2-sol")
    LibraryService(lab["session"]).keep("city-K-002")

    result = StorageService(lab["session"]).purge("benchmark_workspaces", 0)

    runs = lab["root"] / "data" / "runs"
    assert result["runs"] == 1
    assert (runs / "city-K-002" / "workspace").is_dir()
    assert not (runs / "city-K-005" / "workspace").exists()


def test_the_router_serves_the_library():
    paths = {getattr(route, "path", None) for route in library_router.routes}
    assert {
        "/api/library",
        "/api/library/{run_id}",
        "/api/library/{run_id}/cover",
        "/api/library/{run_id}/export",
    } <= paths


def test_an_ad_hoc_run_cannot_be_kept(lab):
    # Its files follow the ad hoc retention, which never asks the library.
    _run(lab, "adhoc-shop-K-001", "gpt-6.2-sol")

    with pytest.raises(LibraryError, match="ad hoc"):
        LibraryService(lab["session"]).keep("adhoc-shop-K-001")


def test_a_second_export_never_replaces_the_first(lab):
    _run(lab, "city-K-002", "gpt-6.2-sol")
    service = LibraryService(lab["session"])
    service.keep("city-K-002")
    first = service.export("city-K-002")
    exports = lab["root"] / "data" / "exports"
    (exports / "city-K-002" / "my-commit.txt").write_text("work in progress\n")

    second = service.export("city-K-002")

    assert first["path"].endswith("/data/exports/city-K-002")
    assert second["path"] != first["path"]
    assert second["path"].startswith(first["path"] + "-")
    assert (exports / "city-K-002" / "my-commit.txt").is_file()
    # `folder` names the export on disk: "Open in terminal" opens exactly it.
    assert first["folder"] == "city-K-002"
    assert second["path"].endswith("/" + second["folder"])
    assert (exports / second["folder"] / "scripts" / "city.gd").is_file()


@pytest.mark.parametrize("mode", ["resume", "scratch", "continue"])
def test_a_kept_run_is_not_retried_under_its_own_id(lab, mode):
    from harness_lab_app.run_service import RunRetryError, RunService

    _run(lab, "city-K-006", "gpt-6.2-sol", state=RunState.failed)
    LibraryService(lab["session"]).keep("city-K-006")

    with pytest.raises(RunRetryError, match="kept in the library"):
        RunService(lab["session"]).retry_run("city-K-006", mode)

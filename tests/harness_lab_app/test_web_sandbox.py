"""A game built for the browser is played from the `web` sandbox (ADR-0117)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from sqlmodel import Session, SQLModel, create_engine
from sqlmodel.pool import StaticPool

from harness_lab_app import config, library_service, tasks
from harness_lab_app.api import _bound_keys, _safe_play_web
from harness_lab_app.case_profile import (
    PROFILE_KEYS,
    CaseProfileError,
    play_web_for,
    profile_from_task,
)
from harness_lab_app.case_service import CaseService
from harness_lab_app.library_service import LibraryService
from harness_lab_app.models import Case, CaseType, Run, RunConfig, RunState
from harness_lab_app.sandbox_service import VALID_KINDS

REPO_ROOT = Path(__file__).resolve().parents[2]
SHARED_SANDBOX = "harness-lab-sandbox:latest"


def _engine():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    return engine


# --- The profile key --------------------------------------------------------------


@pytest.mark.parametrize(
    "page",
    ["index.html", "dist/index.html", "web/build-2/game_v1.html", "a.b/index.html"],
)
def test_a_page_inside_the_workspace_is_accepted(page: str) -> None:
    assert play_web_for(SimpleNamespace(metadata_json={"play_web": page})) == page
    assert profile_from_task({"play_web": page}) == {"play_web": page}


@pytest.mark.parametrize(
    "page",
    [
        "/index.html",
        "../index.html",
        "dist/../../index.html",
        "./index.html",
        "dist\\index.html",
        "index.html?debug=1",
        "index.html#start",
        "index.htm",
        "main.js",
        "dist/",
        "my game/index.html",
        "http://evil.example/index.html",
        "//evil.example/index.html",
        "index.html\nother.html",
        "%2e%2e/index.html",
        ".hidden/index.html",
        "d/" * 100 + "index.html",
    ],
)
def test_anything_that_is_not_a_plain_page_path_is_refused(page: str) -> None:
    """The value ends up in a URL the operator's browser opens."""
    with pytest.raises(CaseProfileError, match="play_web"):
        play_web_for(SimpleNamespace(metadata_json={"play_web": page}))
    with pytest.raises(CaseProfileError, match="play_web"):
        profile_from_task({"play_web": page})


def test_a_case_without_a_web_game_has_no_page() -> None:
    assert play_web_for(SimpleNamespace(metadata_json={})) == ""
    assert play_web_for(SimpleNamespace(metadata_json={"play_web": "  "})) == ""
    assert "play_web" in PROFILE_KEYS


def test_a_case_declares_one_kind_of_game_not_both() -> None:
    with pytest.raises(CaseProfileError, match="not both"):
        profile_from_task(
            {"play_command": "godot --path /work", "play_web": "index.html"}
        )


def _task(tmp_path: Path, **keys: Any) -> Path:
    task = tmp_path / "task.yaml"
    task.write_text(
        yaml.safe_dump(
            {
                "task_id": "web-case",
                "validation_commands": ["cd {workspace} && test -f index.html"],
                **keys,
            }
        )
    )
    return task


def test_task_yaml_carries_the_page_into_the_case(tmp_path: Path) -> None:
    with Session(_engine()) as session:
        case = CaseService(session).import_task_yaml(
            _task(tmp_path, play_web="index.html")
        )
        assert case.metadata_json["play_web"] == "index.html"
        assert "play_command" not in case.metadata_json


def test_a_bad_page_fails_at_seed_time_with_the_reason(tmp_path: Path) -> None:
    with (
        Session(_engine()) as session,
        pytest.raises(CaseProfileError, match=r"relative path to an \.html page"),
    ):
        CaseService(session).import_task_yaml(_task(tmp_path, play_web="../x.html"))


# --- The sandbox kind -------------------------------------------------------------


def test_web_is_a_sandbox_kind() -> None:
    assert "web" in VALID_KINDS
    assert tasks._SANDBOX_PORTS["web"] == "8080/tcp"


class _Container:
    def __init__(self) -> None:
        self.ports = {
            "8080/tcp": [{"HostIp": "127.0.0.1", "HostPort": "49997"}],
            "6080/tcp": [{"HostPort": "49999"}],
            "7681/tcp": [{"HostPort": "49998"}],
        }

    def reload(self) -> None:
        pass


def _sandbox_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    workspace = tmp_path / "data" / "runs" / "r1" / "workspace"
    (workspace / "src").mkdir(parents=True)
    (workspace / "index.html").write_text("<!doctype html>")
    (workspace / "src" / "main.js").write_text("export {};")
    settings = SimpleNamespace(
        host_repo_root="/host/lab",
        repo_root=tmp_path,
        data_runs_dir=tmp_path / "data" / "runs",
        sandbox_image=SHARED_SANDBOX,
        sandbox_dir=lambda run_id, kind: tmp_path
        / "data"
        / "runs"
        / run_id
        / f"sandbox-{kind}",
    )
    monkeypatch.setattr(tasks, "get_settings", lambda: settings)
    calls: dict[str, Any] = {}

    def run(**kwargs: Any) -> _Container:
        calls.update(kwargs)
        return _Container()

    client = SimpleNamespace(
        containers=SimpleNamespace(
            run=run, get=lambda name: (_ for _ in ()).throw(RuntimeError(name))
        )
    )
    return client, calls, workspace


def test_web_serves_the_workspace_copy_and_opens_the_case_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, calls, _workspace = _sandbox_env(tmp_path, monkeypatch)
    name, port, url = tasks._launch_sandbox(
        client, "r1", "web", ("", "", "dist/index.html")
    )
    assert name == "harness-sandbox-web-r1"
    assert calls["image"] == SHARED_SANDBOX
    assert calls["environment"] == {"MODE": "web"}
    assert port == 49997
    assert url == "http://localhost:49997/dist/index.html"
    copy = tmp_path / "data" / "runs" / "r1" / "sandbox-web"
    assert (copy / "src" / "main.js").read_text() == "export {};"


def test_the_web_container_gets_nothing_it_does_not_need(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It serves a model's files to a browser: read-only, no capabilities, loopback."""
    client, calls, _workspace = _sandbox_env(tmp_path, monkeypatch)
    tasks._launch_sandbox(client, "r1", "web", ("", "", "index.html"))
    assert calls["volumes"] == {
        "/host/lab/data/runs/r1/sandbox-web": {"bind": "/work", "mode": "ro"}
    }
    assert calls["ports"] == {"8080/tcp": ("127.0.0.1", None)}
    assert calls["read_only"] is True
    assert calls["cap_drop"] == ["ALL"]
    assert calls["security_opt"] == ["no-new-privileges"]
    assert calls["mem_limit"] == "256m"
    assert 0 < calls["pids_limit"] <= 256
    assert "PLAY_COMMAND" not in calls["environment"]
    assert "privileged" not in calls
    assert "network_mode" not in calls


def test_the_other_kinds_keep_their_options(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A web case's terminal and desktop are the ordinary writable sandboxes."""
    for kind, port_key in (("terminal", "7681/tcp"), ("desktop", "6080/tcp")):
        client, calls, _workspace = _sandbox_env(tmp_path / kind, monkeypatch)
        tasks._launch_sandbox(client, "r1", kind, ("", "", "index.html"))
        assert calls["environment"] == {"MODE": kind}
        assert calls["ports"] == {port_key: None}
        assert next(iter(calls["volumes"].values())) == {"bind": "/work", "mode": "rw"}
        for option in ("read_only", "cap_drop", "security_opt", "mem_limit"):
            assert option not in calls, (kind, option)


def test_web_without_a_page_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, calls, _workspace = _sandbox_env(tmp_path, monkeypatch)
    with pytest.raises(RuntimeError, match="no play_web"):
        tasks._launch_sandbox(client, "r1", "web", ("", "godot --path /work"))
    assert calls == {}


def test_a_link_in_the_workspace_is_not_followed_into_the_web_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A page could read what a followed link copied in; the link stays a link."""
    client, _calls, workspace = _sandbox_env(tmp_path, monkeypatch)
    secret = tmp_path / "worker-secret.txt"
    secret.write_text("token")
    (workspace / "leak.txt").symlink_to(secret)
    tasks._launch_sandbox(client, "r1", "web", ("", "", "index.html"))
    copied = tmp_path / "data" / "runs" / "r1" / "sandbox-web" / "leak.txt"
    assert copied.is_symlink()


def test_the_sandbox_profile_reads_the_page_from_the_case(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = _engine()
    with Session(engine) as session:
        session.add(
            Case(
                case_id="web-case",
                name="web-case",
                type=CaseType.build_from_scratch,
                metadata_json={"play_web": "index.html"},
            )
        )
        run_config = RunConfig(case_id="web-case", prompt_variant="default")
        session.add(run_config)
        session.commit()
        session.refresh(run_config)
        session.add(Run(run_id="web-run", run_config_id=run_config.id))
        session.commit()
    monkeypatch.setattr(tasks, "engine", engine)
    profile = tasks._sandbox_profile("web-run")
    assert profile == ("", "", "index.html", "")
    assert profile.play_web == "index.html"
    assert tasks._sandbox_profile("no-such-run") == ("", "", "", "")


def test_the_entrypoint_serves_the_workspace_in_web_mode() -> None:
    script_path = REPO_ROOT / "scripts" / "sandbox_entrypoint.sh"
    script = script_path.read_text()
    assert 'if [ "$MODE" = "web" ]; then' in script
    assert (
        "exec python3 /usr/local/bin/web-play-server "
        "--root /work --host 0.0.0.0 --port 8080"
    ) in script
    assert subprocess.run(["bash", "-n", str(script_path)]).returncode == 0
    dockerfile = (REPO_ROOT / "Dockerfile.sandbox").read_text()
    assert (
        "COPY scripts/web_play_server.py /usr/local/bin/web-play-server" in dockerfile
    )


# --- What the run page and the library read ---------------------------------------


def test_the_run_context_page_is_empty_when_absent_or_malformed() -> None:
    assert _safe_play_web(None) == ""
    assert _safe_play_web(SimpleNamespace(metadata_json={})) == ""
    assert _safe_play_web(SimpleNamespace(metadata_json={"play_web": "/x.html"})) == ""
    case = SimpleNamespace(metadata_json={"play_web": "index.html"})
    assert _safe_play_web(case) == "index.html"


def test_a_web_game_shows_the_keys_its_grader_harvested(tmp_path: Path) -> None:
    grade = tmp_path / "workspace" / ".lab-grade"
    grade.mkdir(parents=True)
    (grade / "logic.json").write_text(
        json.dumps({"action_keys": {"move_forward": ["KeyW", "ArrowUp"], "horn": []}})
    )
    assert _bound_keys(tmp_path) == {
        "move_forward": ["KeyW", "ArrowUp"],
        "horn": [],
    }


@pytest.mark.parametrize(
    ("metadata", "playable"),
    [
        ({"play_web": "index.html"}, True),
        ({"play_command": "godot --path /work"}, True),
        ({}, False),
        ({"play_web": "../index.html"}, False),
    ],
)
def test_a_library_run_is_playable_with_either_kind_of_game(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    metadata: dict[str, str],
    playable: bool,
) -> None:
    settings = config.Settings(repo_root=tmp_path, host_repo_root="/Users/dev/lab")
    monkeypatch.setattr(library_service, "get_settings", lambda: settings)
    (settings.data_runs_dir / "kept-run" / "workspace").mkdir(parents=True)
    with Session(_engine()) as session:
        session.add(
            Case(
                case_id="some-case",
                name="some-case",
                type=CaseType.single_prompt,
                prompt_variants={"default": "Build it."},
                metadata_json=metadata,
            )
        )
        run_config = RunConfig(case_id="some-case", prompt_variant="default")
        session.add(run_config)
        session.commit()
        session.refresh(run_config)
        session.add(
            Run(
                run_id="kept-run",
                run_config_id=run_config.id,
                state=RunState.completed,
            )
        )
        session.commit()
        service = LibraryService(session)
        service.keep("kept-run")
        assert service.entries()[0]["playable"] is playable

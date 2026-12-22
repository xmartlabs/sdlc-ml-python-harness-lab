from __future__ import annotations

from types import SimpleNamespace

from sqlmodel import Session, SQLModel, create_engine

from harness_lab_app.activity_api import activity_router
from harness_lab_app.activity_service import active_now
from harness_lab_app.models import Run, RunConfig, RunState
from harness_lab_app.sandbox_service import SandboxService


def _session() -> Session:
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    return Session(engine)


def _run(session: Session, run_id: str, state: RunState, case_id: str) -> None:
    config = RunConfig(
        case_id=case_id,
        prompt_variant="default",
        harness="opencode",
        executor_model="gateway/haiku",
    )
    session.add(config)
    session.commit()
    session.refresh(config)
    session.add(
        Run(run_id=run_id, run_config_id=config.id, state=state, lane="runs-3d")
    )
    session.commit()


def test_lists_queued_and_running_runs_but_not_finished_ones():
    with _session() as session:
        _run(session, "tetris-v2-K-001", RunState.pending, "tetris-v2")
        _run(session, "chess3d-v1-K-002", RunState.running, "chess3d-v1")
        _run(session, "chess3d-v1-K-003", RunState.completed, "chess3d-v1")
        _run(session, "chess3d-v1-K-004", RunState.cancelled, "chess3d-v1")

        runs = active_now(session)["runs"]

    assert [row["run_id"] for row in runs] == ["tetris-v2-K-001", "chess3d-v1-K-002"]
    running = runs[1]
    assert running["state"] == "running"
    assert running["case_id"] == "chess3d-v1"
    assert running["model"] == "gateway/haiku"
    assert running["lane"] == "runs-3d"


def test_a_queued_run_carries_why_it_waits():
    wait = {"kind": "next", "lane": "runs", "ahead": 0, "blocker": None}
    with _session() as session:
        _run(session, "tetris-v2-K-001", RunState.pending, "tetris-v2")
        _run(session, "chess3d-v1-K-002", RunState.running, "chess3d-v1")

        runs = active_now(session, {"tetris-v2-K-001": wait})["runs"]

    assert [row["waiting"] for row in runs] == [wait, None]


def test_lists_sandboxes_starting_or_up_but_not_stopped_or_failed():
    with _session() as session:
        sandboxes = SandboxService(session)
        sandboxes.mark_running("chess3d-v1-K-017", "play", "c1", 40001, "http://x/")
        sandboxes.mark_starting("opencity3d-v1-K-002", "play")
        sandboxes.mark_stopped("tetris-v2-K-001", "terminal")
        sandboxes.mark_error("tetris-v2-K-002", "desktop", "boom")

        rows = active_now(session)["sandboxes"]

    assert {(row["run_id"], row["kind"], row["status"]) for row in rows} == {
        ("chess3d-v1-K-017", "play", "running"),
        ("opencity3d-v1-K-002", "play", "starting"),
    }


def test_nothing_running_gives_two_empty_lists():
    with _session() as session:
        assert active_now(session) == {"runs": [], "sandboxes": []}


def test_the_router_serves_it_at_api_activity():
    paths = {getattr(route, "path", None) for route in activity_router.routes}
    assert "/api/activity" in paths


LAB = "/Users/dev/lab"


class _Container:
    def __init__(self, name: str, status: str = "running", instance: str | None = LAB):
        self.name = name
        self.status = status
        self.labels = {} if instance is None else {"harness-lab.instance": instance}
        self.removed = False

    def remove(self, force: bool = False) -> None:
        self.removed = True


class _Docker:
    def __init__(self, *containers: _Container):
        self.containers = self
        self._items = list(containers)

    def list(self, all: bool = False, filters: dict | None = None):
        return list(self._items)


def test_reconcile_stops_rows_whose_container_is_gone_and_keeps_live_ones(
    tmp_path, monkeypatch
):
    from datetime import UTC, datetime, timedelta

    from harness_lab_app import tasks

    monkeypatch.setattr(
        tasks,
        "get_settings",
        lambda: SimpleNamespace(
            sandbox_dir=lambda run_id, _kind: tmp_path / run_id,
            host_repo_root=LAB,
            repo_root=tmp_path,
        ),
    )
    live = _Container("harness-sandbox-play-chess3d-v1-K-017")
    leaked = _Container("harness-sandbox-desktop-tetris-v2-K-001")
    exited = _Container("harness-sandbox-play-racing3d-v1-K-004", status="exited")
    client = _Docker(live, leaked, exited)
    now = datetime.now(UTC)
    with _session() as session:
        sandboxes = SandboxService(session)
        sandboxes.mark_running("chess3d-v1-K-017", "play", live.name, 1, "u")
        sandboxes.mark_running("tetris-v2-K-034", "desktop", "gone", 2, "u")
        sandboxes.mark_running("racing3d-v1-K-004", "play", exited.name, 3, "u")
        sandboxes.mark_starting("opencity3d-v1-K-002", "play")
        stale = sandboxes.mark_starting("opencity3d-v1-K-003", "play")
        stale.updated_at = now - timedelta(minutes=10)
        session.add(stale)
        session.commit()

        result = tasks.reconcile_sandbox_rows(client, session, now=now)
        still_up = {
            (row["run_id"], row["status"]) for row in active_now(session)["sandboxes"]
        }

    assert still_up == {
        ("chess3d-v1-K-017", "running"),
        ("opencity3d-v1-K-002", "starting"),
    }
    assert result == {"cleared": 3, "removed": 2}
    assert leaked.removed and exited.removed and not live.removed


def test_reconcile_never_removes_another_lab_copys_sandboxes(tmp_path, monkeypatch):
    from harness_lab_app import tasks

    monkeypatch.setattr(
        tasks,
        "get_settings",
        lambda: SimpleNamespace(
            sandbox_dir=lambda run_id, _kind: tmp_path / run_id,
            host_repo_root=LAB,
            repo_root=tmp_path,
        ),
    )
    other = _Container(
        "harness-sandbox-play-chess3d-v1-K-020", instance="/Users/dev/lab-b"
    )
    legacy = _Container("harness-sandbox-play-chess3d-v1-K-021", instance=None)
    mine = _Container("harness-sandbox-play-chess3d-v1-K-022")
    with _session() as session:
        sandboxes = SandboxService(session)
        sandboxes.mark_running("chess3d-v1-K-021", "play", legacy.name, 1, "u")

        result = tasks.reconcile_sandbox_rows(_Docker(other, legacy, mine), session)
        still_up = [row["run_id"] for row in active_now(session)["sandboxes"]]

    assert not other.removed and not legacy.removed and mine.removed
    # An unlabelled container still keeps its row alive.
    assert still_up == ["chess3d-v1-K-021"]
    assert result == {"cleared": 0, "removed": 1}

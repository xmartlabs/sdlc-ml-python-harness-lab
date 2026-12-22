from __future__ import annotations

import base64
import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlmodel import Session, SQLModel, create_engine

from harness_lab_app import run_waits
from harness_lab_app.models import Run, RunEvent, RunState
from harness_lab_app.run_progress import GRADING_STATE_FILE
from harness_lab_app.run_waits import (
    LaneSnapshot,
    LaneTask,
    explain_waits,
    pending_waits,
    read_active,
    read_queues,
)

NOW = datetime(2026, 12, 22, 15, 0, tzinfo=UTC)


@pytest.fixture
def session():
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as opened:
        yield opened


def _run(session: Session, run_id: str, state: RunState, **values) -> Run:
    run = Run(
        run_id=run_id,
        run_config_id=1,
        state=state,
        created_at=NOW - timedelta(hours=1),
        **values,
    )
    session.add(run)
    session.commit()
    session.refresh(run)
    return run


def _execute(run_id: str, lane: str = "runs") -> LaneTask:
    return LaneTask(lane, "execute_run", run_id)


def _message(task: str, *args: object) -> dict:
    return {
        "body": base64.b64encode(json.dumps([args, {}, {}]).encode()).decode(),
        "headers": {"task": f"harness_lab_app.tasks.{task}"},
    }


class FakeRedis:
    def __init__(self, lists: dict[str, list], unacked: list | None = None):
        self.lists = lists
        self.unacked = unacked or []

    def lrange(self, key: str, start: int, end: int) -> list[bytes]:
        return [json.dumps(item).encode() for item in self.lists.get(key, [])]

    def hvals(self, key: str) -> list[bytes]:
        return [json.dumps(item).encode() for item in self.unacked]


def test_reads_each_lane_next_to_run_first_and_skips_unreadable_messages():
    # kombu pushes on the left and pops on the right.
    client = FakeRedis(
        {
            "runs": [
                _message("execute_run", "K-005"),
                {"body": "not base64 json", "headers": {}},
                _message("audit_run", "K-003", None),
            ],
            "runs-parallel": [_message("execute_run", "K-009")],
        },
        unacked=[[_message("execute_run", "K-004"), "", "runs"]],
    )

    queued, reserved = read_queues(client)

    assert queued["runs"] == (LaneTask("runs", "audit_run", "K-003"), _execute("K-005"))
    assert queued["runs-parallel"] == (_execute("K-009", "runs-parallel"),)
    assert reserved == (_execute("K-004"),)


def test_reads_active_tasks_of_the_run_lanes_only():
    def task(name: str, lane: str, *args: object) -> dict:
        return {
            "name": f"harness_lab_app.tasks.{name}",
            "args": list(args),
            "delivery_info": {"routing_key": lane},
        }

    replies = {
        "runs@a": [task("execute_run", "runs", "K-003")],
        "interactive@b": [task("start_sandbox", "interactive", "K-001", "play")],
        "parallel@c": [],
    }

    assert read_active(replies) == (_execute("K-003"),)
    assert read_active(None) == ()


def test_a_finished_run_still_being_graded_is_what_the_next_one_waits_for(
    session, tmp_path
):
    # 2026-12-22: K-003 read as completed while its task graded for 23 minutes.
    ended = NOW - timedelta(minutes=18)
    _run(session, "K-003", RunState.completed, ended_at=ended)
    waiting = _run(session, "K-005", RunState.pending)
    (tmp_path / "K-003").mkdir()
    (tmp_path / "K-003" / GRADING_STATE_FILE).write_text('{"step": 4, "total": 5}')
    snapshot = LaneSnapshot(
        active=(_execute("K-003"),), queued={"runs": (_execute("K-005"),)}
    )

    wait = explain_waits(session, [waiting], snapshot, tmp_path, NOW)["K-005"]

    assert wait == {
        "kind": "busy",
        "lane": "runs",
        "ahead": 0,
        "blocker": {
            "task": "execute_run",
            "subject": "K-003",
            "phase": "grading",
            "step": 4,
            "total": 5,
            "since": ended,
        },
    }


def test_only_work_that_will_really_run_first_counts_as_ahead(session, tmp_path):
    _run(session, "K-001", RunState.running, started_at=NOW)
    _run(session, "K-002", RunState.cancelled)
    _run(session, "K-003", RunState.pending)
    waiting = _run(session, "K-004", RunState.pending)
    queue = (
        _execute("K-001"),  # redelivered while it runs
        _execute("K-002"),  # cancelled: skipped in milliseconds
        _execute("K-003"),
        LaneTask("runs", "audit_run", "K-000"),
        _execute("K-004"),
    )
    snapshot = LaneSnapshot(active=(_execute("K-001"),), queued={"runs": queue})

    wait = explain_waits(session, [waiting], snapshot, tmp_path, NOW)["K-004"]

    assert wait["ahead"] == 2
    assert wait["blocker"]["phase"] == "executing"


def test_a_lane_busy_with_something_that_is_not_a_run(session, tmp_path):
    waiting = _run(session, "K-004", RunState.pending)
    snapshot = LaneSnapshot(
        active=(LaneTask("runs", "audit_experiment", "exp-1"),),
        queued={"runs": (_execute("K-004"),)},
    )

    blocker = explain_waits(session, [waiting], snapshot, tmp_path, NOW)["K-004"][
        "blocker"
    ]

    assert (blocker["task"], blocker["subject"], blocker["phase"]) == (
        "audit_experiment",
        "exp-1",
        None,
    )


@pytest.mark.parametrize(
    ("served", "kind"),
    [
        (frozenset({"runs"}), "next"),
        (frozenset({"interactive"}), "no_worker"),
        (None, "next"),
    ],
)
def test_an_idle_lane_starts_it_next_unless_nobody_listens(
    session, tmp_path, served, kind
):
    waiting = _run(session, "K-004", RunState.pending)
    snapshot = LaneSnapshot(queued={"runs": (_execute("K-004"),)}, served=served)

    assert (
        explain_waits(session, [waiting], snapshot, tmp_path, NOW)["K-004"]["kind"]
        == kind
    )


def test_a_run_a_worker_holds_waits_for_the_other_lane(session, tmp_path):
    _run(session, "K-001", RunState.running, started_at=NOW)
    waiting = _run(session, "K-004", RunState.pending)
    snapshot = LaneSnapshot(
        active=(_execute("K-001", "runs-parallel"), _execute("K-004"))
    )

    wait = explain_waits(session, [waiting], snapshot, tmp_path, NOW)["K-004"]

    assert wait["kind"] == "shared_tree"
    assert wait["blocker"]["subject"] == "K-001"


def test_a_run_on_no_lane_is_said_only_once_it_has_been_quiet(session, tmp_path):
    lost = _run(session, "K-004", RunState.pending)
    fresh = _run(session, "K-005", RunState.pending)
    # Created an hour ago but retried just now: its message may be on its way.
    session.add(RunEvent(run_id="K-005", message="Run retried", created_at=NOW))
    session.commit()

    waits = explain_waits(session, [lost, fresh], LaneSnapshot(), tmp_path, NOW)

    assert waits["K-004"]["kind"] == "not_queued"
    assert "K-005" not in waits


def test_the_broker_is_asked_only_when_a_run_is_pending(session, monkeypatch):
    asked: list[bool] = []
    monkeypatch.setattr(run_waits, "lane_snapshot", lambda: asked.append(True))
    _run(session, "K-001", RunState.running)

    assert pending_waits(session) == {}
    assert asked == []

    _run(session, "K-002", RunState.pending)
    # No answer from the broker gives no reason, never an error.
    assert pending_waits(session, "K-002") == {}
    assert asked == [True]


def test_an_unreachable_broker_gives_no_snapshot(monkeypatch):
    class Settings:
        redis_url = "redis://127.0.0.1:1/0"

    monkeypatch.setattr(run_waits, "get_settings", Settings)
    monkeypatch.setattr(run_waits, "_cache", None)

    assert run_waits.lane_snapshot() is None


def test_a_run_behind_a_paused_one_says_so(session, tmp_path):
    paused = _run(
        session,
        "a",
        RunState.running,
        started_at=NOW - timedelta(minutes=50),
        paused_at=NOW - timedelta(minutes=5),
    )
    waiting = _run(session, "b", RunState.pending)
    snapshot = LaneSnapshot(active=(_execute("a"),), queued={"runs": (_execute("b"),)})
    blocker = explain_waits(session, [waiting], snapshot, tmp_path, NOW)["b"]["blocker"]
    assert blocker["phase"] == "paused"
    assert blocker["since"] == NOW - timedelta(minutes=5)
    assert paused.state == RunState.running

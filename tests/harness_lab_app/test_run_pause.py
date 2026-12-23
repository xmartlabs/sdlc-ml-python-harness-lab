"""Pausing a run and continuing it where it was (ADR-0122)."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from sqlmodel import Session, SQLModel, create_engine, select
from sqlmodel.pool import StaticPool

from harness_lab_app import tasks
from harness_lab_app.models import Run, RunEvent, RunState
from harness_lab_app.phase_watch import PhaseWatch
from harness_lab_app.run_pause import (
    PAUSES_FILE,
    PauseControl,
    read_pauses,
    stopped_seconds,
)
from harness_lab_app.run_progress import SLOW_STATE_FILE, read_progress
from harness_lab_app.run_service import RunPauseError, RunService

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine


@pytest.fixture
def session() -> Iterator[Session]:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with _with_a_run(engine) as opened:
        yield opened


@pytest.fixture
def two_sessions(tmp_path: Path) -> Iterator[tuple[Session, Session]]:
    """The API's session and the worker's, on a connection each.

    Two threads over the one in-memory connection above write into each other's
    transactions, which the lab never does: the API and the worker are two
    processes on one file. The test then failed now and then with a
    StaleDataError that no run could have.
    """
    engine = create_engine(
        f"sqlite:///{tmp_path / 'lab.db'}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    with _with_a_run(engine) as person, Session(engine) as worker:
        yield person, worker


@contextmanager
def _with_a_run(engine: Engine) -> Iterator[Session]:
    SQLModel.metadata.create_all(engine)
    with Session(engine) as opened:
        opened.add(Run(run_id="r", run_config_id=1, state=RunState.running))
        opened.commit()
        yield opened


def _run(session: Session) -> Run:
    session.expire_all()
    return session.exec(select(Run).where(Run.run_id == "r")).one()


def _said(session: Session) -> str:
    return "\n".join(event.message for event in session.exec(select(RunEvent)))


class Container:
    """A run container that can be frozen, and records what was asked of it."""

    def __init__(self, broken: bool = False) -> None:
        self.calls: list[str] = []
        self.broken = broken
        self.over = threading.Event()

    def pause(self) -> None:
        if self.broken:
            raise RuntimeError("docker is not answering")
        self.calls.append("pause")

    def unpause(self) -> None:
        self.calls.append("unpause")

    def stop(self) -> None:
        self.calls.append("stop")
        self.over.set()

    def wait(self) -> int:
        return 0

    def iter_lines(self) -> Iterator[tuple[str, str]]:
        yield "info", "  --- Step 1/2 ---"
        # A tool call: from here on, silence is charged to the agent.
        yield "info", "→ Bash(python tests/drive.py)"
        self.over.wait(10)


def _control(session: Session, tmp_path: Path, box: Container, holds: list[bool]):
    return PauseControl(
        session, "r", tmp_path, box, now=1000.0, mono=10.0, hold=holds.append
    )


def test_a_pause_freezes_the_container_and_continuing_gives_the_time_back(
    session: Session, tmp_path: Path
) -> None:
    box, holds = Container(), []
    control = _control(session, tmp_path, box, holds)
    RunService(session).pause_run("r")

    assert control.tick(1001.0, 11.0) == 0
    assert box.calls == ["pause"] and control.paused
    assert _run(session).paused_at is not None
    assert _run(session).state == RunState.running
    # The lid was closed for most of it: the monotonic clock barely moved.
    assert control.tick(4600.0, 20.0) == 0

    RunService(session).unpause_run("r")
    assert control.tick(4601.0, 21.0) == 3600.0
    run = _run(session)
    assert box.calls == ["pause", "unpause"] and not control.paused
    assert run.paused_at is None and run.paused_seconds == 3600
    assert holds == [True, False]
    assert read_pauses(tmp_path) == [
        {
            "kind": "pause",
            "from": 1001.0,
            "to": 4601.0,
            "mono_from": 11.0,
            "mono_to": 21.0,
        }
    ]


def test_the_lease_is_held_before_the_container_freezes(
    session: Session, tmp_path: Path
) -> None:
    """Whoever pauses may close the lid the moment it says paused."""
    box = Container()
    order: list[str] = []
    control = PauseControl(
        session,
        "r",
        tmp_path,
        box,
        now=0.0,
        mono=0.0,
        hold=lambda on: order.append(f"hold {on} after {box.calls}"),
    )
    RunService(session).pause_run("r")
    control.tick(1.0, 1.0)
    assert order == ["hold True after []"]


def test_a_pause_that_fails_leaves_the_run_going(
    session: Session, tmp_path: Path
) -> None:
    holds: list[bool] = []
    control = _control(session, tmp_path, Container(broken=True), holds)
    RunService(session).pause_run("r")
    assert control.tick(1001.0, 11.0) == 0
    run = _run(session)
    assert not control.paused and run.pause_requested is False
    assert run.paused_at is None and holds == [True, False]
    assert "Could not pause the run" in _said(session)


def test_a_host_that_slept_under_an_unpaused_run_moves_its_deadlines(
    session: Session, tmp_path: Path
) -> None:
    box = Container()
    control = _control(session, tmp_path, box, [])
    assert control.tick(1001.0, 11.0) == 0
    # A tick held up by a slow disk is not sleep: both clocks moved.
    assert control.tick(1101.0, 111.0) == 0
    assert control.tick(2902.0, 112.0) == pytest.approx(1800.0)
    assert box.calls == [] and _run(session).paused_seconds == 1800
    assert "The computer slept for 30 min" in _said(session)
    # The monotonic clock never counted it, so there is nothing to take off.
    assert stopped_seconds(read_pauses(tmp_path), 0, 999, monotonic=True) == 0


def test_only_a_paused_run_continues_and_only_a_running_one_pauses(
    session: Session,
) -> None:
    service = RunService(session)
    with pytest.raises(RunPauseError, match="is not paused"):
        service.unpause_run("r")
    service.pause_run("r")
    service.pause_run("r")  # a second click changes nothing
    assert _said(session).count("Pause requested") == 1
    service.unpause_run("r")
    service.cancel_run("r")
    with pytest.raises(RunPauseError, match="being cancelled"):
        service.pause_run("r")
    service.mark_cancelled("r", 0)
    with pytest.raises(RunPauseError, match="is cancelled"):
        service.pause_run("r")


def test_a_run_that_ends_is_not_left_paused(session: Session) -> None:
    service = RunService(session)
    service.pause_run("r")
    service.mark_finished("r", 0)
    assert _run(session).pause_requested is False


def _stream(session: Session, tmp_path: Path, box: Container, **options: Any):
    control = PauseControl(
        session,
        "r",
        tmp_path,
        box,
        now=tasks._wall_clock(),
        mono=tasks._monotonic(),
    )
    return tasks._stream_run(
        session, "r", box, pause=control, harness="claude", **options
    )


class Clock:
    """Real time, plus the leaps a test makes: on the wall, or on both clocks."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.slept = self.frozen = 0.0
        monkeypatch.setattr(
            tasks, "_wall_clock", lambda: time.time() + self.slept + self.frozen
        )
        monkeypatch.setattr(tasks, "_monotonic", lambda: time.monotonic() + self.frozen)


def _until(check: Any, seconds: float = 8.0) -> None:
    deadline = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < deadline, "it never happened"
        time.sleep(0.02)


@pytest.mark.parametrize("leap", ["slept", "frozen"])
def test_the_watchdog_does_not_cut_a_run_for_the_time_it_was_paused(
    two_sessions: tuple[Session, Session],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    leap: str,
) -> None:
    """K-005, 2026-12-22: 29 min frozen against a 10 min silence budget."""
    person, worker = two_sessions
    clock, box = Clock(monkeypatch), Container()
    outcome: list[Any] = []
    watchdog = threading.Thread(
        target=lambda: outcome.append(
            _stream(worker, tmp_path, box, timeout_seconds=7200, stall_seconds=600)
        )
    )
    watchdog.start()
    try:
        RunService(person).pause_run("r")
        _until(lambda: "pause" in box.calls)
        setattr(clock, leap, 5 * 3600.0)
        time.sleep(1.5)
        assert "stop" not in box.calls, "a paused run is judged by nobody"
        # What the watchdog wrote meanwhile is read again, as each request does.
        person.expire_all()
        RunService(person).unpause_run("r")
        _until(lambda: "unpause" in box.calls)
        time.sleep(1.5)
        assert "stop" not in box.calls, "nor for the pause once it goes on"
    finally:
        # The thread ends before its session closes, whatever failed above.
        box.over.set()
        watchdog.join(15)
    assert outcome[0].stop_reason is None


def test_a_laptop_closed_without_pausing_does_not_cut_the_run(
    session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock, box = Clock(monkeypatch), Container()
    outcome: list[Any] = []
    watchdog = threading.Thread(
        target=lambda: outcome.append(
            _stream(session, tmp_path, box, timeout_seconds=7200, stall_seconds=600)
        )
    )
    watchdog.start()
    time.sleep(1.2)
    clock.slept = 5 * 3600.0
    time.sleep(2.2)
    assert box.calls == []
    # Silence while awake is still the agent's.
    clock.frozen = 700.0
    watchdog.join(5)
    assert outcome[0].stop_reason == "stalled"


def test_cancelling_a_paused_run_thaws_it_first(
    session: Session, tmp_path: Path
) -> None:
    """A frozen process cannot act on the signal that asks it to end."""
    box = Container()
    service = RunService(session)
    service.pause_run("r")
    control = _control(session, tmp_path, box, [])
    control.tick(1001.0, 11.0)
    service.cancel_run("r")
    outcome = tasks._stream_run(session, "r", box, timeout_seconds=60, pause=control)
    assert outcome.stop_reason == "cancelled"
    assert box.calls == ["pause", "unpause", "stop"]
    assert _run(session).paused_at is None


def test_a_slow_phase_keeps_its_whole_time_to_be_answered(tmp_path: Path) -> None:
    watch = PhaseWatch(tmp_path, lambda _step: 100, grace_seconds=900)
    watch.tick(1, 0.0, 0, 150.0)
    assert (tmp_path / SLOW_STATE_FILE).is_file()
    watch.shift(3600.0)
    assert watch.tick(1, 3600.0, 0, 3600.0 + 200.0) is None
    assert watch.tick(1, 3600.0, 0, 3600.0 + 1100.0) == "slow_phase"


def test_a_paused_lease_is_refreshed_for_days(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[int] = []

    class Leases:
        def refresh(self, _run: str, _exclusive: bool, seconds: int) -> bool:
            asked.append(seconds)
            return True

    class Turns:
        def wait(self, _seconds: float) -> bool:
            return len(asked) >= 2

    paused = threading.Event()
    keep = (Leases(), "r", True, Turns(), threading.Event(), paused)
    tasks._keep_lease(*keep)  # type: ignore[arg-type]
    paused.set()
    asked_awake = list(asked)
    asked.clear()
    tasks._keep_lease(*keep)  # type: ignore[arg-type]
    assert set(asked_awake) == {tasks.LEASE_SECONDS}
    assert set(asked) == {tasks.PAUSED_LEASE_SECONDS}


def test_a_lapsed_lease_is_asked_back_before_the_run_is_cut() -> None:
    lost = threading.Event()

    class Leases:
        turns = 0

        def refresh(self, _run: str, _exclusive: bool, seconds: int) -> bool:
            self.turns += 1
            return False

        def reclaim(self, _run: str, _exclusive: bool) -> bool:
            return self.turns < 3

    leases = Leases()

    class Turns:
        def wait(self, _seconds: float) -> bool:
            return False

    tasks._keep_lease(leases, "r", True, Turns(), lost)  # type: ignore[arg-type]
    assert leases.turns == 3 and lost.is_set()


def test_progress_does_not_count_the_pause(tmp_path: Path) -> None:
    steps = tmp_path / "steps"
    steps.mkdir()
    (steps / "step-1.events.jsonl").write_text(
        json.dumps(
            {
                "_received_at": "2026-12-22T16:00:00Z",
                "type": "assistant",
                "message": {
                    "content": [
                        {"type": "tool_use", "id": "t", "name": "Bash", "input": {}}
                    ]
                },
            }
        )
        + "\n"
    )
    from datetime import datetime

    start = datetime.fromisoformat("2026-12-22T16:00:00+00:00").timestamp()
    pauses = [
        {"from": start + 60, "to": start + 660},
        {"from": start + 700, "to": None},
    ]
    (tmp_path / PAUSES_FILE).write_text(json.dumps({"pauses": pauses}))
    # Still paused, 1000 s after the step began: 100 s of work so far.
    progress = read_progress(tmp_path, now=start + 1000)
    assert progress["steps"][0]["seconds"] == 100.0
    assert progress["quiet_seconds"] == 100.0
    assert progress["waiting_on"]["seconds"] == 100.0


def test_a_damaged_pause_file_reads_as_no_pause(tmp_path: Path) -> None:
    (tmp_path / PAUSES_FILE).write_text("{")
    assert read_pauses(tmp_path) == []
    (tmp_path / PAUSES_FILE).write_text('{"pauses": [1, {"from": "x"}]}')
    assert stopped_seconds(read_pauses(tmp_path), 0, 10) == 0


def test_the_agents_reported_time_excludes_the_pause(tmp_path: Path) -> None:
    import sys

    sys.path.insert(0, str(Path(__file__).parents[2] / "scripts"))
    import bench_run

    steps = tmp_path / "steps"
    steps.mkdir()
    (steps / "step-1.events.jsonl").write_text(
        json.dumps({"type": "result", "duration_ms": 600_000, "num_turns": 1}) + "\n"
    )
    (steps / "step-1.meta.json").write_text(
        json.dumps({"step": 1, "seconds": 480.0, "paused_seconds": 120.0})
    )
    assert bench_run.collect_claude_usage(tmp_path)["time_minutes"] == 8.0

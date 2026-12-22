"""Why a queued run has not started yet.

``pending`` alone reads as a stuck run. On 2026-12-22 a run waited behind one
the UI already showed as completed: its agent had stopped, but the worker spent
another 23 minutes grading it, and nothing said so. The operator cancelled and
recreated the queued run several times, which could not help.

The database cannot answer this (the run being graded is not ``running``), so
the answer comes from the queue itself:

- Redis holds the messages of each run lane, in order;
- Celery says which task each worker is executing, grading included, because
  the grading happens inside the run's own task.

Read-only and best effort: a broker that does not answer gives no reason, never
an error, and the page falls back to plain ``pending``.
"""

from __future__ import annotations

import base64
import json
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from sqlmodel import col, select

from harness_lab_app.celery_app import RUN_QUEUES, celery_app
from harness_lab_app.config import get_settings
from harness_lab_app.models import Run, RunEvent, RunState
from harness_lab_app.run_progress import read_grading_state

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from sqlmodel import Session

EXECUTE_RUN = "execute_run"
# Celery's inspection always waits its whole timeout for late replies.
INSPECT_TIMEOUT_SECONDS = 1.0
# Pages poll every few seconds, and several may be open: one reading serves all.
SNAPSHOT_TTL_SECONDS = 4.0
# A run whose message is on no lane will never start. Only said once the run has
# been quiet this long, because its row is committed before its message is sent
# and the reading may be a few seconds older than both.
NOT_QUEUED_AFTER_SECONDS = 60


@dataclass(frozen=True)
class LaneTask:
    """One task on a lane: its short name and its first argument (a run id)."""

    lane: str
    task: str
    subject: str = ""


@dataclass(frozen=True)
class LaneSnapshot:
    """What every run lane was doing at one moment."""

    active: tuple[LaneTask, ...] = ()
    # Next to run first, per lane.
    queued: dict[str, tuple[LaneTask, ...]] = field(default_factory=dict)
    # Taken by a worker but not reported as executing yet.
    reserved: tuple[LaneTask, ...] = ()
    # Lanes with a live worker; None when it was not asked or nobody answered.
    served: frozenset[str] | None = None


def _short_name(task: Any) -> str:
    return str(task or "").rsplit(".", 1)[-1]


def _subject(args: Any) -> str:
    if isinstance(args, (list, tuple)) and args and isinstance(args[0], str):
        return args[0]
    return ""


def _parse_message(message: Any, lane: str) -> LaneTask | None:
    """A Celery message as kombu stores it in Redis; None when unreadable."""
    try:
        body = json.loads(base64.b64decode(message["body"]))
        return LaneTask(
            lane, _short_name(message["headers"]["task"]), _subject(body[0])
        )
    except (KeyError, IndexError, TypeError, ValueError):
        return None


def read_queues(
    client: Any,
) -> tuple[dict[str, tuple[LaneTask, ...]], tuple[LaneTask, ...]]:
    """The messages waiting on each run lane, and the ones a worker has taken."""
    queued: dict[str, tuple[LaneTask, ...]] = {}
    for lane in RUN_QUEUES:
        # kombu pushes on the left and pops on the right.
        raw = reversed(client.lrange(lane, 0, -1))
        parsed = (_parse_message(json.loads(item), lane) for item in raw)
        queued[lane] = tuple(task for task in parsed if task is not None)
    reserved: list[LaneTask] = []
    for item in client.hvals("unacked"):
        message, _exchange, lane = json.loads(item)
        task = _parse_message(message, str(lane))
        if task is not None:
            reserved.append(task)
    return queued, tuple(reserved)


def read_active(replies: Any) -> tuple[LaneTask, ...]:
    """The run-lane tasks in a Celery ``active`` inspection reply."""
    active: list[LaneTask] = []
    for tasks in (replies or {}).values():
        for task in tasks or []:
            lane = str((task.get("delivery_info") or {}).get("routing_key") or "")
            if lane in RUN_QUEUES:
                active.append(
                    LaneTask(
                        lane, _short_name(task.get("name")), _subject(task.get("args"))
                    )
                )
    return tuple(active)


def _read_snapshot() -> LaneSnapshot | None:
    import redis

    try:
        client = redis.Redis.from_url(
            get_settings().redis_url,
            socket_timeout=INSPECT_TIMEOUT_SECONDS,
            socket_connect_timeout=INSPECT_TIMEOUT_SECONDS,
        )
        # Queues first: a message only moves queue -> worker, so one that moves
        # between the two readings is seen twice rather than missed.
        queued, reserved = read_queues(client)
        inspector = celery_app.control.inspect(timeout=INSPECT_TIMEOUT_SECONDS)
        active = read_active(inspector.active())
        busy = {task.lane for task in active}
        served: frozenset[str] | None = None
        if any(tasks and lane not in busy for lane, tasks in queued.items()):
            # An idle lane with work on it: is anybody listening?
            replies = inspector.active_queues()
            served = frozenset(
                str(queue.get("name"))
                for queues in (replies or {}).values()
                for queue in queues or []
            )
        return LaneSnapshot(active, queued, reserved, served)
    except Exception:
        return None


_cache_lock = threading.Lock()
_cache: tuple[float, LaneSnapshot | None] | None = None


def lane_snapshot() -> LaneSnapshot | None:
    """The lanes right now, read at most once every few seconds."""
    global _cache
    with _cache_lock:
        if _cache is None or time.monotonic() - _cache[0] >= SNAPSHOT_TTL_SECONDS:
            snapshot = _read_snapshot()
            _cache = (time.monotonic(), snapshot)
        return _cache[1]


def _utc(value: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes; the lab stores UTC."""
    return value.replace(tzinfo=UTC) if value and value.tzinfo is None else value


def _blocker(session: Session, task: LaneTask, runs_dir: Path) -> dict[str, Any]:
    """The task in the way, and for a run whether it executes or is graded."""
    row: dict[str, Any] = {
        "task": task.task,
        "subject": task.subject,
        "phase": None,
        "step": None,
        "total": None,
        "since": None,
    }
    if task.task != EXECUTE_RUN:
        return row
    run = session.exec(select(Run).where(Run.run_id == task.subject)).first()
    if run is None:
        return row
    if run.state == RunState.running and run.paused_at is not None:
        row.update(phase="paused", since=_utc(run.paused_at))
    elif run.state == RunState.running:
        row.update(phase="executing", since=_utc(run.started_at))
    elif run.state == RunState.pending:
        row.update(phase="waiting")
    else:
        # The agent stopped, but its task still holds the lane.
        row.update(phase="grading", since=_utc(run.ended_at))
        row.update(read_grading_state(runs_dir / run.run_id))
    return row


def _quiet_seconds(session: Session, run: Run, now: datetime) -> float:
    last = session.exec(
        select(RunEvent.created_at)
        .where(RunEvent.run_id == run.run_id)
        .order_by(col(RunEvent.id).desc())
        .limit(1)
    ).first()
    reference = _utc(last or run.created_at)
    return (now - reference).total_seconds() if reference else 0.0


def _ahead(tasks: Iterable[LaneTask], run_id: str, pending: set[str]) -> int | None:
    """Tasks before the run's message, or None when it has none here.

    A run that is no longer pending (cancelled, or a redelivered message of one
    that finished) is skipped by the worker in milliseconds, so it is not ahead.
    """
    before: set[LaneTask] = set()
    for task in tasks:
        if task.task == EXECUTE_RUN:
            if task.subject == run_id:
                return len(before)
            if task.subject not in pending:
                continue
        before.add(task)
    return None


def explain_waits(
    session: Session,
    pending: list[Run],
    snapshot: LaneSnapshot,
    runs_dir: Path,
    now: datetime | None = None,
) -> dict[str, dict[str, Any]]:
    """Why each pending run waits, by run id.

    ``kind`` is one of ``busy`` (the lane is on another task), ``shared_tree``
    (a worker holds it until the skill catalog is free, ADR-0082),
    ``no_worker`` (nobody answers for its lane), ``next`` (about to start) and
    ``not_queued`` (on no lane, so it will not start by itself).
    """
    now = now or datetime.now(UTC)
    ids = set(
        session.exec(select(Run.run_id).where(Run.state == RunState.pending)).all()
    )
    waits: dict[str, dict[str, Any]] = {}
    for run in pending:
        run_id = run.run_id
        wait: dict[str, Any] = {"kind": "next", "lane": "", "ahead": 0, "blocker": None}
        held = next(
            (
                task
                for task in (*snapshot.active, *snapshot.reserved)
                if task.task == EXECUTE_RUN and task.subject == run_id
            ),
            None,
        )
        if held is not None:
            wait["lane"] = held.lane
            other = next((t for t in snapshot.active if t.lane != held.lane), None)
            if held in snapshot.active and other is not None:
                wait["kind"] = "shared_tree"
                wait["blocker"] = _blocker(session, other, runs_dir)
            waits[run_id] = wait
            continue
        for lane, tasks in snapshot.queued.items():
            ahead = _ahead(tasks, run_id, ids)
            if ahead is None:
                continue
            wait.update(lane=lane, ahead=ahead)
            blocker = next((t for t in snapshot.active if t.lane == lane), None)
            if blocker is not None:
                wait["kind"] = "busy"
                wait["blocker"] = _blocker(session, blocker, runs_dir)
            elif snapshot.served is not None and lane not in snapshot.served:
                wait["kind"] = "no_worker"
            break
        else:
            if _quiet_seconds(session, run, now) < NOT_QUEUED_AFTER_SECONDS:
                continue
            wait["kind"] = "not_queued"
        waits[run_id] = wait
    return waits


def pending_waits(session: Session, run_id: str = "") -> dict[str, dict[str, Any]]:
    """The reason of every pending run (or of one), empty when none is known.

    The broker is asked only when some run is actually pending.
    """
    statement = select(Run).where(Run.state == RunState.pending)
    if run_id:
        statement = statement.where(Run.run_id == run_id)
    pending = list(session.exec(statement))
    if not pending:
        return {}
    snapshot = lane_snapshot()
    if snapshot is None:
        return {}
    return explain_waits(session, pending, snapshot, get_settings().data_runs_dir)

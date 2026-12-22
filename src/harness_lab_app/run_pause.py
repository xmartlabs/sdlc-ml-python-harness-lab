"""Pausing a run, and the time that is not the run's (ADR-0122).

The lab runs on a laptop that gets closed and carried around. A pause freezes
the run's container where it is, in the middle of a step, and the worker keeps
the task: nothing is lost and the run keeps its place. Continuing thaws it.

Two things stop a run's clocks, and both are recorded in ``pauses.json``:

- a **pause** somebody asked for;
- the **host sleeping** under a run nobody paused. The run used to be cut on
  waking, for a silence that was the laptop's and not the agent's.

Each entry carries two clocks. ``from``/``to`` is wall time, which is what a
person waited. ``mono_from``/``mono_to`` is the kernel's monotonic clock, which
stands still while the host sleeps and is shared by every container: the runner
times its steps on it, so it subtracts only the part it actually counted.
"""

from __future__ import annotations

import contextlib
import json
from typing import TYPE_CHECKING, Any

from sqlmodel import select

from harness_lab_app.models import Run, RunEvent, utc_now

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from sqlmodel import Session

PAUSES_FILE = "pauses.json"
# The wall clock running this far ahead of the monotonic one between two looks
# is a host that slept, not a slow tick or a clock correction.
HOST_SLEEP_SECONDS = 30.0


def read_pauses(run_dir: Path) -> list[dict[str, Any]]:
    """The run's recorded pauses, oldest first; empty when it has none."""
    try:
        data = json.loads((run_dir / PAUSES_FILE).read_text())
    except (OSError, ValueError):
        return []
    rows = data.get("pauses") if isinstance(data, dict) else None
    return [row for row in rows or [] if isinstance(row, dict)]


def stopped_seconds(
    pauses: list[dict[str, Any]], start: float, end: float, *, monotonic: bool = False
) -> float:
    """How much of ``start``..``end`` the run spent stopped, on either clock.

    A pause still open counts up to ``end``.
    """
    first, last = ("mono_from", "mono_to") if monotonic else ("from", "to")
    total = 0.0
    for row in pauses:
        begun, over = row.get(first), row.get(last)
        if not isinstance(begun, int | float):
            continue
        over = over if isinstance(over, int | float) else end
        total += max(0.0, min(end, over) - max(start, begun))
    return total


class PauseLog:
    """Writes ``pauses.json``."""

    def __init__(self, run_dir: Path) -> None:
        self._path = run_dir / PAUSES_FILE
        self._rows = read_pauses(run_dir)

    def _write(self) -> None:
        # Best effort: a disk problem must not stop a run from being paused.
        with contextlib.suppress(OSError):
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"pauses": self._rows}, indent=1))
            tmp.replace(self._path)

    def start(self, now: float, mono: float) -> None:
        self._rows.append(
            {
                "kind": "pause",
                "from": now,
                "to": None,
                "mono_from": mono,
                "mono_to": None,
            }
        )
        self._write()

    def finish(self, now: float, mono: float) -> None:
        for row in self._rows:
            if row.get("to") is None:
                row.update({"to": now, "mono_to": mono})
        self._write()

    def slept(self, start: float, end: float, mono: float) -> None:
        self._rows.append(
            {
                "kind": "sleep",
                "from": start,
                "to": end,
                "mono_from": mono,
                "mono_to": mono,
            }
        )
        self._write()


def _minutes(seconds: float) -> str:
    total = max(0, round(seconds / 60))
    if total < 1:
        return f"{max(0, round(seconds))} s"
    hours, rest = divmod(total, 60)
    return f"{hours} h {rest} min" if hours else f"{rest} min"


class PauseControl:
    """Freezes and thaws one run, and tells its watchdog how far to move.

    ``tick`` is called by the watchdog about once a second and returns the
    seconds that were not the run's since the last call, by which every one of
    its deadlines moves. While ``paused`` the watchdog judges nothing.

    ``hold`` keeps (or stops keeping) the run's shared-tree lease through a
    pause: the host is expected to sleep, and a lease lapses in its sleep.
    """

    def __init__(
        self,
        session: Session,
        run_id: str,
        run_dir: Path,
        handle: Any,
        *,
        now: float,
        mono: float,
        hold: Callable[[bool], None] | None = None,
    ) -> None:
        self._session = session
        self._run_id = run_id
        self._handle = handle
        self._hold = hold or (lambda _paused: None)
        self._log = PauseLog(run_dir)
        self._now, self._mono = now, mono
        self._paused_since: float | None = None

    @property
    def paused(self) -> bool:
        return self._paused_since is not None

    def _run(self) -> Run | None:
        return self._session.exec(select(Run).where(Run.run_id == self._run_id)).first()

    def _say(self, message: str, level: str = "info") -> None:
        self._session.add(RunEvent(run_id=self._run_id, level=level, message=message))
        self._session.commit()

    def tick(self, now: float, mono: float, *, cancelled: bool = False) -> float:
        slept = (now - self._now) - (mono - self._mono)
        self._now, self._mono = now, mono
        run = self._run()
        if run is None:
            return 0.0
        wanted = bool(run.pause_requested) and not cancelled
        if self.paused:
            return 0.0 if wanted else self._thaw(run, now, mono, cancelled)
        moved = 0.0
        if slept >= HOST_SLEEP_SECONDS:
            moved = slept
            self._log.slept(now - slept, now, mono)
            run.paused_seconds = int(run.paused_seconds or 0) + round(slept)
            self._session.add(run)
            self._say(
                f"The computer slept for {_minutes(slept)}; that time does not "
                "count for this run."
            )
        if wanted:
            self._freeze(run, now, mono)
        return moved

    def _freeze(self, run: Run, now: float, mono: float) -> None:
        # The lease first: whoever paused may close the lid at once.
        self._hold(True)
        try:
            self._handle.pause()
        except Exception as exc:  # pausing must never cost the run
            self._hold(False)
            run.pause_requested = False
            self._session.add(run)
            self._say(f"Could not pause the run, so it goes on: {exc}", "warning")
            return
        self._paused_since = now
        self._log.start(now, mono)
        run.paused_at = utc_now()
        self._session.add(run)
        self._say(
            "Run paused: its container is frozen where it was, and it keeps its "
            "place until it is continued."
        )

    def _thaw(self, run: Run, now: float, mono: float, cancelled: bool) -> float:
        gap = now - (self._paused_since if self._paused_since is not None else now)
        self._paused_since = None
        # Written before the container moves, so the runner cannot time a step
        # against a pause that still reads as open.
        self._log.finish(now, mono)
        try:
            self._handle.unpause()
        except Exception as exc:
            # Gone, or thawed by hand. If it is gone its log has ended and the
            # watchdog finds out on its own.
            self._say(f"The container was not paused any more: {exc}", "warning")
        self._hold(False)
        self._clear(run)
        run.paused_seconds = int(run.paused_seconds or 0) + round(gap)
        self._session.add(run)
        self._say(
            f"Cancelled after {_minutes(gap)} paused."
            if cancelled
            else f"Run continued after {_minutes(gap)} paused."
        )
        return gap

    @staticmethod
    def _clear(run: Run) -> None:
        run.pause_requested = False
        run.paused_at = None

    def close(self, now: float, mono: float) -> None:
        """The run's output ended: nothing is left to pause."""
        run = self._run()
        if run is None:
            return
        if self.paused:
            self._log.finish(now, mono)
            self._hold(False)
            self._paused_since = None
        if run.pause_requested or run.paused_at is not None:
            self._clear(run)
            self._session.add(run)
            self._session.commit()

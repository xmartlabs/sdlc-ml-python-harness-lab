"""What the lab has running right now, for the System page's *Active now*.

Two lists:

- runs waiting in the queue (``pending``) or executing (``running``);
- sandbox containers (play, terminal, desktop) that are starting or up.

Read from the database only. The API holds no docker socket (ADR-0002), so a
row is what the lab believes is running. Stopping goes through the same worker
tasks as the run page's buttons, and those also clear a row whose container is
already gone.
"""

from __future__ import annotations

from typing import Any

from sqlmodel import Session, select

from harness_lab_app.models import Run, RunConfig, RunState
from harness_lab_app.sandbox_service import SandboxService

ACTIVE_RUN_STATES = (RunState.pending, RunState.running)


def _run_row(run: Run, config: RunConfig | None) -> dict[str, Any]:
    return {
        "run_id": run.run_id,
        "state": str(run.state),
        "case_id": config.case_id if config else "",
        "harness": config.harness if config else "",
        "model": (config.executor_model or "") if config else "",
        "lane": run.lane or "",
        "experiment_id": run.experiment_id,
        "cancel_requested": run.cancel_requested,
        "created_at": run.created_at,
        "started_at": run.started_at,
    }


def active_now(session: Session) -> dict[str, list[dict[str, Any]]]:
    """Runs in the queue or in flight, and sandboxes still up, oldest first."""
    runs = list(
        session.exec(
            select(Run)
            .where(Run.state.in_(ACTIVE_RUN_STATES))  # type: ignore[attr-defined]
            .order_by(Run.created_at)  # type: ignore[arg-type]
        )
    )
    config_ids = {run.run_config_id for run in runs}
    configs: dict[int | None, RunConfig] = {}
    if config_ids:
        configs = {
            config.id: config
            for config in session.exec(
                select(RunConfig).where(RunConfig.id.in_(config_ids))  # type: ignore[union-attr]
            )
        }
    sandboxes = sorted(
        SandboxService(session).list_active(), key=lambda item: item.created_at
    )
    return {
        "runs": [_run_row(run, configs.get(run.run_config_id)) for run in runs],
        "sandboxes": [
            {
                "run_id": sandbox.run_id,
                "kind": sandbox.kind,
                "status": sandbox.status,
                "url": sandbox.url,
                "container_name": sandbox.container_name,
                "created_at": sandbox.created_at,
                "updated_at": sandbox.updated_at,
            }
            for sandbox in sandboxes
        ],
    }

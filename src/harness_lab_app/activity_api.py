"""The System page's *Active now*: what the lab has running (activity_service).

Stopping needs no endpoint of its own: the page calls the run's cancel and the
sandbox's stop, the same ones the run page uses. ``/reconcile`` asks the worker
to match the sandbox rows to the containers docker really has.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session  # noqa: TC002 - FastAPI resolves Depends at runtime

from harness_lab_app.activity_service import active_now
from harness_lab_app.celery_app import enqueue_sandbox_reconcile
from harness_lab_app.db import get_session
from harness_lab_app.run_waits import pending_waits

activity_router = APIRouter()


@activity_router.get("/api/activity")
def activity(session: Session = Depends(get_session)):
    return active_now(session, pending_waits(session))


@activity_router.get("/api/runs/{run_id}/waiting")
def run_waiting(run_id: str, session: Session = Depends(get_session)):
    """Why this run is still pending; null when it is not, or nobody knows."""
    return {"waiting": pending_waits(session, run_id).get(run_id)}


@activity_router.post("/api/activity/reconcile", status_code=202)
def reconcile():
    try:
        enqueue_sandbox_reconcile()
    except Exception as exc:
        raise HTTPException(
            status_code=503, detail="The worker queue is unreachable."
        ) from exc
    return {"status": "queued"}

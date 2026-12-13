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

activity_router = APIRouter()


@activity_router.get("/api/activity")
def activity(session: Session = Depends(get_session)):
    return active_now(session)


@activity_router.post("/api/activity/reconcile", status_code=202)
def reconcile():
    try:
        enqueue_sandbox_reconcile()
    except Exception as exc:
        raise HTTPException(
            status_code=503, detail="The worker queue is unreachable."
        ) from exc
    return {"status": "queued"}

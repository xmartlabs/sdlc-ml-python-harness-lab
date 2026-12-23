"""The Share page's endpoint (share_report, ADR-0124)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlmodel import Session  # noqa: TC002 - FastAPI resolves Depends at runtime

from harness_lab_app.compare_audit_service import MAX_RUNS, MIN_RUNS, runs_finished
from harness_lab_app.db import get_session
from harness_lab_app.share_report import share_facts

share_router = APIRouter()


@share_router.get("/api/compare/share")
def get_share_facts(
    run_id: list[str] = Query(default=[]), session: Session = Depends(get_session)
):
    """The numbers of 2 to 4 finished runs, ready to be told."""
    if len(set(run_id)) != len(run_id) or not MIN_RUNS <= len(run_id) <= MAX_RUNS:
        raise HTTPException(
            status_code=400,
            detail=f"A comparison takes {MIN_RUNS} to {MAX_RUNS} different runs.",
        )
    try:
        finished, done, total = runs_finished(session, run_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if not finished:
        raise HTTPException(
            status_code=409,
            detail=f"{done} of {total} run(s) have finished; a comparison is shared "
            "once every run has a result.",
        )
    return share_facts(session, run_id)

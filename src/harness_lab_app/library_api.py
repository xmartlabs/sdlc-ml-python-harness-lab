"""The library's endpoints (library_service, ADR-0112)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlmodel import Session  # noqa: TC002 - FastAPI resolves Depends at runtime

from harness_lab_app import native_auth, terminal_helper
from harness_lab_app.db import get_session
from harness_lab_app.library_service import LibraryError, LibraryService

library_router = APIRouter()


class LibraryKeep(BaseModel):
    title: str | None = None
    note: str | None = None


def _http(exc: Exception) -> HTTPException:
    if isinstance(exc, LookupError):
        return HTTPException(status_code=404, detail=str(exc))
    return HTTPException(status_code=409, detail=str(exc))


@library_router.get("/api/terminal-helper")
def terminal_helper_address():
    """Where the host's terminal helper listens, and its token (ADR-0114).

    The page calls the helper itself, since only the helper runs on the host.
    The file lives in the credential store, mounted read-only here and never
    whole into a run's container.
    """
    info = terminal_helper.read_info(terminal_helper.info_path(native_auth.auth_root()))
    if info is None:
        raise HTTPException(
            status_code=404,
            detail="The terminal helper is not running. Start it with "
            "`make terminal-helper-start` on the computer that runs the lab.",
        )
    return {"url": info["url"], "token": info["token"]}


@library_router.get("/api/library")
def list_library(session: Session = Depends(get_session)):
    return LibraryService(session).entries()


@library_router.get("/api/library/{run_id}")
def get_library_entry(run_id: str, session: Session = Depends(get_session)):
    service = LibraryService(session)
    entry = service.get(run_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="Not in the library")
    return service.describe(entry)


@library_router.put("/api/library/{run_id}")
def keep_run(run_id: str, data: LibraryKeep, session: Session = Depends(get_session)):
    service = LibraryService(session)
    try:
        entry = service.keep(run_id, data.title, data.note)
    except (LookupError, LibraryError) as exc:
        raise _http(exc) from exc
    return service.describe(entry)


@library_router.delete("/api/library/{run_id}", status_code=204)
def remove_from_library(run_id: str, session: Session = Depends(get_session)):
    LibraryService(session).remove(run_id)


@library_router.get("/api/library/{run_id}/cover")
def library_cover(run_id: str, session: Session = Depends(get_session)):
    path = LibraryService(session).cover_path(run_id)
    if path is None:
        raise HTTPException(status_code=404, detail="No picture for this run")
    return FileResponse(path, media_type="image/png")


@library_router.post("/api/library/{run_id}/export")
def export_run(run_id: str, session: Session = Depends(get_session)):
    try:
        return LibraryService(session).export(run_id)
    except (LookupError, LibraryError) as exc:
        raise _http(exc) from exc

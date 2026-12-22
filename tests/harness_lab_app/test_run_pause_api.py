"""``POST /api/runs/{id}/pause`` and ``/unpause`` (ADR-0122)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine
from sqlmodel.pool import StaticPool

from harness_lab_app.api import create_app
from harness_lab_app.db import get_session
from harness_lab_app.models import Run, RunState


@pytest.fixture
def client() -> Iterator[TestClient]:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(Run(run_id="going", run_config_id=1, state=RunState.running))
        session.add(Run(run_id="queued", run_config_id=1, state=RunState.pending))
        session.commit()
    app = create_app()

    def override() -> Iterator[Session]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override
    yield TestClient(app)


def test_a_running_run_is_paused_and_then_let_go(client: TestClient) -> None:
    paused = client.post("/api/runs/going/pause")
    assert paused.status_code == 200 and paused.json()["pause_requested"] is True
    # The worker, not the API, says when it is really frozen.
    assert paused.json()["paused_at"] is None
    let_go = client.post("/api/runs/going/unpause")
    assert let_go.status_code == 200 and let_go.json()["pause_requested"] is False


def test_what_cannot_be_paused_or_continued_is_refused(client: TestClient) -> None:
    assert client.post("/api/runs/queued/pause").status_code == 409
    assert client.post("/api/runs/going/unpause").status_code == 409
    assert client.post("/api/runs/nobody/pause").status_code == 404
    assert client.post("/api/runs/nobody/unpause").status_code == 404

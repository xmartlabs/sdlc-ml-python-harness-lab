"""Sharing a comparison (ADR-0124): its numbers, its words and its film page."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from harness_lab_app import share_capture, share_report, tasks
from harness_lab_app.models import Case, CaseType, Run, RunConfig, RunState, Validation
from harness_lab_app.share_api import get_share_facts
from harness_lab_app.share_capture import (
    SHARE_PAGE,
    SHARE_SCRIPT,
    ShareCaptureError,
    install_share_page,
    with_recorder,
)

REPO = Path(__file__).resolve().parents[2]
CASE = "city"


@pytest.fixture
def lab(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    settings = SimpleNamespace(
        repo_root=tmp_path, data_runs_dir=tmp_path / "data" / "runs"
    )
    monkeypatch.setattr(share_report, "get_settings", lambda: settings)
    return tmp_path


def _check(name: str, passed: bool = True, **extra: object) -> dict:
    return {"name": name, "passed": passed, "conclusive": True, **extra}


def _objective(passed: int, total: int, steps: list[int] | None = None) -> dict:
    checks = [_check("python grade.py harvest .")]
    checks += [_check(f"python grade.py check c{i}", i < passed) for i in range(total)]
    rows = [
        {"step": i + 1, "passed": value, "total": total}
        for i, value in enumerate(steps or [])
    ]
    return {"checks": checks, "per_step": {"steps": rows}}


def _run(session, run_id: str, objective: dict, cost: dict | None = None, **config):
    state = config.pop("state", RunState.completed)
    row = RunConfig(
        **{
            "case_id": CASE,
            "prompt_variant": "default",
            "harness": "claude",
            "executor_model": f"model-{run_id}",
            **config,
        }
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    session.add(Run(run_id=run_id, run_config_id=row.id or 0, state=state))
    session.add(
        Validation(
            run_id=run_id, objective=objective, cost=cost or {}, effort={"steps": 5}
        )
    )
    session.commit()


def _case(session, **metadata) -> None:
    session.add(
        Case(
            case_id=CASE,
            name="The city",
            type=CaseType.build_from_scratch,
            metadata_json=metadata,
        )
    )
    session.commit()


def _share_folder(root: Path, text: object | None = None, route: str = "") -> None:
    folder = root / "benchmarks" / CASE / "share"
    folder.mkdir(parents=True)
    if text is not None:
        (folder / "share.json").write_text(json.dumps(text))
    if route:
        (folder / "route.js").write_text(route)


# --- the numbers ---------------------------------------------------------------


def test_the_facts_are_the_runs_own_numbers(lab: Path, session) -> None:
    _case(session)
    cost = {"cost_usd": 13.27, "time_minutes": 99.3}
    _run(session, "a", _objective(43, 45, [22, 45, 43]), cost)
    _run(session, "b", _objective(45, 45, [45]), {"estimated_cost_usd": 2.0})
    facts = get_share_facts(["a", "b"], session)

    first, second = facts["runs"]
    assert (first["passed"], first["total"]) == (43, 45)
    assert (first["cost_usd"], first["cost_estimated"]) == (13.27, False)
    assert (first["minutes"], first["step_count"]) == (99.3, 5)
    assert [step["passed"] for step in first["steps"]] == [22, 45, 43]
    assert (second["cost_usd"], second["cost_estimated"]) == (2.0, True)
    assert second["minutes"] is None
    assert facts["case_name"] == "The city"
    assert facts["differed"] == ["executor_model"]


def test_only_what_judges_the_program_is_counted() -> None:
    """A harvest that worked gathered data; an inconclusive check found nothing."""
    objective = _objective(2, 3)
    objective["checks"].append(_check("slow", False, conclusive=False))
    assert share_report.count_checks(objective) == (2, 3)
    # One that failed is the reason the rest has no answers: it stays in sight.
    failed = {"checks": [_check("python grade.py harvest .", False)]}
    assert share_report.count_checks(failed) == (0, 1)
    assert share_report.count_checks({}) == (None, None)


def test_a_final_grade_that_contradicts_the_last_step_is_flagged(
    lab: Path, session
) -> None:
    """K-003: the Mac slept through the final grade, and a check that passes awake
    failed. The files were the same ones the last step was graded on."""
    _run(session, "slept", _objective(42, 45, [45, 43]))
    _run(session, "fine", _objective(43, 45, [45, 43]))
    flags = [
        r["final_disagrees"]
        for r in get_share_facts(["slept", "fine"], session)["runs"]
    ]
    assert flags == [True, False]


def test_everything_that_changed_besides_the_model_is_named(lab: Path, session) -> None:
    _run(session, "a", _objective(1, 1))
    _run(session, "b", _objective(1, 1), executor_effort="high", harness="opencode")
    differed = get_share_facts(["a", "b"], session)["differed"]
    assert set(differed) == {"harness", "executor_model", "executor_effort"}


def test_runs_of_two_cases_are_told_apart(lab: Path, session) -> None:
    _run(session, "a", _objective(1, 1))
    _run(session, "b", _objective(1, 1), case_id="other")
    facts = get_share_facts(["a", "b"], session)
    assert facts["same_case"] is False
    assert facts["recordable"] is False


@pytest.mark.parametrize(
    ("runs", "status"),
    [(["a"], 400), (["a", "a"], 400), (["a", "nope"], 404), (["a", "going"], 409)],
)
def test_a_comparison_that_cannot_be_shared_is_refused(
    lab: Path, session, runs: list[str], status: int
) -> None:
    _run(session, "a", _objective(1, 1))
    _run(session, "going", {}, state=RunState.running)
    with pytest.raises(HTTPException) as refused:
        get_share_facts(runs, session)
    assert refused.value.status_code == status


# --- the case's words ------------------------------------------------------------


def test_a_text_counts_only_in_both_languages(lab: Path) -> None:
    _share_folder(lab, {"title": {"en": "A", "es": "B"}, "request": {"en": "only"}})
    assert share_report.share_text(CASE) == {"title": {"en": "A", "es": "B"}}


@pytest.mark.parametrize("case_id", ["../secrets", "a/b", "", "..", "a..b"])
def test_a_case_id_never_leaves_the_benchmarks_folder(lab: Path, case_id: str) -> None:
    assert share_report.share_dir(case_id) is None
    assert share_report.share_text(case_id) == {}
    assert share_report.share_route(case_id) is None


def test_the_shipped_texts_are_complete() -> None:
    files = sorted(REPO.glob("benchmarks/*/share/share.json"))
    assert files
    for path in files:
        raw = json.loads(path.read_text(encoding="utf-8"))
        assert share_report.share_text(path.parts[-3]) == raw, path
        assert all("{names}" in title for title in raw["title"].values()), path


def test_a_game_can_be_filmed_when_its_case_has_a_page_and_a_route(
    lab: Path, session
) -> None:
    _case(session, play_web="index.html")
    _run(session, "a", _objective(1, 1))
    _run(session, "b", _objective(1, 1))
    assert get_share_facts(["a", "b"], session)["recordable"] is False
    _share_folder(lab, route="harnessLabShare(() => {})")
    assert get_share_facts(["a", "b"], session)["recordable"] is True


# --- the film page ---------------------------------------------------------------


@pytest.fixture
def copy(tmp_path: Path) -> Path:
    root = tmp_path / "copy"
    root.mkdir()
    (root / "index.html").write_text("<!doctype html><head><script src=game.js>")
    return root


@pytest.fixture
def route(tmp_path: Path) -> Path:
    path = tmp_path / "route.js"
    path.write_text("harnessLabShare(async () => {});")
    return path


@pytest.mark.parametrize(
    ("page", "expected"),
    [
        ("<!DOCTYPE html><html><head lang=x><script>", "<head lang=x>{}<script>"),
        ("<!doctype html><script>", "<!doctype html>{}<script>"),
        ("<html lang=en><body>", "<html lang=en>{}<body>"),
        ("<header>x</header>", "{}<header>"),
    ],
)
def test_the_recorder_loads_before_the_game(page: str, expected: str) -> None:
    """After the doctype, or the game would be laid out in quirks mode."""
    tag = f'<script src="{SHARE_SCRIPT}"></script>'
    assert expected.format(tag) in with_recorder(page)


def test_the_film_page_sits_beside_the_game(copy: Path, route: Path) -> None:
    (copy / "dist").mkdir()
    (copy / "dist" / "index.html").write_text("<head></head>")
    install_share_page(copy, "dist/index.html", route)
    script = (copy / "dist" / SHARE_SCRIPT).read_text()
    assert script.index("window.harnessLabShare =") < script.index("async () => {}")
    assert SHARE_SCRIPT in (copy / "dist" / SHARE_PAGE).read_text()
    assert (copy / "dist" / "index.html").read_text() == "<head></head>"


def test_a_planted_link_is_replaced_and_never_written_through(
    copy: Path, route: Path, tmp_path: Path
) -> None:
    """The copy keeps a model's links as links, and this runs in the worker."""
    theirs = tmp_path / "worker-file"
    theirs.write_text("untouched")
    for name in (SHARE_PAGE, SHARE_SCRIPT):
        (copy / name).symlink_to(theirs)
    install_share_page(copy, "index.html", route)
    assert theirs.read_text() == "untouched"
    assert not (copy / SHARE_PAGE).is_symlink()


def test_a_page_reached_through_a_link_is_not_read(
    copy: Path, route: Path, tmp_path: Path
) -> None:
    secret = tmp_path / "outside"
    secret.mkdir()
    (secret / "page.html").write_text("secret")
    (copy / "page.html").symlink_to(secret / "page.html")
    (copy / "folder").symlink_to(secret)
    for page in ("page.html", "folder/page.html", "missing.html"):
        with pytest.raises(ShareCaptureError):
            install_share_page(copy, page, route)
    assert [path.name for path in secret.iterdir()] == ["page.html"]


def test_only_a_case_with_a_route_gets_the_film_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: Path
) -> None:
    from tests.harness_lab_app.test_web_sandbox import _sandbox_env

    client, _calls, workspace = _sandbox_env(tmp_path, monkeypatch)
    copy = workspace.parent / "sandbox-web"
    tasks._launch_sandbox(client, "r1", "web", ("", "", "index.html"))
    assert not (copy / SHARE_PAGE).exists()
    tasks._launch_sandbox(client, "r1", "web", ("", "", "index.html", str(route)))
    assert (copy / SHARE_PAGE).is_file()
    assert not (workspace / SHARE_PAGE).exists()


def test_a_game_that_cannot_be_filmed_can_still_be_played(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.harness_lab_app.test_web_sandbox import _sandbox_env

    client, _calls, _workspace = _sandbox_env(tmp_path, monkeypatch)
    gone = str(tmp_path / "no-route.js")
    _, port, _ = tasks._launch_sandbox(
        client, "r1", "web", ("", "", "index.html", gone)
    )
    assert port == 49997


def test_the_recorder_ships_with_the_module() -> None:
    assert share_capture._RECORDER.is_file()

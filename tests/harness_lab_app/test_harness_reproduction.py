"""A proposal waits until its problem reproduces (ADR-0109)."""

from __future__ import annotations

import json
import urllib.error
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest

from harness_lab_app.harness_lifecycle import cli, reproduction
from harness_lab_app.harness_lifecycle.models import SuccessCriterion
from harness_lab_app.harness_lifecycle.outcomes import RunRecord

if TYPE_CHECKING:
    from pathlib import Path

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
STEPS = SuccessCriterion(metric="steps", operator="lte", value=4)


def _write_run(runs: Path, run_id: str, *, condition: str, case: str, **usage) -> None:
    run_dir = runs / run_id
    run_dir.mkdir(parents=True)
    (run_dir / "metadata.json").write_text(
        json.dumps(
            {
                "run_id": run_id,
                "condition_hash": condition,
                "case": case,
                "prompt_variant": "default",
                "harness": "opencode",
                "executor_model": "gateway/bonsai",
                "max_steps": 10,
                "skills_disabled": ["a", "b"],
                "skills_invoke": [],
                "skills_extra_hashes": {"extra-skill": "sha256:x"},
                "harness_source": "lab_root",
                "planner_model": None,
            }
        ),
        encoding="utf-8",
    )
    (run_dir / "usage.json").write_text(json.dumps(usage), encoding="utf-8")


def _record(run_id: str, **metrics: float) -> RunRecord:
    return RunRecord(run_id=run_id, case_id="c", arm="", passed=True, metrics=metrics)


def test_siblings_share_the_condition_and_the_case(tmp_path: Path) -> None:
    _write_run(tmp_path, "c-K-001", condition="h1", case="c")
    _write_run(tmp_path, "c-K-002", condition="h1", case="c")
    _write_run(tmp_path, "c-K-003", condition="h2", case="c")
    _write_run(tmp_path, "d-K-001", condition="h1", case="d")
    assert reproduction.sibling_run_ids(tmp_path, "c-K-001") == ["c-K-002"]


def test_a_run_shows_the_symptom_when_it_misses_a_criterion() -> None:
    assert reproduction.shows_symptom(_record("r", steps=9), [STEPS])
    assert not reproduction.shows_symptom(_record("r", steps=2), [STEPS])
    # A metric the run lacks says nothing either way.
    assert not reproduction.shows_symptom(_record("r"), [STEPS])


@pytest.mark.parametrize(
    ("steps", "reproduces"),
    [
        ([9, 8], True),
        ([9, 2], True),  # half is enough
        ([2, 2, 9], False),
        ([9], False),  # one sibling is not enough
    ],
)
def test_the_problem_reproduces_in_at_least_half_of_enough_siblings(
    steps: list[int], reproduces: bool
) -> None:
    siblings = [_record(f"r{i}", steps=s) for i, s in enumerate(steps)]
    record = reproduction.check([STEPS], siblings, condition_hash="h", checked_at=NOW)
    assert record.reproduces is reproduces
    assert record.runs == [f"r{i}" for i in range(len(steps))]


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

_DRAFT = {
    "title": "Stop once the checks pass",
    "observation": {
        "failure_mode": "Kept adding features after the checks passed.",
        "expected_behavior": "Stop once the stated checks pass.",
        "evidence_summary": "One run used every session.",
    },
    "affected_artifacts": [".github/skills/verify_changes.md"],
    "suggested_change": "Add a stop rule.",
    "suggested_cases": ["c-K-001"],
    "success_criteria": [{"metric": "steps", "operator": "lte", "value": 4}],
    "confidence": "medium",
    "problem_id": "new",
    "problem_name": "no stop rule",
}


@pytest.fixture
def lab(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict:
    runs = tmp_path / "data" / "runs"
    _write_run(runs, "c-K-001", condition="h1", case="c", steps=10)
    (runs / "c-K-001" / "audit.md").write_text("# Audit\n", encoding="utf-8")
    monkeypatch.setattr(cli, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(cli, "RUNS_DIR", runs)
    calls: list[str] = []

    def gateway(*_args: str) -> str:
        calls.append("llm")
        return json.dumps(_DRAFT)

    monkeypatch.setattr(cli.drafting, "load_gateway", lambda: gateway)
    monkeypatch.setattr(cli.drafting, "template_listing", lambda: [])
    api: dict = {}

    def fetch(url: str) -> dict:
        if url not in api:
            raise urllib.error.HTTPError(url, 404, "not found", None, None)  # type: ignore[arg-type]
        return api[url]

    monkeypatch.setattr(cli, "_fetch_json", fetch)
    return {"runs": runs, "api": api, "calls": calls, "root": tmp_path}


def _finished(lab: dict, run_id: str) -> None:
    lab["api"][f"http://localhost:8009/api/runs/{run_id}"] = {
        "run_id": run_id,
        "state": "completed",
        "score": 10,
        "interventions": 0,
    }


def _proposals(root: Path) -> list[Path]:
    return list((root / "data" / "harness-proposals").rglob("HEP-*.yaml"))


def test_a_single_run_is_refused_before_any_llm_call(lab: dict) -> None:
    rc = cli.main(["proposal", "--run", "c-K-001", "--api", "http://localhost:8009"])
    assert rc == cli.EXIT_PRECONDITION
    assert lab["calls"] == []
    assert _proposals(lab["root"]) == []


def test_a_problem_that_does_not_repeat_is_refused(lab: dict) -> None:
    for run_id in ("c-K-002", "c-K-003"):
        _write_run(lab["runs"], run_id, condition="h1", case="c", steps=2)
        _finished(lab, run_id)
    rc = cli.main(["proposal", "--run", "c-K-001", "--api", "http://localhost:8009"])
    assert rc == cli.EXIT_PRECONDITION
    assert _proposals(lab["root"]) == []


def test_force_writes_it_anyway_and_keeps_the_record(lab: dict) -> None:
    for run_id in ("c-K-002", "c-K-003"):
        _write_run(lab["runs"], run_id, condition="h1", case="c", steps=2)
        _finished(lab, run_id)
    rc = cli.main(
        ["proposal", "--run", "c-K-001", "--api", "http://localhost:8009", "--force"]
    )
    assert rc == cli.EXIT_OK
    proposal = cli.proposals.load_all_proposals(lab["root"])[0]
    assert proposal.reproduction is not None
    assert proposal.reproduction.reproduces is False


def test_a_repeating_problem_is_written_with_its_reproduction(lab: dict) -> None:
    _write_run(lab["runs"], "c-K-002", condition="h1", case="c", steps=9)
    _write_run(lab["runs"], "c-K-003", condition="h1", case="c", steps=2)
    _write_run(lab["runs"], "c-K-004", condition="h1", case="c", steps=8)
    for run_id in ("c-K-002", "c-K-003"):
        _finished(lab, run_id)
    lab["api"]["http://localhost:8009/api/runs/c-K-004"] = {
        "run_id": "c-K-004",
        "state": "running",
    }
    rc = cli.main(["proposal", "--run", "c-K-001", "--api", "http://localhost:8009"])
    assert rc == cli.EXIT_OK
    proposal = cli.proposals.load_all_proposals(lab["root"])[0]
    record = proposal.reproduction
    assert record is not None and record.reproduces
    assert record.runs == ["c-K-002", "c-K-003"]  # the running one is not counted
    assert record.symptom_runs == ["c-K-002"]
    assert record.condition_hash == "h1"
    assert proposal.validation.suggested_cases == ["c"]  # run id cut to its case


def test_reproduce_queues_runs_under_the_same_condition(lab: dict) -> None:
    posted: list[tuple[str, dict]] = []

    def post(url: str, payload: dict) -> dict:
        posted.append((url, payload))
        return {"run_id": f"c-K-00{len(posted) + 4}"}

    args = cli.parse_args(
        [
            "reproduce",
            "--run",
            "c-K-001",
            "--reps",
            "2",
            "--api",
            "http://localhost:8009",
        ]
    )
    assert cli.cmd_reproduce(args, post=post) == cli.EXIT_OK
    assert len(posted) == 2
    url, payload = posted[0]
    assert url == "http://localhost:8009/api/runs"
    assert payload["config"] == {
        "case_id": "c",
        "score_mode": "manual",
        "prompt_variant": "default",
        "harness": "opencode",
        "executor_model": "gateway/bonsai",
        "max_steps": 10,
        "skills_disabled": ["a", "b"],
        "harness_source": "lab_root",
        "skills_extra": ["extra-skill"],
    }


def test_siblings_still_running_mean_wait_before_any_llm_call(lab: dict) -> None:
    """Review fix: running siblings have metadata but measured nothing yet."""
    for run_id in ("c-K-002", "c-K-003"):
        _write_run(lab["runs"], run_id, condition="h1", case="c", steps=9)
        lab["api"][f"http://localhost:8009/api/runs/{run_id}"] = {
            "run_id": run_id,
            "state": "running",
        }
    rc = cli.main(["proposal", "--run", "c-K-001", "--api", "http://localhost:8009"])
    assert rc == cli.EXIT_PRECONDITION
    assert lab["calls"] == []
    assert _proposals(lab["root"]) == []


def test_a_sibling_the_lab_does_not_know_is_skipped(lab: dict) -> None:
    """Review fix: a run folder with no database row is unmeasured, not an abort."""
    for run_id in ("c-K-002", "c-K-003"):
        _write_run(lab["runs"], run_id, condition="h1", case="c", steps=9)
        _finished(lab, run_id)
    _write_run(lab["runs"], "c-K-004", condition="h1", case="c", steps=9)  # no row
    rc = cli.main(["proposal", "--run", "c-K-001", "--api", "http://localhost:8009"])
    assert rc == cli.EXIT_OK
    record = cli.proposals.load_all_proposals(lab["root"])[0].reproduction
    assert record is not None and record.runs == ["c-K-002", "c-K-003"]


def test_reproduce_pins_the_target_to_the_evidence_commit() -> None:
    """Review fix: the target is in the condition hash as repository and commit."""
    sha = "a" * 40
    config = cli.reproduction_config(
        {"case": "c", "target_repo_id": "flask", "target_commit": sha}
    )
    assert config["target_repo_id"] == "flask"
    assert config["target_ref"] == sha
    assert "target_repo_id" not in cli.reproduction_config({"case": "c"})


def test_reproduce_refuses_a_target_without_a_full_commit(lab: dict) -> None:
    metadata_path = lab["runs"] / "c-K-001" / "metadata.json"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    metadata.update({"target_repo_id": "flask", "target_commit": "abc123"})
    metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
    rc = cli.main(["reproduce", "--run", "c-K-001", "--api", "http://localhost:8009"])
    assert rc == cli.EXIT_INVALID

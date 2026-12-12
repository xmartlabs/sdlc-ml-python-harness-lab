"""CLI-level tests for the proposal command.

The LLM gateway is injected as a fake so the wiring — evidence extraction, ID
allocation, sanitized preview, and the DRY_RUN filesystem invariant — is exercised
without a network call.
"""

from __future__ import annotations

import json
import urllib.error
from pathlib import Path

import pytest

from harness_lab_app.harness_lifecycle import cli

_DRAFT = {
    "title": "Add a retry budget to systematic debugging",
    "observation": {
        "failure_mode": "Agent repeated an equivalent failing command.",
        "expected_behavior": "Reframe the hypothesis after the retry budget.",
        "evidence_summary": "Seen in two independent runs.",
    },
    "affected_artifacts": [".github/skills/systematic_debugging.md"],
    "suggested_change": "Add an explicit retry budget and hypothesis reset rule.",
    "suggested_cases": ["systematic-debugging-v1"],
    "success_criteria": [
        {"metric": "repeated_equivalent_command_max", "operator": "lte", "value": 2}
    ],
    "confidence": "high",
}


@pytest.fixture
def wired(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    run_id = "systematic-debugging-v1-K-003"
    run_dir = tmp_path / "data" / "runs" / run_id
    run_dir.mkdir(parents=True)
    (run_dir / "audit.md").write_text(
        "# Audit\nRepeated a failing command.\n", encoding="utf-8"
    )
    (run_dir / "metadata.json").write_text(
        json.dumps(
            {
                "run_id": run_id,
                "condition_hash": "sha256:abc",
                "case": "systematic-debugging-v1",
                "max_steps": 10,
            }
        ),
        encoding="utf-8",
    )

    def offline(url: str) -> dict:
        raise urllib.error.URLError(f"offline: {url}")

    monkeypatch.setattr(cli, "_fetch_json", offline)
    monkeypatch.setattr(cli, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(cli, "RUNS_DIR", tmp_path / "data" / "runs")
    monkeypatch.setattr(
        cli.drafting, "load_gateway", lambda: (lambda *_args: json.dumps(_DRAFT))
    )
    return run_id


def _proposal_files(root: Path) -> list[Path]:
    base = root / "data" / "harness-proposals"
    return list(base.rglob("HEP-*.yaml")) if base.exists() else []


def test_dry_run_writes_nothing(tmp_path: Path, wired: str) -> None:
    rc = cli.main(["proposal", "--run", wired, "--dry-run", "--skip-reproduction"])
    assert rc == cli.EXIT_OK
    assert _proposal_files(tmp_path) == []


def test_proposal_writes_versioned_yaml(tmp_path: Path, wired: str) -> None:
    rc = cli.main(["proposal", "--run", wired, "--skip-reproduction"])
    assert rc == cli.EXIT_OK
    files = _proposal_files(tmp_path)
    assert len(files) == 1
    assert files[0].stem.startswith("HEP-")


def test_proposal_missing_audit_is_precondition(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(cli, "RUNS_DIR", tmp_path / "data" / "runs")
    rc = cli.main(["proposal", "--run", "does-not-exist"])
    assert rc == cli.EXIT_PRECONDITION


def test_proposal_issue_not_found_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "REPO_ROOT", tmp_path)
    rc = cli.main(["proposal-issue", "--proposal", "HEP-2026-999"])
    assert rc == cli.EXIT_MISSING


# --------------------------------------------------------------------------
# adopt (ADR-0052)
# --------------------------------------------------------------------------


def test_adopt_writes_the_installed_manifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`.harness-version.yaml` is what makes a run attributable to a release."""
    monkeypatch.setattr(cli, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(cli.releases, "template_remote_configured", lambda _root: True)
    monkeypatch.setattr(cli.releases, "fetch_template", lambda _root: None)
    monkeypatch.setattr(
        cli.releases, "resolve_ref_commit", lambda _root, _ref: "a" * 40
    )
    monkeypatch.setattr(cli.sync, "read_registry_protocol", lambda _root: 1)
    monkeypatch.setattr(cli, "template_repository", lambda: "xmartlabs/ml-python-base")

    code = cli.main(["adopt", "--ref", "v0.4.0"])

    assert code == 0
    manifest = cli.manifests.read_installed_manifest(tmp_path)
    assert manifest is not None
    assert manifest.installed.ref == "v0.4.0"
    assert manifest.installed.commit == "a" * 40
    # The runner reads the same file with a regex, no yaml dependency.
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
    import bench_run

    assert bench_run.read_template_ref(tmp_path) == "v0.4.0"


def test_adopt_refuses_a_non_release_ref(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "REPO_ROOT", tmp_path)

    code = cli.main(["adopt", "--ref", "main"])

    assert code != 0
    assert cli.manifests.read_installed_manifest(tmp_path) is None


def test_adopt_dry_run_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(cli.releases, "template_remote_configured", lambda _root: True)
    monkeypatch.setattr(cli.releases, "fetch_template", lambda _root: None)
    monkeypatch.setattr(
        cli.releases, "resolve_ref_commit", lambda _root, _ref: "b" * 40
    )
    monkeypatch.setattr(cli.sync, "read_registry_protocol", lambda _root: 1)
    monkeypatch.setattr(cli, "template_repository", lambda: "xmartlabs/ml-python-base")

    assert cli.main(["adopt", "--ref", "v0.4.0", "--dry-run"]) == 0
    assert not (tmp_path / ".harness-version.yaml").exists()


# --------------------------------------------------------------------------
# improvement memory + measured outcome (ADR-0108)
# --------------------------------------------------------------------------


def test_the_second_proposal_reads_the_first_and_joins_its_problem(
    tmp_path: Path, wired: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert cli.main(["proposal", "--run", wired, "--skip-reproduction"]) == cli.EXIT_OK
    first = cli.proposals.load_all_proposals(tmp_path)[0]
    assert first.problem_id is not None
    prompts: list[str] = []

    def gateway(_model: str, _system: str, user: str) -> str:
        prompts.append(user)
        return json.dumps({**_DRAFT, "problem_id": first.problem_id})

    monkeypatch.setattr(cli.drafting, "load_gateway", lambda: gateway)
    assert cli.main(["proposal", "--run", wired, "--skip-reproduction"]) == cli.EXIT_OK
    assert "## Improvement memory" in prompts[0]
    assert first.proposal_id in prompts[0]
    second = cli.proposals.load_all_proposals(tmp_path)[1]
    assert second.problem_id == first.problem_id


def _experiment(run_ids: dict[str, str]) -> dict:
    return {
        "conditions": [
            {"label": "v1", "role": "control"},
            {"label": "v2", "role": "treatment"},
        ],
        "launch_config": {"harness": "claude", "executor_model": "haiku"},
        "runs": [
            {
                "run_id": run_id,
                "condition_label": arm,
                "state": "completed",
                "score": 6,
                "interventions": 0,
            }
            for run_id, arm in run_ids.items()
        ]
        + [{"run_id": "x-K-9", "condition_label": "v2", "state": "failed"}],
    }


def test_proposal_outcome_appends_the_measured_result(
    tmp_path: Path, wired: str
) -> None:
    assert cli.main(["proposal", "--run", wired, "--skip-reproduction"]) == cli.EXIT_OK
    proposal = cli.proposals.load_all_proposals(tmp_path)[0]
    runs = {"case-a-K-001": "v1", "case-a-K-002": "v2"}
    for run_id, steps in (("case-a-K-001", 6), ("case-a-K-002", 3)):
        run_dir = tmp_path / "data" / "runs" / run_id
        run_dir.mkdir(parents=True)
        (run_dir / "metadata.json").write_text(
            json.dumps({"run_id": run_id, "case": "case-a"}), encoding="utf-8"
        )
        (run_dir / "usage.json").write_text(
            json.dumps({"steps": steps}), encoding="utf-8"
        )
    responses = {
        "http://lab/api/experiments/exp-1": _experiment(runs),
        "http://lab/api/runs/case-a-K-001/validation": {"objective": {"passed": False}},
        "http://lab/api/runs/case-a-K-002/validation": {"objective": {"passed": True}},
    }
    args = cli.parse_args(
        [
            "proposal-outcome",
            "--proposal",
            proposal.proposal_id,
            "--experiment",
            "exp-1",
            "--api",
            "http://lab",
        ]
    )
    assert cli.cmd_proposal_outcome(args, fetch=responses.__getitem__) == cli.EXIT_OK
    measured = cli.proposals.load_all_proposals(tmp_path)[0]
    outcome = measured.outcomes[0]
    assert outcome.fixed == ["case-a"]
    assert outcome.executor_model == "haiku"
    assert measured.status == "validated"
    assert measured.links.validations == ["exp-1"]


def test_proposal_outcome_dry_run_leaves_the_proposal_alone(
    tmp_path: Path, wired: str
) -> None:
    assert cli.main(["proposal", "--run", wired, "--skip-reproduction"]) == cli.EXIT_OK
    proposal = cli.proposals.load_all_proposals(tmp_path)[0]
    run_dir = tmp_path / "data" / "runs" / "case-a-K-001"
    run_dir.mkdir(parents=True)
    (run_dir / "metadata.json").write_text(json.dumps({"case": "case-a"}))
    other = tmp_path / "data" / "runs" / "case-a-K-002"
    other.mkdir(parents=True)
    (other / "metadata.json").write_text(json.dumps({"case": "case-a"}))
    responses = {
        "http://lab/api/experiments/exp-1": _experiment(
            {"case-a-K-001": "v1", "case-a-K-002": "v2"}
        ),
        "http://lab/api/runs/case-a-K-001/validation": {},
        "http://lab/api/runs/case-a-K-002/validation": {},
    }
    args = cli.parse_args(
        [
            "proposal-outcome",
            "--proposal",
            proposal.proposal_id,
            "--experiment",
            "exp-1",
            "--api",
            "http://lab",
            "--dry-run",
        ]
    )
    assert cli.cmd_proposal_outcome(args, fetch=responses.__getitem__) == cli.EXIT_OK
    assert cli.proposals.load_all_proposals(tmp_path)[0].outcomes == []


def test_proposal_outcome_without_both_arms_is_a_precondition(
    tmp_path: Path, wired: str
) -> None:
    assert cli.main(["proposal", "--run", wired, "--skip-reproduction"]) == cli.EXIT_OK
    proposal = cli.proposals.load_all_proposals(tmp_path)[0]
    responses = {"http://lab/api/experiments/exp-1": _experiment({})}
    args = cli.parse_args(
        [
            "proposal-outcome",
            "--proposal",
            proposal.proposal_id,
            "--experiment",
            "exp-1",
            "--api",
            "http://lab",
        ]
    )
    assert (
        cli.cmd_proposal_outcome(args, fetch=responses.__getitem__)
        == cli.EXIT_PRECONDITION
    )


def test_a_run_stopped_for_being_too_slow_counts_as_a_failed_attempt(
    tmp_path: Path, wired: str
) -> None:
    """ADR-0080: too slow is a result about the agent; a lab failure is not."""
    for run_id in ("case-a-K-001", "case-a-K-002", "case-a-K-003"):
        run_dir = tmp_path / "data" / "runs" / run_id
        run_dir.mkdir(parents=True)
        (run_dir / "metadata.json").write_text(json.dumps({"case": "case-a"}))
    experiment = {
        "conditions": [
            {"label": "v1", "role": "control"},
            {"label": "v2", "role": "treatment"},
        ],
        "runs": [
            {
                "run_id": "case-a-K-001",
                "condition_label": "v1",
                "state": "failed",
                "failure_reason": "Phase too slow: it ran past its expected time",
                "started_at": "2026-12-11T20:00:00",
                "ended_at": "2026-12-11T21:30:00",
            },
            {
                "run_id": "case-a-K-002",
                "condition_label": "v1",
                "state": "failed",
                "failure_reason": "Model endpoint failing: 522",
            },
            {
                "run_id": "case-a-K-003",
                "condition_label": "v2",
                "state": "completed",
                "score": 9,
            },
        ],
    }

    def fetch(url: str) -> dict:
        if url.endswith("/api/experiments/exp-1"):
            return experiment
        if url.endswith("case-a-K-003/validation"):
            return {"objective": {"passed": True}}
        raise urllib.error.HTTPError(url, 404, "no validation", None, None)  # type: ignore[arg-type]

    records = cli._run_records(experiment, "http://lab", fetch)
    assert [r.run_id for r in records] == ["case-a-K-001", "case-a-K-003"]
    slow = records[0]
    assert slow.passed is False
    assert slow.metrics["duration_min"] == 90.0

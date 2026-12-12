"""Proposal outcomes: prediction versus the measured experiment (ADR-0108)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest

from harness_lab_app.harness_lifecycle import outcomes, proposals
from harness_lab_app.harness_lifecycle.models import (
    Observation,
    Proposal,
    ProposalSource,
    ProposalValidation,
    SuccessCriterion,
    SuggestedChange,
)
from harness_lab_app.harness_lifecycle.outcomes import RunRecord

if TYPE_CHECKING:
    from pathlib import Path

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)


def _proposal(
    criteria: list[SuccessCriterion], cases: list[str] | None = None
) -> Proposal:
    return proposals.build_proposal(
        proposal_id="HEP-2026-001",
        title="t",
        created_at=NOW,
        source=ProposalSource(repository="lab"),
        observation=Observation(
            failure_mode="f", expected_behavior="e", evidence_summary="s"
        ),
        affected_artifacts=[],
        suggested_change=SuggestedChange(summary="c"),
        validation=ProposalValidation(
            suggested_cases=cases or [], success_criteria=criteria
        ),
        problem_id="PRB-2026-001",
    )


def _run(arm: str, case: str, passed: bool | None, **metrics: float) -> RunRecord:
    return RunRecord(
        run_id=f"{case}-{arm}", case_id=case, arm=arm, passed=passed, metrics=metrics
    )


def _outcome(proposal: Proposal, runs: list[RunRecord]):
    return outcomes.build_outcome(
        proposal,
        runs,
        experiment_id="exp",
        baseline_label="v1",
        candidate_label="v2",
        measured_at=NOW,
        executor_model="m",
        harness="opencode",
    )


TOKENS_DOWN = SuccessCriterion(metric="total_tokens", operator="lte", value=1000)


def test_a_criterion_the_baseline_missed_and_the_candidate_meets_validates() -> None:
    runs = [
        _run("v1", "a", True, total_tokens=2000),
        _run("v1", "a", True, total_tokens=1800),
        _run("v2", "a", True, total_tokens=900),
        _run("v2", "a", True, total_tokens=700),
    ]
    result = _outcome(_proposal([TOKENS_DOWN]), runs)
    assert result.verdict == "validated"
    assert result.criteria[0].baseline == 1900.0
    assert result.criteria[0].observed == 800.0
    assert result.criteria[0].met and not result.criteria[0].baseline_met
    assert result.unchanged == ["a"]


def test_a_broken_case_rejects_even_when_the_prediction_holds() -> None:
    runs = [
        _run("v1", "a", True, total_tokens=2000),
        _run("v2", "a", True, total_tokens=500),
        _run("v1", "b", True, total_tokens=2000),
        _run("v2", "b", False, total_tokens=500),
    ]
    result = _outcome(_proposal([TOKENS_DOWN]), runs)
    assert result.verdict == "rejected"
    assert result.broken == ["b"]
    assert "broke b" in result.reason


def test_a_missed_prediction_rejects() -> None:
    runs = [
        _run("v1", "a", True, total_tokens=2000),
        _run("v2", "a", True, total_tokens=1500),
    ]
    result = _outcome(_proposal([TOKENS_DOWN]), runs)
    assert result.verdict == "rejected"
    assert result.reason == "missed total_tokens"


def test_a_ceiling_is_no_signal_not_a_win() -> None:
    runs = [
        _run("v1", "a", True, total_tokens=500),
        _run("v2", "a", True, total_tokens=400),
    ]
    result = _outcome(_proposal([TOKENS_DOWN]), runs)
    assert result.verdict == "inconclusive"
    assert "baseline already met" in result.reason


def test_a_metric_the_runs_lack_is_inconclusive_not_failed() -> None:
    loops = SuccessCriterion(metric="repeated_command_max", operator="lte", value=2)
    runs = [_run("v1", "a", True), _run("v2", "a", True)]
    result = _outcome(_proposal([loops]), runs)
    assert result.verdict == "inconclusive"
    assert result.criteria[0].observed is None


def test_a_known_miss_is_not_hidden_by_an_unknown_metric() -> None:
    passed = SuccessCriterion(metric="objective_passed", operator="eq", value=True)
    runs = [
        _run("v1", "a", False, objective_passed=False),
        _run("v2", "a", False, objective_passed=False, total_tokens=900),
    ]
    result = _outcome(_proposal([passed, TOKENS_DOWN]), runs)
    assert result.verdict == "rejected"
    assert result.reason == "missed objective_passed; could not compute total_tokens"


def test_a_case_is_fixed_only_when_every_candidate_repetition_passes() -> None:
    runs = [
        _run("v1", "a", False),
        _run("v1", "a", True),
        _run("v2", "a", True),
        _run("v2", "a", True),
        _run("v1", "b", False),
        _run("v2", "b", True),
        _run("v2", "b", False),
    ]
    result = _outcome(_proposal([]), runs)
    assert result.fixed == ["a"]
    assert result.unchanged == ["b"]
    assert result.verdict == "validated"


def test_a_fixed_case_validates_and_keeps_the_missed_prediction_visible() -> None:
    runs = [
        _run("v1", "a", False, total_tokens=900),
        _run("v2", "a", True, total_tokens=4000),
    ]
    result = _outcome(_proposal([TOKENS_DOWN]), runs)
    assert result.verdict == "validated"
    assert result.reason == "fixed a; missed total_tokens"
    assert not result.criteria[0].met


def test_criteria_are_checked_on_the_suggested_cases_only() -> None:
    runs = [
        _run("v1", "target", True, total_tokens=2000),
        _run("v2", "target", True, total_tokens=900),
        _run("v1", "other", True, total_tokens=5000),
        _run("v2", "other", True, total_tokens=5000),
    ]
    result = _outcome(_proposal([TOKENS_DOWN], cases=["target"]), runs)
    assert result.verdict == "validated"
    assert result.criteria[0].observed == 900.0


def test_an_arm_without_finished_runs_is_an_error() -> None:
    with pytest.raises(outcomes.OutcomeError):
        _outcome(_proposal([]), [_run("v1", "a", True)])


def test_run_metrics_read_the_usage_artifacts(tmp_path: Path) -> None:
    (tmp_path / "usage.json").write_text(
        json.dumps(
            {
                "input_tokens": 100,
                "output_tokens": 20,
                "time_minutes": 12.5,
                "steps": 3,
                "cost_usd": 0.0,
                "files_modified": ["a.py", "b.py"],
                "diff_lines": None,
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "diff.patch").write_text(
        "--- a/x\n+++ b/x\n@@\n-old\n+new\n+more\n context\n", encoding="utf-8"
    )
    values = outcomes.run_metrics(tmp_path, score=8, passed=True, interventions=0)
    assert values == {
        "interventions": 0,
        "objective_passed": True,
        "composite": 8.0,
        "total_tokens": 120,
        "cost_usd": 0.0,
        "duration_min": 12.5,
        "steps": 3,
        "files_modified": 2,
        "diff_lines": 3,
    }
    assert "repeated_command_max" not in values

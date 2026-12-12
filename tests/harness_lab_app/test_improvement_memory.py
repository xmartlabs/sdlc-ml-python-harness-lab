"""The improvement memory: proposals read back as problem → attempts (ADR-0108)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from harness_lab_app.harness_lifecycle import improvement_memory, proposals
from harness_lab_app.harness_lifecycle.models import (
    CriterionResult,
    Observation,
    Proposal,
    ProposalOutcome,
    ProposalSource,
    ProposalStatus,
    ProposalValidation,
    SuccessCriterion,
    SuggestedChange,
)

if TYPE_CHECKING:
    from pathlib import Path

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
T1 = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)


def _proposal(
    proposal_id: str,
    *,
    problem_id: str | None,
    problem_name: str = "",
    change: str = "Add a retry budget.",
    created_at: datetime = T0,
) -> Proposal:
    return proposals.build_proposal(
        proposal_id=proposal_id,
        title="Debugging churns",
        created_at=created_at,
        source=ProposalSource(repository="lab"),
        observation=Observation(
            failure_mode="Re-ran the same failing command.",
            expected_behavior="Reframe after two failures.",
            evidence_summary="One run.",
        ),
        affected_artifacts=[".github/skills/systematic_debugging/SKILL.md"],
        suggested_change=SuggestedChange(summary=change),
        validation=ProposalValidation(
            suggested_cases=["tetris-v2"],
            success_criteria=[
                SuccessCriterion(metric="steps", operator="lte", value=3)
            ],
        ),
        problem_id=problem_id,
        problem_name=problem_name,
    )


def _rejected(proposal: Proposal) -> Proposal:
    outcome = ProposalOutcome(
        measured_at=T1,
        experiment_id="exp-1",
        executor_model="gateway/bonsai",
        harness="opencode",
        baseline_label="v1",
        candidate_label="v2",
        criteria=[
            CriterionResult(
                metric="steps", operator="lte", value=3, baseline=5, observed=5
            )
        ],
        unchanged=["tetris-v2"],
        verdict="rejected",
        reason="missed steps",
    )
    return proposals.record_outcome(proposal, outcome, actor="lab")


def test_attempts_group_under_their_problem_in_id_order() -> None:
    ledger = improvement_memory.build_ledger(
        [
            _proposal("HEP-2026-003", problem_id="PRB-2026-001", change="second"),
            _proposal("HEP-2026-001", problem_id="PRB-2026-001", problem_name="churn"),
            _proposal("HEP-2026-002", problem_id="PRB-2026-002", problem_name="docs"),
            _proposal("HEP-2026-004", problem_id=None),
        ]
    )
    assert [e.problem_id for e in ledger] == ["PRB-2026-001", "PRB-2026-002"]
    assert ledger[0].name == "churn"
    assert [p.proposal_id for p in ledger[0].attempts] == [
        "HEP-2026-001",
        "HEP-2026-003",
    ]


def test_the_memory_shows_what_was_predicted_and_what_happened() -> None:
    attempt = _rejected(_proposal("HEP-2026-001", problem_id="PRB-2026-001"))
    text = improvement_memory.render_memory(improvement_memory.build_ledger([attempt]))
    body = json.loads(text.split("```json\n", 1)[1].rsplit("\n```", 1)[0])
    seen = body["problems"][0]["attempts"][0]
    assert seen["status"] == "rejected"
    assert seen["predicted"] == ["steps lte 3"]
    result = seen["results"][0]
    assert result["verdict"] == "rejected"
    assert result["model"] == "gateway/bonsai"
    assert result["criteria"] == ["steps lte 3: baseline 5 -> candidate 5 (unmet)"]


def test_an_empty_ledger_renders_nothing() -> None:
    assert improvement_memory.render_memory([]) == ""


def test_a_known_problem_id_keeps_its_recorded_name() -> None:
    known = [_proposal("HEP-2026-001", problem_id="PRB-2026-001", problem_name="churn")]
    draft = {"problem_id": "PRB-2026-001", "problem_name": "renamed by the model"}
    assert improvement_memory.resolve_problem(draft, known, 2026) == (
        "PRB-2026-001",
        "churn",
    )


def test_new_or_unknown_problem_ids_open_the_next_problem() -> None:
    known = [_proposal("HEP-2026-001", problem_id="PRB-2026-004")]
    for requested in ("new", "PRB-2026-999", ""):
        draft = {"problem_id": requested, "problem_name": "verify skipped"}
        assert improvement_memory.resolve_problem(draft, known, 2026) == (
            "PRB-2026-005",
            "verify skipped",
        )


def test_a_new_problem_without_a_name_falls_back_to_the_failure_mode() -> None:
    draft = {"problem_id": "new", "observation": {"failure_mode": "Looped on ls."}}
    assert improvement_memory.resolve_problem(draft, [], 2027) == (
        "PRB-2027-001",
        "Looped on ls.",
    )


def test_recording_an_outcome_appends_and_follows_the_newest_verdict() -> None:
    first = _rejected(_proposal("HEP-2026-001", problem_id="PRB-2026-001"))
    assert first.status == ProposalStatus.REJECTED
    assert first.links.validations == ["exp-1"]
    assert first.lifecycle[-1].state == "rejected"

    second = proposals.record_outcome(
        first,
        first.outcomes[0].model_copy(
            update={"experiment_id": "exp-2", "verdict": "validated"}
        ),
        actor="lab",
    )
    assert [o.verdict for o in second.outcomes] == ["rejected", "validated"]
    assert second.status == ProposalStatus.VALIDATED
    assert second.links.validations == ["exp-1", "exp-2"]
    assert first.outcomes and len(first.outcomes) == 1  # input untouched


def test_proposals_on_disk_load_back_across_years(tmp_path: Path) -> None:
    for proposal_id, created in (("HEP-2027-001", T1), ("HEP-2026-002", T0)):
        proposals.write_proposal(
            tmp_path,
            _proposal(proposal_id, problem_id="PRB-2026-001", created_at=created),
        )
    loaded = proposals.load_all_proposals(tmp_path)
    assert [p.proposal_id for p in loaded] == ["HEP-2026-002", "HEP-2027-001"]
    assert proposals.load_all_proposals(tmp_path / "nowhere") == []


def test_a_proposal_written_before_problems_still_loads(tmp_path: Path) -> None:
    legacy = _proposal("HEP-2026-001", problem_id=None)
    data = legacy.model_dump(mode="json")
    for key in ("problem_id", "problem_name", "outcomes"):
        data.pop(key)
    path = proposals.proposal_path(tmp_path, "HEP-2026-001")
    path.parent.mkdir(parents=True)
    import yaml

    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    loaded = proposals.load_proposal(path)
    assert loaded.problem_id is None and loaded.outcomes == []

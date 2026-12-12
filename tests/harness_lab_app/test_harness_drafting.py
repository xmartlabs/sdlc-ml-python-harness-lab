"""Tests for shared proposal-draft synthesis (drafting), with a fake gateway."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from harness_lab_app.harness_lifecycle import drafting, metrics, outcomes

FIXED = datetime(2026, 7, 23, 12, 0, 0, tzinfo=UTC)

_DRAFT = {
    "title": "Add a retry budget to systematic debugging",
    "observation": {
        "failure_mode": "Agent re-read the same file and churned hypotheses.",
        "expected_behavior": "Reset the hypothesis after a retry budget.",
        "evidence_summary": "Seen across the debugging steps of one run.",
    },
    "affected_artifacts": [".github/skills/systematic_debugging.md"],
    "suggested_change": "Add an explicit retry budget and hypothesis reset rule.",
    "suggested_cases": ["systematic-debugging-v1"],
    "success_criteria": [
        {"metric": "repeated_command_max", "operator": "lte", "value": 2}
    ],
    "confidence": "high",
}


def _run_dir(root: Path) -> Path:
    d = root / "data" / "runs" / "dbg-K-001"
    d.mkdir(parents=True)
    # A private path lives in the audit; it must never reach the public issue.
    (d / "audit.md").write_text(
        "# Audit\nRe-read /Users/marcos/x every step.\n", encoding="utf-8"
    )
    (d / "metadata.json").write_text(
        json.dumps({"run_id": "dbg-K-001", "condition_hash": "sha256:abc"}),
        encoding="utf-8",
    )
    return d


def test_draft_to_proposal() -> None:
    from harness_lab_app.harness_lifecycle.models import ProposalSource

    proposal = drafting.draft_to_proposal(
        _DRAFT,
        proposal_id="HEP-2026-014",
        created_at=FIXED,
        source=ProposalSource(repository="xmartlabs/sdlc-ml-python-harness-lab"),
    )
    assert proposal.title.startswith("Add a retry budget")
    assert proposal.validation.success_criteria[0].metric == ("repeated_command_max")


def test_system_prompt_constrains_metrics_to_the_catalog() -> None:
    # The draft LLM must only emit metrics the lab can compute; keep the prompt and
    # the canonical catalog coupled so an off-catalog metric never ships a gate that
    # fails closed forever.
    for name in metrics.MEASURABLE_METRICS:
        offered = f"{name} (" in drafting.SYSTEM_PROMPT
        # Only what the run artifacts record is offered (ADR-0109): a criterion
        # on anything else could only ever read as inconclusive.
        assert offered == (name in outcomes.COMPUTABLE_METRICS), name


def test_thrash_maps_to_duration_not_tokens() -> None:
    # A run the lab stops for being too slow writes no token count, and that is
    # the run that thrashes: a token criterion would read "could not compute".
    assert "thrashing actions -> duration_min" in drafting.SYSTEM_PROMPT


def test_normalize_draft_turns_run_ids_into_the_evidence_case() -> None:
    draft = {
        **_DRAFT,
        "suggested_cases": ["tetris-v2-K-057", "cli-textstats-v1", "tetris-v2"],
        "success_criteria": [
            {"metric": "steps", "operator": "lte", "value": 4},
            {"metric": "repeated_command_max", "operator": "lte", "value": 2},
        ],
    }
    fixed, notes = drafting.normalize_draft(draft, "tetris-v2")
    assert fixed["suggested_cases"] == ["tetris-v2", "cli-textstats-v1"]
    assert [c["metric"] for c in fixed["success_criteria"]] == ["steps"]
    assert len(notes) == 2
    assert drafting.normalize_draft({}, "case-a")[0]["suggested_cases"] == ["case-a"]


def test_the_evidence_block_names_the_case_and_its_values() -> None:
    block = drafting.render_evidence_block(
        "tetris-v2", 10, {"steps": 3, "cost_usd": 0.4}
    )
    assert "- case: tetris-v2" in block
    assert "- max_steps: 10" in block
    assert "- steps: 3" in block


def test_the_evidence_block_reaches_the_model(tmp_path: Path) -> None:
    seen: list[str] = []

    def gateway(_model: str, _system: str, user: str) -> str:
        seen.append(user)
        return json.dumps(_DRAFT)

    drafting.synthesize_draft(
        _run_dir(tmp_path), "m", gateway, evidence="## Evidence run\n- case: x"
    )
    assert "## Evidence run" in seen[0]


def test_synthesize_issue_markdown_is_sanitized(tmp_path: Path) -> None:
    run_dir = _run_dir(tmp_path)
    markdown = drafting.synthesize_issue_markdown(
        run_dir,
        repository="xmartlabs/sdlc-ml-python-template",
        created_at=FIXED,
        gateway=lambda *_args: json.dumps(_DRAFT),
    )
    # Allowlisted content is present...
    assert "Reset the hypothesis after a retry budget." in markdown
    assert ".github/skills/systematic_debugging.md" in markdown
    # ...and private evidence (run id / local paths) is not surfaced.
    assert "dbg-K-001" not in markdown
    assert "/Users/marcos" not in markdown

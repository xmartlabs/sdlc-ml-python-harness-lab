"""Improvement memory: past proposals grouped by root-cause problem (ADR-0108).

Each HEP proposal is one *attempt* at a *problem*. This module reads the tracked
proposals back as a ledger — problem → attempts → what each predicted and what
measuring it showed — and renders that ledger for the proposer's prompt, so a new
proposal can build on what worked and avoid repeating what was rejected.

Pure functions over :class:`Proposal` objects; reading the files is
:func:`proposals.load_all_proposals`.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from datetime import datetime

    from harness_lab_app.harness_lifecycle.models import (
        CriterionResult,
        Proposal,
        ProposalOutcome,
    )

NEW_PROBLEM = "new"
_PROBLEM_NUMBER_RE = re.compile(r"^PRB-(\d{4})-(\d{3})$")
# Long free text is clipped so one verbose attempt cannot crowd out the others.
_WHAT_CLIP = 400
_NAME_CLIP = 120

MEMORY_RULES = (
    "An 'Improvement memory' block may precede the audit. It lists earlier "
    "proposals grouped by root-cause problem: what each attempt changed, what it "
    "predicted, and what measuring it showed (verdict, cases fixed or broken, "
    "criteria per arm), with the model and harness it was measured on. Use it: "
    "(1) if this audit's failure has the same root cause as a listed problem, set "
    'problem_id to that id; otherwise set problem_id to "new" and give '
    "problem_name, a short name for the root cause (not the symptom). "
    "(2) Do not propose again a change whose attempt was rejected for the same "
    "problem; if you build on it, say in suggested_change what is different. "
    "(3) A validated attempt holds for the model and harness it was measured on; "
    "on another model it is a hypothesis, not a fact. "
    "(4) Treat an inconclusive attempt as untested."
)


@dataclass
class ProblemEntry:
    problem_id: str
    name: str
    opened_at: datetime
    attempts: list[Proposal] = field(default_factory=list)


def build_ledger(proposals: list[Proposal]) -> list[ProblemEntry]:
    """Group proposals by problem, oldest problem first, attempts in id order.

    Proposals written before problems existed (no ``problem_id``) are left out:
    they carry no grouping and no measured outcome to learn from.
    """
    entries: dict[str, ProblemEntry] = {}
    for proposal in sorted(proposals, key=lambda p: p.proposal_id):
        if not proposal.problem_id:
            continue
        entry = entries.get(proposal.problem_id)
        if entry is None:
            entry = ProblemEntry(
                problem_id=proposal.problem_id,
                name=proposal.problem_name or proposal.observation.failure_mode,
                opened_at=proposal.created_at,
            )
            entries[proposal.problem_id] = entry
        entry.attempts.append(proposal)
    return sorted(entries.values(), key=lambda e: (e.opened_at, e.problem_id))


def allocate_problem_id(proposals: list[Proposal], year: int) -> str:
    """Next unused ``PRB-<year>-NNN`` among the given proposals."""
    highest = 0
    for proposal in proposals:
        match = _PROBLEM_NUMBER_RE.match(proposal.problem_id or "")
        if match and int(match.group(1)) == year:
            highest = max(highest, int(match.group(2)))
    return f"PRB-{year}-{highest + 1:03d}"


def resolve_problem(
    draft: dict, proposals: list[Proposal], year: int
) -> tuple[str, str]:
    """Turn the proposer's ``problem_id`` / ``problem_name`` into a real problem.

    A known id is kept with its recorded name — the proposer decides whether the
    diagnosis matches, the ledger keeps the name stable. Anything else (``new``,
    blank, or an id the ledger does not know) opens a new problem.
    """
    known = {entry.problem_id: entry.name for entry in build_ledger(proposals)}
    requested = str(draft.get("problem_id") or "").strip()
    if requested in known:
        return requested, known[requested]
    observation = draft.get("observation") or {}
    name = str(
        draft.get("problem_name") or observation.get("failure_mode") or ""
    ).strip()
    return allocate_problem_id(proposals, year), name[:_NAME_CLIP]


def criterion_text(result: CriterionResult) -> str:
    def show(value: object) -> str:
        return "n/a" if value is None else str(value)

    verdict = "met" if result.met else "unmet"
    return (
        f"{result.metric} {result.operator} {result.value}: "
        f"baseline {show(result.baseline)} -> candidate {show(result.observed)} "
        f"({verdict})"
    )


def _outcome_view(outcome: ProposalOutcome) -> dict:
    view: dict = {
        "verdict": outcome.verdict,
        "model": outcome.executor_model,
        "harness": outcome.harness,
        "fixed": outcome.fixed,
        "broken": outcome.broken,
        "unchanged": outcome.unchanged,
        "criteria": [criterion_text(c) for c in outcome.criteria],
    }
    if outcome.reason:
        view["reason"] = outcome.reason
    return view


def _attempt_view(proposal: Proposal) -> dict:
    return {
        "proposal": proposal.proposal_id,
        "status": proposal.status.value,
        "what": proposal.suggested_change.summary[:_WHAT_CLIP],
        "files": proposal.affected_artifacts,
        "predicted": [
            f"{c.metric} {c.operator} {c.value}"
            for c in proposal.validation.success_criteria
        ],
        "cases": proposal.validation.suggested_cases,
        "results": [_outcome_view(o) for o in proposal.outcomes],
    }


def memory_view(ledger: list[ProblemEntry]) -> dict:
    """The ledger as plain data — what the proposer reads."""
    return {
        "problems": [
            {
                "id": entry.problem_id,
                "name": entry.name,
                "attempts": [_attempt_view(p) for p in entry.attempts],
            }
            for entry in ledger
        ]
    }


def render_memory(ledger: list[ProblemEntry]) -> str:
    """Prompt block for the proposer; empty when there is nothing to remember."""
    if not ledger:
        return ""
    body = json.dumps(memory_view(ledger), indent=1, ensure_ascii=False)
    return f"## Improvement memory\n\n```json\n{body}\n```"

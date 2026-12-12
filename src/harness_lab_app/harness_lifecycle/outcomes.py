"""Measured outcome of a proposal: prediction versus what the experiment showed.

A proposal predicts before it is measured (``validation.success_criteria``).
After a baseline-versus-candidate experiment, this module reads each finished run
back into a few comparable metrics, checks every criterion on both arms, takes the
per-case movement (fixed / broken / unchanged), and decides a verdict (ADR-0108):

- **rejected** — a case broke (quality comes first, ADR-0086: any drop rejects),
  or no case moved and the candidate missed a criterion it could be checked on
  (even if another criterion could not be computed).
- **validated** — a case was fixed, or no case moved and a criterion the baseline
  missed is now met with every other criterion held. A fixed case wins over a
  missed or uncomputable prediction; the miss stays visible in ``criteria``.
- **inconclusive** — nothing tells the arms apart: no case moved and the
  baseline already met every criterion, or a criterion could not be computed.

Pure functions plus one reader of a run directory; the experiment itself comes
from the lab API, never from the database (the stack owns it).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from harness_lab_app.harness_lifecycle.gates import evaluate_criterion
from harness_lab_app.harness_lifecycle.metrics import median
from harness_lab_app.harness_lifecycle.models import (
    ArmSummary,
    CaseOutcome,
    CriterionResult,
    ProposalOutcome,
)

if TYPE_CHECKING:
    from datetime import datetime
    from pathlib import Path

    from harness_lab_app.harness_lifecycle.models import (
        CaseChange,
        MetricValue,
        OutcomeVerdict,
        Proposal,
        SuccessCriterion,
    )

# A run parked for a manual rubric score has finished executing and has its
# objective verdict and usage; only the human score (``composite``) is missing.
FINISHED_STATES = {"completed", "awaiting_manual_score"}

# How each metric pools over repetitions: a median for amounts, the worst case
# for counts of trouble, and "every repetition" for the objective (the same
# strictness the experiment's own case verdict uses).
_POOL_MAX = {"interventions", "repeated_command_max"}

#: The catalog metrics :func:`run_metrics` can fill from run artifacts. A
#: criterion outside this set can never be checked, so the drafting prompt offers
#: only these (``repeated_command_max`` needs an ordered command stream the
#: artifacts do not keep for every harness).
COMPUTABLE_METRICS = frozenset(
    {
        "objective_passed",
        "composite",
        "total_tokens",
        "cost_usd",
        "duration_min",
        "steps",
        "interventions",
        "files_modified",
        "diff_lines",
    }
)


@dataclass(frozen=True)
class RunRecord:
    """One finished run, reduced to what a criterion can be checked against."""

    run_id: str
    case_id: str
    arm: str
    passed: bool | None
    metrics: dict[str, MetricValue] = field(default_factory=dict)


class OutcomeError(ValueError):
    """The experiment cannot support an outcome (missing arm, nothing finished)."""


def _diff_lines(run_dir: Path) -> int | None:
    patch = run_dir / "diff.patch"
    if not patch.is_file():
        return None
    count = 0
    for line in patch.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith(("+++", "---")):
            continue
        if line.startswith(("+", "-")):
            count += 1
    return count


def run_metrics(
    run_dir: Path, *, score: float | None, passed: bool | None, interventions: int
) -> dict[str, MetricValue]:
    """The catalog metrics one run's artifacts support (others are left out).

    ``repeated_command_max`` needs the ordered command stream, which the run
    artifacts do not keep for every harness, so it is never filled here — a
    criterion on it reads as not computable instead of silently passing.
    """
    usage_path = run_dir / "usage.json"
    usage: dict = {}
    if usage_path.is_file():
        usage = json.loads(usage_path.read_text(encoding="utf-8"))
    values: dict[str, MetricValue] = {"interventions": interventions}
    if passed is not None:
        values["objective_passed"] = passed
    if score is not None:
        values["composite"] = float(score)
    total = usage.get("total_tokens")
    if total is None and ("input_tokens" in usage or "output_tokens" in usage):
        total = int(usage.get("input_tokens") or 0) + int(
            usage.get("output_tokens") or 0
        )
    if total is not None:
        values["total_tokens"] = int(total)
    for metric, key in (
        ("cost_usd", "cost_usd"),
        ("duration_min", "time_minutes"),
    ):
        if usage.get(key) is not None:
            values[metric] = float(usage[key])
    if usage.get("steps") is not None:
        values["steps"] = int(usage["steps"])
    files = usage.get("files_modified")
    if files is not None:
        values["files_modified"] = len(files) if isinstance(files, list) else int(files)
    diff = usage.get("diff_lines")
    values_diff = int(diff) if diff is not None else _diff_lines(run_dir)
    if values_diff is not None:
        values["diff_lines"] = values_diff
    return values


def _pool(metric: str, records: list[RunRecord]) -> MetricValue:
    present = [r.metrics[metric] for r in records if metric in r.metrics]
    if not present or len(present) < len(records):
        return None  # a run without the metric makes the arm's value unknown
    if metric == "objective_passed":
        return all(bool(v) for v in present)
    if metric in _POOL_MAX:
        return max(int(v) for v in present if v is not None)
    return round(median([float(v) for v in present if v is not None]), 3)


def criterion_holds(criterion: SuccessCriterion, value: MetricValue) -> bool:
    """Does ``value`` satisfy the criterion? An unknown value never does."""
    if value is None:
        return False
    return evaluate_criterion(criterion, {criterion.metric: value})


def _scope(proposal: Proposal, case_ids: set[str]) -> set[str]:
    """Cases the prediction is about: the suggested ones that ran, else all."""
    suggested = set(proposal.validation.suggested_cases) & case_ids
    return suggested or case_ids


def _case_change(baseline: list[RunRecord], candidate: list[RunRecord]) -> CaseChange:
    """Strict per-case movement, as the experiment matrix reads it.

    A case passes for an arm only when every repetition passed; a repetition
    with no objective verdict leaves the case unchanged rather than guessing.
    """
    if any(r.passed is None for r in baseline + candidate):
        return "unchanged"
    left = all(r.passed for r in baseline)
    right = all(r.passed for r in candidate)
    if left == right:
        return "unchanged"
    return "fixed" if right else "broken"


def _arm_summary(records: list[RunRecord]) -> ArmSummary:
    scores = [
        float(r.metrics["composite"])  # type: ignore[arg-type]
        for r in records
        if r.metrics.get("composite") is not None
    ]
    return ArmSummary(
        runs=len(records),
        passed=sum(1 for r in records if r.passed),
        median_score=median(scores) if scores else None,
    )


def build_outcome(
    proposal: Proposal,
    runs: list[RunRecord],
    *,
    experiment_id: str,
    baseline_label: str,
    candidate_label: str,
    measured_at: datetime,
    executor_model: str = "",
    harness: str = "",
) -> ProposalOutcome:
    """Compare the two arms and decide the verdict (see the module docstring)."""
    by_arm: dict[str, list[RunRecord]] = {baseline_label: [], candidate_label: []}
    for run in runs:
        if run.arm in by_arm:
            by_arm[run.arm].append(run)
    for label, records in by_arm.items():
        if not records:
            raise OutcomeError(f"Arm '{label}' has no finished runs to compare.")

    case_ids = {r.case_id for r in runs if r.arm in by_arm}
    cases: list[CaseOutcome] = []
    for case_id in sorted(case_ids):
        base = [r for r in by_arm[baseline_label] if r.case_id == case_id]
        cand = [r for r in by_arm[candidate_label] if r.case_id == case_id]
        if not base or not cand:
            continue  # a case only one arm reached says nothing about the change
        cases.append(
            CaseOutcome(
                case_id=case_id,
                baseline=_arm_summary(base),
                candidate=_arm_summary(cand),
                change=_case_change(base, cand),
            )
        )
    if not cases:
        raise OutcomeError("No case finished in both arms.")

    scope = _scope(proposal, {c.case_id for c in cases})
    base_scoped = [r for r in by_arm[baseline_label] if r.case_id in scope]
    cand_scoped = [r for r in by_arm[candidate_label] if r.case_id in scope]
    criteria: list[CriterionResult] = []
    for criterion in proposal.validation.success_criteria:
        baseline_value = _pool(criterion.metric, base_scoped)
        observed = _pool(criterion.metric, cand_scoped)
        criteria.append(
            CriterionResult(
                metric=criterion.metric,
                operator=criterion.operator,
                value=criterion.value,
                baseline=baseline_value,
                observed=observed,
                baseline_met=criterion_holds(criterion, baseline_value),
                met=criterion_holds(criterion, observed),
            )
        )

    fixed = [c.case_id for c in cases if c.change == "fixed"]
    broken = [c.case_id for c in cases if c.change == "broken"]
    unchanged = [c.case_id for c in cases if c.change == "unchanged"]
    verdict, reason = _verdict(criteria, fixed, broken)
    return ProposalOutcome(
        measured_at=measured_at,
        experiment_id=experiment_id,
        executor_model=executor_model,
        harness=harness,
        baseline_label=baseline_label,
        candidate_label=candidate_label,
        criteria=criteria,
        cases=cases,
        fixed=fixed,
        broken=broken,
        unchanged=unchanged,
        verdict=verdict,
        reason=reason,
    )


def _verdict(
    criteria: list[CriterionResult], fixed: list[str], broken: list[str]
) -> tuple[OutcomeVerdict, str]:
    if broken:
        return "rejected", f"broke {', '.join(broken)}"
    unknown = [c.metric for c in criteria if c.observed is None or c.baseline is None]
    missed = [c.metric for c in criteria if c.metric not in unknown and not c.met]
    if fixed:
        notes = [f"fixed {', '.join(fixed)}"]
        if missed:
            notes.append(f"missed {', '.join(missed)}")
        if unknown:
            notes.append(f"could not compute {', '.join(unknown)}")
        return "validated", "; ".join(notes)
    # A prediction checked on both arms and missed is a result; a criterion the
    # runs could not compute is only an absence, so it must not hide that miss.
    if missed:
        notes = [f"missed {', '.join(missed)}"]
        if unknown:
            notes.append(f"could not compute {', '.join(unknown)}")
        return "rejected", "; ".join(notes)
    if unknown:
        return "inconclusive", f"could not compute {', '.join(unknown)}"
    newly_met = [c.metric for c in criteria if not c.baseline_met]
    if newly_met:
        return "validated", f"met {', '.join(newly_met)}"
    if not criteria:
        return "inconclusive", "no criteria and no case moved"
    return "inconclusive", "the baseline already met every criterion"

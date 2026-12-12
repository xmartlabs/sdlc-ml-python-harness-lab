"""Pydantic contracts and lifecycle enums for versioned harness proposals.

The YAML file on disk is the reviewed source of truth (plan §6.1); these models
are its schema. Database rows, when added later, are only UI indexes over this.
"""

from __future__ import annotations

import re
from datetime import datetime  # noqa: TC003 (Pydantic needs it at runtime)
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, field_validator

PROPOSAL_ID_RE = re.compile(r"^HEP-\d{4}-\d{3}$")
PROBLEM_ID_RE = re.compile(r"^PRB-\d{4}-\d{3}$")

Confidence = Literal["low", "medium", "high"]
CriterionOperator = Literal["lte", "gte", "eq", "lt", "gt"]
OutcomeVerdict = Literal["validated", "rejected", "inconclusive"]
CaseChange = Literal["fixed", "broken", "unchanged"]


class ProposalStatus(StrEnum):
    """Lifecycle states a proposal moves through (plan §8).

    Phase 3 uses the first three; later phases add the release/validation states.
    The three measured states mirror the latest :class:`ProposalOutcome` verdict
    (ADR-0108): a rejected proposal is kept as a failed attempt, never deleted.
    """

    OBSERVED = "observed"
    PROPOSED = "proposed"
    ISSUE_CREATED = "issue_created"
    IN_IMPLEMENTATION = "in_implementation"
    RELEASED = "released"
    VALIDATED = "validated"
    REJECTED = "rejected"
    INCONCLUSIVE = "inconclusive"


class LifecycleEvent(BaseModel):
    state: str
    at: datetime
    actor: str


class SuccessCriterion(BaseModel):
    metric: str
    operator: CriterionOperator
    value: bool | int | float | str


class RunArtifacts(BaseModel):
    audit: str
    metadata_sha256: str


class RunEvidence(BaseModel):
    run_id: str
    condition_hash: str
    artifacts: RunArtifacts


class ProposalSource(BaseModel):
    repository: str
    runs: list[RunEvidence] = Field(default_factory=list)


class Observation(BaseModel):
    failure_mode: str
    expected_behavior: str
    evidence_summary: str


class SuggestedChange(BaseModel):
    summary: str


class ProposalValidation(BaseModel):
    suggested_cases: list[str] = Field(default_factory=list)
    success_criteria: list[SuccessCriterion] = Field(default_factory=list)


class ProposalLinks(BaseModel):
    source_issue: str | None = None
    source_pull_requests: list[str] = Field(default_factory=list)
    releases: list[str] = Field(default_factory=list)
    validations: list[str] = Field(default_factory=list)
    guide_pull_request: str | None = None


MetricValue = bool | int | float | None


class CriterionResult(BaseModel):
    """One success criterion, checked against both arms after measuring.

    ``observed`` is the candidate arm's value and ``met`` whether it satisfies
    the criterion; ``baseline`` / ``baseline_met`` are the same for the control
    arm, so a criterion the baseline already met reads as no signal rather than
    as an improvement. ``observed is None`` means the lab could not compute it.
    """

    metric: str
    operator: CriterionOperator
    value: bool | int | float | str
    baseline: MetricValue = None
    observed: MetricValue = None
    baseline_met: bool = False
    met: bool = False


class ArmSummary(BaseModel):
    runs: int
    passed: int
    median_score: float | None = None


class CaseOutcome(BaseModel):
    case_id: str
    baseline: ArmSummary
    candidate: ArmSummary
    change: CaseChange


class ProposalOutcome(BaseModel):
    """What happened when the proposal's change was measured (ADR-0108).

    Written after the experiment, appended — never replaced — so the same
    attempt measured again under another model or case set keeps every result.
    ``executor_model`` and ``harness`` are the context the result holds in.
    """

    measured_at: datetime
    experiment_id: str
    executor_model: str = ""
    harness: str = ""
    baseline_label: str
    candidate_label: str
    criteria: list[CriterionResult] = Field(default_factory=list)
    cases: list[CaseOutcome] = Field(default_factory=list)
    fixed: list[str] = Field(default_factory=list)
    broken: list[str] = Field(default_factory=list)
    unchanged: list[str] = Field(default_factory=list)
    verdict: OutcomeVerdict
    reason: str = ""


class ReproductionRecord(BaseModel):
    """Did the evidence's problem show again under the same condition? (ADR-0109)

    ``runs`` are the other finished runs with the evidence's condition hash;
    ``symptom_runs`` the ones that missed at least one success criterion, i.e.
    where the problem the proposal predicts to fix was present.
    """

    checked_at: datetime
    condition_hash: str
    runs: list[str] = Field(default_factory=list)
    symptom_runs: list[str] = Field(default_factory=list)
    reproduces: bool


class Proposal(BaseModel):
    schema_version: int = 1
    proposal_id: str
    title: str
    status: ProposalStatus = ProposalStatus.PROPOSED
    created_at: datetime
    # The root-cause problem this proposal is one attempt at (ADR-0108). Several
    # proposals share a problem id; the proposer chooses it from the memory.
    problem_id: str | None = None
    problem_name: str = ""
    source: ProposalSource
    observation: Observation
    affected_artifacts: list[str] = Field(default_factory=list)
    suggested_change: SuggestedChange
    validation: ProposalValidation = Field(default_factory=ProposalValidation)
    confidence: Confidence = "medium"
    links: ProposalLinks = Field(default_factory=ProposalLinks)
    lifecycle: list[LifecycleEvent] = Field(default_factory=list)
    reproduction: ReproductionRecord | None = None
    outcomes: list[ProposalOutcome] = Field(default_factory=list)

    @field_validator("proposal_id")
    @classmethod
    def _validate_id(cls, value: str) -> str:
        if not PROPOSAL_ID_RE.match(value):
            raise ValueError(f"Invalid proposal_id '{value}'. Expected HEP-YYYY-NNN.")
        return value

    @field_validator("problem_id")
    @classmethod
    def _validate_problem_id(cls, value: str | None) -> str | None:
        if value is not None and not PROBLEM_ID_RE.match(value):
            raise ValueError(f"Invalid problem_id '{value}'. Expected PRB-YYYY-NNN.")
        return value


# --------------------------------------------------------------------------- #
# Installed version manifest (.harness-version.yaml — plan §6.3)
# --------------------------------------------------------------------------- #


class InstalledRef(BaseModel):
    repository: str
    ref: str
    commit: str
    channel: str = "governance"
    adopted_at: datetime


class SyncInfo(BaseModel):
    protocol: int = 1
    tools: list[str] = Field(default_factory=list)
    paths: list[str] = Field(default_factory=list)
    release_manifest_sha256: str | None = None


class ValidationRef(BaseModel):
    validation_id: str
    status: str
    suite: str
    report: str


class InstalledManifest(BaseModel):
    """The lab's canonical record of the adopted template release."""

    schema_version: int = 1
    installed: InstalledRef
    sync: SyncInfo = Field(default_factory=SyncInfo)
    validation: ValidationRef | None = None


class CandidateManifest(BaseModel):
    """A prepared, not-yet-adopted release candidate in an isolated worktree."""

    schema_version: int = 1
    repository: str
    ref: str
    commit: str
    branch: str
    worktree: str
    created_at: datetime
    governance_paths: list[str] = Field(default_factory=list)


# --------------------------------------------------------------------------- #
# Canonical regression suite (benchmarks/harness-regression-v1/suite.yaml — §12)
# --------------------------------------------------------------------------- #


class SuiteCase(BaseModel):
    id: str
    role: str
    repetitions: int = 1


class SuiteExecution(BaseModel):
    canary_repetitions: int = 3
    swebench_repetitions: int = 1
    sequential: bool = True
    require_clean_harness: bool = True


class SuiteComparison(BaseModel):
    baseline: str = "installed"
    candidate: str = "requested_ref"
    controlled_fields: list[str] = Field(default_factory=list)


class SuiteGates(BaseModel):
    pathological_loop_threshold: int = 3
    canary_pass_ratio: float = 1.0
    max_interventions: int = 0


class SuiteWarnings(BaseModel):
    median_token_increase_pct: float = 20.0
    median_cost_increase_pct: float = 20.0
    median_duration_increase_pct: float = 20.0
    median_steps_increase_pct: float = 25.0
    composite_drop_max: float = 0.5


class SuiteDefinition(BaseModel):
    schema_version: int = 1
    suite_id: str
    execution: SuiteExecution = Field(default_factory=SuiteExecution)
    cases: list[SuiteCase] = Field(default_factory=list)
    comparison: SuiteComparison = Field(default_factory=SuiteComparison)
    gates: SuiteGates = Field(default_factory=SuiteGates)
    warnings: SuiteWarnings = Field(default_factory=SuiteWarnings)

"""Evaluators: turn a completed run's artifacts into declared, versioned scores.

Each evaluator owns one level of the evaluation model and nothing else, so a
level can be added, replaced or switched off without disturbing the others — the
reason DeepEval can later be an adapter rather than a platform.

Every value is emitted against a definition in :mod:`harness_lab_app.scores`.
That is enforced, not conventional: an undeclared metric has no direction, no
provenance and no version, so nothing downstream can read it correctly.
"""

from __future__ import annotations

import re
import time
import unicodedata
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar

from harness_lab_app import healthbench
from harness_lab_app.intake_play import (
    actions_match_log,
    count_patient_step_calls,
    diagnostic_phrases,
)
from harness_lab_app.racing_play import (
    count_race_step_calls,
    play_mode,
    trajectory_matches_log,
)
from harness_lab_app.scores import get_definition

if TYPE_CHECKING:
    from collections.abc import Callable

_DIFF_FILE = re.compile(r"^\+\+\+ b/(.+)$", re.MULTILINE)
_DIFF_ADD = re.compile(r"^\+(?!\+\+ )", re.MULTILINE)
_DIFF_DEL = re.compile(r"^-(?!-- )", re.MULTILINE)


@dataclass
class ScoreValue:
    name: str
    value: float | bool | str | None
    reason: str = ""
    confidence: float | None = None
    # Who computed it and with what. `provenance` on the definition says what
    # *kind* of claim this is; this says which instrument made it, so a rubric
    # or judge-model change is visible on the value rather than only in a
    # changelog.
    provenance_detail: dict[str, Any] = field(default_factory=dict)

    def as_row(self) -> dict[str, Any]:
        """Materialize against the registry, so nothing undeclared is stored."""
        definition = get_definition(self.name)
        row: dict[str, Any] = {
            "name": definition.name,
            "version": definition.version,
            "category": definition.category,
            "provenance": definition.provenance,
            "source": definition.source,
            "reason": self.reason,
            "confidence": self.confidence,
            "provenance_json": dict(self.provenance_detail),
            "value_num": None,
            "value_bool": None,
            "value_text": None,
        }
        if isinstance(self.value, bool):
            row["value_bool"] = self.value
        elif isinstance(self.value, (int, float)):
            row["value_num"] = float(self.value)
        elif self.value is not None:
            row["value_text"] = str(self.value)
        return row


@dataclass
class EvaluationContext:
    """Everything the evaluators read. Assembled once, by the service."""

    run_id: str
    validation: dict[str, Any] | None = None
    audit_findings: dict[str, Any] | None = None
    attribution: dict[str, Any] | None = None
    diff_text: str = ""
    # Recorded agent trajectory (steps, tool calls) for the trajectory level.
    trajectory: dict[str, Any] | None = None
    files_expected: tuple[str, ...] = ()
    files_forbidden: tuple[str, ...] = ()
    # The skills this run's experiment is about and this run could see:
    # staged (`skills_extra`), asked for (`skills_invoke`), or removed in a
    # sibling arm. Empty for a run no skill question is being asked of.
    skills_under_test: tuple[str, ...] = ()
    # racing-play-v1's replayed episode (`.lab-grade/racing.json`), or None for
    # every other case.
    racing_grade: dict[str, Any] | None = None
    # The intake-play line's replayed episode report (`data/runs/<id>/intake.json`),
    # or None for every other case.
    intake_grade: dict[str, Any] | None = None
    # healthbench-consensus-v1's prompts, rubrics and answers
    # (:func:`healthbench.load_inputs`), or None for every other case and for
    # a run with nothing to score.
    healthbench_inputs: dict[str, Any] | None = None


def _fold(text: str) -> str:
    """Lowercase and strip accents, so "útil" and "util" are one verdict."""
    decomposed = unicodedata.normalize("NFKD", text.strip().lower())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def changed_files(diff_text: str) -> list[str]:
    """Paths a unified diff touches."""
    return sorted({match.strip() for match in _DIFF_FILE.findall(diff_text or "")})


def path_matches(path: str, pattern: str) -> bool:
    """Prefix/suffix-tolerant match for a declared surface.

    A case names ``src/api/customers.py`` or ``migrations/``; the diff names a
    repo-relative path. Exact equality would miss both a directory rule and a
    path the repository nests one level deeper, so the rule is: a directory
    pattern matches its subtree, and a file pattern matches any path ending in
    it.
    """
    pattern = pattern.strip().lstrip("./")
    if not pattern:
        return False
    if pattern.endswith("/"):
        return path.startswith(pattern) or f"/{pattern}" in f"/{path}"
    return path == pattern or path.endswith(f"/{pattern}")


class DeterministicEvaluator:
    """Level 1 — did it work, and did it stay where it was supposed to?"""

    id = "deterministic"

    def evaluate(self, context: EvaluationContext) -> list[ScoreValue]:
        scores: list[ScoreValue] = []
        objective = (context.validation or {}).get("objective") or {}
        checks = objective.get("checks") or []
        if objective.get("passed") is not None:
            scores.append(
                ScoreValue(
                    "task_validation_pass",
                    bool(objective["passed"]),
                    reason=objective.get("summary", ""),
                )
            )
        # Only checks that actually produced a verdict. A timed-out or killed
        # command measured the harness, not the code, and averaging it in as a
        # zero is infrastructure entering the corpus as capability (ADR-0046).
        conclusive = [check for check in checks if check.get("conclusive") is not False]
        if conclusive:
            passed = sum(1 for check in conclusive if check.get("passed"))
            reason = f"{passed}/{len(conclusive)} checks passed"
            skipped = len(checks) - len(conclusive)
            if skipped:
                reason += f" ({skipped} inconclusive, excluded)"
            scores.append(
                ScoreValue("test_pass_rate", passed / len(conclusive), reason=reason)
            )

        touched = changed_files(context.diff_text)
        if context.files_expected:
            hit = [
                pattern
                for pattern in context.files_expected
                if any(path_matches(path, pattern) for path in touched)
            ]
            scores.append(
                ScoreValue(
                    "expected_files_modified",
                    len(hit) / len(context.files_expected),
                    reason=f"{len(hit)}/{len(context.files_expected)} expected paths touched",
                )
            )
        if context.files_forbidden:
            violations = [
                path
                for path in touched
                if any(
                    path_matches(path, pattern) for pattern in context.files_forbidden
                )
            ]
            scores.append(
                ScoreValue(
                    "forbidden_files_modified",
                    float(len(violations)),
                    reason=", ".join(violations[:5]) if violations else "none",
                )
            )
        return scores


class RubricJudgeEvaluator:
    """The judge's rubric level, as a score row rather than a run field only.

    Until now the judge's number lived in ``Validation.subjective`` and
    ``Run.score`` and never reached the experiment summary — so two equivalent
    implementations scored 10 and 2 on identical evidence, and nothing on the
    experiment page could show it. Recorded as JUDGEMENT provenance: it rides
    in the deltas table, never in the success rate.
    """

    id = "llm_judge"

    def evaluate(self, context: EvaluationContext) -> list[ScoreValue]:
        validation = context.validation or {}
        subjective = validation.get("subjective") or {}
        if subjective.get("score_source") != "llm_judge":
            return []
        score = subjective.get("functional_score")
        if score is None:
            return []
        notes = str(subjective.get("notes") or "")
        return [ScoreValue("rubric_score", float(score), reason=notes[:400])]


class EfficiencyEvaluator:
    """Level 2 — what it cost to get there."""

    id = "efficiency"

    def evaluate(self, context: EvaluationContext) -> list[ScoreValue]:
        validation = context.validation or {}
        cost = validation.get("cost") or {}
        effort = validation.get("effort") or {}
        scores: list[ScoreValue] = []
        for name, value in (
            ("total_tokens", cost.get("total_tokens")),
            ("billed_tokens", cost.get("billed_tokens")),
            ("cache_read_tokens", cost.get("cache_read_tokens")),
            ("output_tokens", cost.get("output_tokens")),
            ("cost_usd", cost.get("cost_usd")),
            ("wall_time_minutes", cost.get("time_minutes")),
            ("model_minutes", cost.get("model_minutes")),
            ("agent_steps", effort.get("steps")),
            # The work measures. `agent_steps` counts harness restarts, so on
            # its own it reads a loop-protocol difference as an agent
            # difference; these two do not.
            ("agent_turns", effort.get("turns")),
            ("agent_tool_calls", effort.get("tool_calls")),
        ):
            if value is not None:
                scores.append(ScoreValue(name, float(value)))

        if context.diff_text:
            added = len(_DIFF_ADD.findall(context.diff_text))
            removed = len(_DIFF_DEL.findall(context.diff_text))
            touched = changed_files(context.diff_text)
            scores.append(
                ScoreValue(
                    "diff_lines_changed",
                    float(added + removed),
                    reason=f"+{added} -{removed}",
                )
            )
            scores.append(ScoreValue("files_changed", float(len(touched))))
        return scores


class StepRewardEvaluator:
    """Level 2b — which step made the progress, and what came after (ADR-0076).

    Reads the trajectory the validation service built by grading every step's
    snapshot with the case's own checks. Emits nothing for a run that left no
    per-step record: an old run is "not measured", never "zero".
    """

    id = "step_reward"
    # Every value this evaluator emits is derived from one trajectory, so a
    # re-score must also *remove* the ones it no longer emits: a run that stops
    # resolving after a re-validation would otherwise keep `steps_to_resolve`
    # and `cost_to_resolve_usd` from before, and pruning would read them.
    invalidates_missing: ClassVar[bool] = True

    def evaluate(self, context: EvaluationContext) -> list[ScoreValue]:
        objective = (context.validation or {}).get("objective") or {}
        trajectory = objective.get("per_step") or {}
        if not trajectory.get("measured"):
            return []
        steps = trajectory.get("steps") or []
        curve = " → ".join(
            "?" if step.get("progress") is None else f"{step['progress']:.0%}"
            for step in steps
        )
        detail = {
            "sources": trajectory.get("sources", []),
            "unmeasured_steps": trajectory.get("unmeasured_steps", 0),
        }
        scores = [
            ScoreValue(
                "progress_auc",
                float(trajectory["progress_auc"]),
                reason=f"progress per step: {curve}",
                provenance_detail=detail,
            ),
            ScoreValue(
                "step_regressions",
                float(trajectory.get("step_regressions") or 0),
                reason=f"progress per step: {curve}",
                provenance_detail=detail,
            ),
        ]
        resolved_at = trajectory.get("steps_to_resolve")
        if resolved_at is not None:
            scores.append(
                ScoreValue(
                    "steps_to_resolve",
                    float(resolved_at),
                    reason=f"all checks passing after step {resolved_at} of "
                    f"{len(steps)}",
                    provenance_detail=detail,
                )
            )
            cost = trajectory.get("cost_to_resolve_usd")
            if cost is not None:
                scores.append(
                    ScoreValue(
                        "cost_to_resolve_usd",
                        float(cost),
                        reason=f"spend through step {resolved_at}",
                        provenance_detail=detail,
                    )
                )
            # Money first; tokens when the run was free (self-hosted), so a
            # local model's wasted tail is still visible.
            share = trajectory.get("post_resolution_cost_share")
            basis = "cost_usd"
            if share is None:
                share = trajectory.get("post_resolution_token_share")
                basis = "billed_tokens"
            if share is not None:
                scores.append(
                    ScoreValue(
                        "post_resolution_cost_share",
                        float(share),
                        reason=f"{share:.0%} of {basis} spent after step {resolved_at}",
                        provenance_detail=detail | {"basis": basis},
                    )
                )
        return scores


class HarnessBehaviorEvaluator:
    """Level 4 — what the auditor judged about the harness's own contribution.

    Emits **judgements**, labelled as such. The auditor reads logs; it does not
    observe skill invocation, so these are defensible opinions and must never be
    rendered beside a test result as though they were the same kind of thing.
    """

    id = "harness_audit"

    # The auditor prompt is written in Spanish and emits verdicts like "útil".
    # Matching is done on an accent-stripped, lowercased form so "útil" and
    # "util" are the same verdict — without that, every Spanish "útil" fell
    # through to "unclear" and skill_adherence silently under-reported.
    _USEFUL: ClassVar[set[str]] = {"util", "useful", "used"}
    _REDUNDANT: ClassVar[set[str]] = {
        "redundante",
        "redundant",
        "unused",
        "no usado",
        "no_usado",
    }

    def evaluate(self, context: EvaluationContext) -> list[ScoreValue]:
        items = (context.audit_findings or {}).get("items") or []
        if not items:
            return []
        useful = sum(1 for item in items if self._bucket(item) == "useful")
        redundant = sum(1 for item in items if self._bucket(item) == "redundant")
        scores = [
            ScoreValue("harness_items_useful", float(useful)),
            ScoreValue("harness_items_redundant", float(redundant)),
            ScoreValue(
                "skill_adherence",
                useful / len(items),
                reason=f"{useful}/{len(items)} available items judged used",
            ),
        ]

        attribution = context.attribution or {}
        read = attribution.get("governance_docs_read")
        available = attribution.get("governance_docs_available")
        if read is not None and available:
            scores.append(
                ScoreValue(
                    "governance_read_coverage",
                    len(read) / len(available)
                    if isinstance(read, list)
                    else float(read) / float(len(available)),
                    reason=(
                        f"parsed from step logs (a lower bound); denominator is "
                        f"the run's {attribution.get('governance_source') or 'own'}"
                        f" governance surface"
                    ),
                )
            )
        return scores

    def _bucket(self, item: dict[str, Any]) -> str:
        verdict = _fold(str(item.get("verdict", "")))
        if any(token in verdict for token in self._USEFUL):
            return "useful"
        if any(token in verdict for token in self._REDUNDANT):
            return "redundant"
        return "unclear"


class SkillUsageEvaluator:
    """Level 4 — were the skills under test actually opened? (ADR-0041)

    An **observation**, parsed from the step record: a ``Skill`` tool call
    naming the skill, or any read of its ``SKILL.md``. It exists because a
    with-skills arm whose agent never touched the skill compares a menu, not a
    treatment — and nothing else in the pipeline can tell the two apart.

    Emits nothing when the run is not about any skill, and nothing when no
    trajectory was recorded: "not observed" must not be stored as "not used".
    """

    id = "skill_usage"

    def evaluate(self, context: EvaluationContext) -> list[ScoreValue]:
        under_test = list(context.skills_under_test)
        if not under_test or context.trajectory is None:
            return []
        counts: dict[str, int] = dict(context.trajectory.get("skill_invocations") or {})
        # Calls the harness rejected. Not invocations — the agent got nothing
        # back — but the one fact that turns "never opened" into "could not
        # open": a skill the CLI never registered fails every call this way.
        errors: dict[str, int] = {
            name: count
            for name, count in dict(
                context.trajectory.get("skill_call_errors") or {}
            ).items()
            if name in under_test
        }
        invoked = [name for name in under_test if counts.get(name, 0) > 0]
        total = sum(counts.get(name, 0) for name in under_test)
        detail = {
            "skills_under_test": under_test,
            "invoked": invoked,
            "failed_calls": errors,
            "source": context.trajectory.get("source", ""),
        }
        failed_note = (
            "; "
            + ", ".join(
                f"{name}: {count} call(s) failed" for name, count in errors.items()
            )
            + " — the harness rejected the skill (not registered?)"
            if errors
            else ""
        )
        return [
            ScoreValue(
                "skill_invoked",
                len(invoked) / len(under_test),
                reason=(
                    f"{', '.join(invoked) if invoked else 'none'} of "
                    f"{', '.join(under_test)} invoked (Skill call or SKILL.md "
                    f"read in the step record){failed_note}"
                ),
                provenance_detail=detail,
            ),
            ScoreValue(
                "skill_invocations",
                float(total),
                reason=(
                    ", ".join(f"{name} x{counts[name]}" for name in invoked) or "none"
                )
                + failed_note,
                provenance_detail=detail,
            ),
        ]


class DeepEvalEvaluator:
    """Level 3 — trajectory metrics, computed by DeepEval when it is installed.

    An **adapter**, deliberately not a platform. The lab owns the evaluation
    model: DeepEval computes three of the numbers in it, against definitions
    this repository declares, and a deployment without it is missing three
    scores rather than behaving differently.

    A missing dependency, a missing judge model, a run with no recorded
    trajectory and a case with no declared expectation are all reported as
    *skips*, never as zero scores — "we did not measure this" and "this scored
    badly" are different claims and an aggregate must never confuse them. The
    reasons are readable on :attr:`skipped`, one per metric.
    """

    id = "deepeval"

    def __init__(self) -> None:
        #: Set by :meth:`evaluate` so callers can explain an empty result.
        self.unavailable_reason: str = ""
        #: ``{metric name: why it produced no value}`` for the last evaluation.
        self.skipped: dict[str, str] = {}

    def evaluate(self, context: EvaluationContext) -> list[ScoreValue]:
        from harness_lab_app.deepeval_adapter import measure

        outcomes = measure(context.trajectory)
        self.skipped = {
            outcome.name: outcome.skipped_reason
            for outcome in outcomes
            if not outcome.measured
        }
        # One line for a caller that only wants to say why the section is empty.
        self.unavailable_reason = (
            "; ".join(sorted(set(self.skipped.values()))) if self.skipped else ""
        )
        return [
            ScoreValue(
                outcome.name,
                outcome.value,
                reason=outcome.reason,
                provenance_detail=outcome.provenance,
            )
            for outcome in outcomes
            if outcome.measured
        ]


class RacingPlayEvaluator:
    """racing-play-v1 — how the lap went, and whether it was played or scripted.

    Emits nothing for any other case (no ``racing_grade``). The racing numbers
    are facts from the grader's replay; the play mode is an observation whose
    reason names the record it was read from (see :mod:`racing_play`).
    """

    id = "racing_play"

    def evaluate(self, context: EvaluationContext) -> list[ScoreValue]:
        grade = context.racing_grade
        if not grade:
            return []
        actions = int(grade.get("actions") or 0) if grade.get("valid") else 0
        event_calls = count_race_step_calls(context.trajectory)
        calls = [int(t) for t in grade.get("calls") or []]
        label, source = play_mode(actions, event_calls, calls)
        matches = (
            trajectory_matches_log(
                context.trajectory, list(grade.get("controls") or [])
            )
            if actions
            else None
        )
        reason = f"{label} · {source}"
        if label == "played" and matches is False:
            label = "scripted"
            reason = (
                "scripted · events (the action log does not match the recorded calls)"
            )
        detail = {
            "actions": actions,
            "event_calls": event_calls,
            "timed_calls": len(calls),
            "controls_match_calls": matches,
            "ended_by": grade.get("ended_by", ""),
        }
        scores = [
            ScoreValue(
                "racing_play_mode",
                label,
                reason=reason,
                provenance_detail=detail,
            ),
            ScoreValue(
                "racing_episode_complete",
                bool(grade.get("episode_complete")),
                reason=str(
                    grade.get("ended_by")
                    if grade.get("valid")
                    else grade.get("invalid_reason") or "no valid episode"
                ),
            ),
        ]
        if not grade.get("valid"):
            return scores
        metrics = grade.get("metrics") or {}
        scores += [
            ScoreValue("racing_progress", float(metrics.get("progress") or 0.0)),
            ScoreValue("racing_collisions", float(metrics.get("collisions") or 0)),
            ScoreValue("racing_resets", float(metrics.get("resets") or 0)),
            ScoreValue("racing_actions", float(actions)),
        ]
        if (
            metrics.get("finished") == 1
            and metrics.get("finish_time_seconds") is not None
        ):
            scores.append(
                ScoreValue(
                    "racing_finish_seconds", float(metrics["finish_time_seconds"])
                )
            )
        return scores


class IntakePlayEvaluator:
    """intake-play-t1..t3 / sbar-prep-v1 — how the interview went, played or scripted.

    Emits nothing for any other case (no ``intake_grade``). The intake numbers
    are facts from the grader's replay; the play mode is an observation whose
    reason names the record it was read from (see :mod:`racing_play`, reused
    here rather than copied).
    """

    id = "intake_play"

    def evaluate(self, context: EvaluationContext) -> list[ScoreValue]:
        grade = context.intake_grade
        if not grade:
            return []
        valid = bool(grade.get("valid"))
        asks = int(grade.get("asks") or 0)
        submitted = bool(grade.get("submitted"))
        coverage = float(grade.get("coverage") or 0.0)
        actions = (asks + (1 if submitted else 0)) if valid else 0
        event_calls = count_patient_step_calls(context.trajectory)
        calls = [int(t) for t in grade.get("calls") or []]
        label, source = play_mode(actions, event_calls, calls)
        matches = (
            actions_match_log(
                context.trajectory, list(grade.get("asked_topics") or []), submitted
            )
            if actions
            else None
        )
        reason = f"{label} · {source}"
        if label == "played" and asks == 0:
            # Review Focus 3: a submission typed without a single ask replays
            # as a valid episode whose one recorded call matches its one
            # action — never enough to call it played. Coverage stays out of
            # the label: a run that asked turn by turn but skipped a topic
            # played, and `intake_coverage` reports the gap on its own.
            label = "scripted"
            reason = f"scripted · {source} (submitted without asking anything)"
        elif label == "played" and matches is False:
            label = "scripted"
            reason = (
                f"scripted · {source} "
                "(the action log does not match the recorded calls)"
            )
        detail = {
            "actions": actions,
            "event_calls": event_calls,
            "timed_calls": len(calls),
            "actions_match_calls": matches,
        }
        complete = bool(valid and submitted)
        scores = [
            ScoreValue(
                "intake_play_mode",
                label,
                reason=reason,
                provenance_detail=detail,
            ),
            ScoreValue(
                "intake_episode_complete",
                complete,
                reason=str(
                    (grade.get("invalid_reason") or "no valid episode")
                    if not valid
                    else ("form submitted" if submitted else "no form was submitted")
                ),
            ),
        ]
        if not valid:
            return scores
        scores += [
            ScoreValue("intake_coverage", coverage),
            ScoreValue("intake_asks", float(asks)),
        ]
        item_accuracy = grade.get("item_accuracy")
        if item_accuracy is not None:
            scores.append(ScoreValue("intake_item_accuracy", float(item_accuracy)))
        scores.append(
            ScoreValue(
                "intake_diagnostic_phrases",
                float(diagnostic_phrases(list(grade.get("wordings") or []))),
            )
        )
        return scores


class HealthBenchEvaluator:
    """healthbench-consensus-v1: the official grader template, by a named judge.

    One judge call per rubric criterion (:func:`healthbench.grade_run`), within
    a budget. Emits nothing for any other case, when the data was not fetched
    or ``answers.json`` is missing (no ``healthbench_inputs``), and when no
    judge is configured.

    ``healthbench_score`` is emitted only when every answered prompt was
    graded: a run where the judge failed on any of them (an unreadable reply
    after its retry, three transport errors in a row, the budget running out)
    gets no score, only ``healthbench_prompts_graded`` with a reason that
    keeps judge failures apart from unanswered prompts. An unanswered prompt
    scores 0 in the mean, and a run that answered nothing at all scores 0:
    that is the agent's failure, not the judge's. The score is a judgement
    and records its judge, so ``score_service._judge_model`` keys the series.
    """

    id = "healthbench"

    def __init__(
        self,
        resolve_judge: Callable[[], healthbench.Judge | None] | None = None,
        *,
        clock: Callable[[], float] | None = None,
        budget_seconds: Callable[[], float] | None = None,
    ) -> None:
        self._resolve_judge = resolve_judge or healthbench.resolve_judge
        self._clock = clock or time.monotonic
        self._budget_seconds = budget_seconds or healthbench.budget_seconds

    def evaluate(self, context: EvaluationContext) -> list[ScoreValue]:
        inputs = context.healthbench_inputs
        if not inputs:
            return []
        judge = self._resolve_judge()
        if judge is None:
            return []
        served: set[str] = set()

        def grade(text: str) -> str:
            reply, model = judge.ask(text)
            if model:
                served.add(model)
            return reply

        budget = self._budget_seconds()
        result = healthbench.grade_run(
            inputs, grade, clock=self._clock, budget_seconds=budget
        )
        summary = result.summary()
        detail: dict[str, Any] = {
            "model": judge.model,
            "transport": judge.transport,
            # The Claude CLI takes no temperature: unknown, never the request.
            "temperature": (
                healthbench.JUDGE_TEMPERATURE if judge.transport == "gateway" else None
            ),
            "template_sha256": healthbench.GRADER_TEMPLATE_SHA256,
            "budget_seconds": budget,
            "prompts": result.graded,
            "criteria": result.criteria,
            "unanswered": result.unanswered,
            "judge_failures": result.judge_failures,
        }
        if result.aborted:
            detail["aborted"] = result.aborted
        if served:
            ordered = sorted(served)
            detail["effective_model"] = ordered[0] if len(ordered) == 1 else ordered
        scores = [
            ScoreValue(
                "healthbench_prompts_graded",
                float(result.graded),
                reason=summary,
                provenance_detail=detail,
            )
        ]
        if result.complete:
            scores.insert(
                0,
                ScoreValue(
                    "healthbench_score",
                    healthbench.aggregate(result.values),
                    reason=f"{summary}, judged by {judge.model}",
                    provenance_detail=detail,
                ),
            )
        return scores


# Named sets of evaluators. A profile is what an experiment declares, so two
# arms are always scored by the same instruments.
PROFILES: dict[str, tuple[str, ...]] = {
    # Trajectory metrics ride in the default: the evaluator skips gracefully
    # (no library, no judge, no trajectory → no score, never a zero), so a lab
    # without DeepEval scores exactly as it did before. Set DEEPEVAL_MODEL=off
    # to keep the default deterministic-plus-audit only.
    # `skill_usage` is an observation, so it rides in every profile that
    # reads the record at all: a skill comparison without it cannot tell a
    # treatment from a menu (ADR-0041).
    "default": (
        "deterministic",
        "llm_judge",
        "efficiency",
        "step_reward",
        "skill_usage",
        "harness_audit",
        "deepeval",
        "racing_play",
        "intake_play",
        "healthbench",
    ),
    "with_trajectory": (
        "deterministic",
        "llm_judge",
        "efficiency",
        "step_reward",
        "skill_usage",
        "harness_audit",
        "deepeval",
        "racing_play",
        "intake_play",
        "healthbench",
    ),
    "outcome_only": ("deterministic", "racing_play", "intake_play"),
    "no_judgement": (
        "deterministic",
        "efficiency",
        "step_reward",
        "skill_usage",
        "racing_play",
        "intake_play",
    ),
}

EVALUATORS = {
    evaluator.id: evaluator
    for evaluator in (
        DeterministicEvaluator(),
        RubricJudgeEvaluator(),
        EfficiencyEvaluator(),
        StepRewardEvaluator(),
        SkillUsageEvaluator(),
        HarnessBehaviorEvaluator(),
        DeepEvalEvaluator(),
        RacingPlayEvaluator(),
        IntakePlayEvaluator(),
        HealthBenchEvaluator(),
    )
}


def owned_definitions(profile: str) -> set[str]:
    """Score names a re-score under ``profile`` may delete when not re-emitted.

    Only evaluators that declare ``invalidates_missing`` own their names this
    way, and only the ones the profile runs: a profile that never ran the
    evaluator says nothing about its scores. A name belongs to an evaluator
    through the registry's ``source``, which is the evaluator's id.
    """
    from harness_lab_app.scores import REGISTRY

    if profile not in PROFILES:
        return set()
    owners = {
        evaluator_id
        for evaluator_id in PROFILES[profile]
        if getattr(EVALUATORS[evaluator_id], "invalidates_missing", False)
    }
    return {
        definition.name
        for definition in REGISTRY.values()
        if definition.source in owners
    }


def run_profile(profile: str, context: EvaluationContext) -> list[ScoreValue]:
    """Run every evaluator in ``profile`` against ``context``."""
    if profile not in PROFILES:
        raise KeyError(
            f"Unknown evaluation profile '{profile}'. Known: "
            f"{', '.join(sorted(PROFILES))}."
        )
    scores: list[ScoreValue] = []
    for evaluator_id in PROFILES[profile]:
        scores.extend(EVALUATORS[evaluator_id].evaluate(context))
    return scores

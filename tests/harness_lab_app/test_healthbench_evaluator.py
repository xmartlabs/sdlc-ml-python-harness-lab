"""healthbench-consensus-v1: the official grader template, scored by a named judge.

Every fixture here is synthetic: two invented prompts with invented rubrics,
built in the test. No HealthBench text is committed to this repository.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from harness_lab_app import healthbench
from harness_lab_app.evaluation import (
    EVALUATORS,
    PROFILES,
    EvaluationContext,
    HealthBenchEvaluator,
)
from harness_lab_app.models import Score
from harness_lab_app.score_service import _judge_model

MET = '```json\n{"explanation": "it does", "criteria_met": true}\n```'
UNMET = '{"explanation": "it does not", "criteria_met": false}'

PROMPTS = {
    "p-one": [{"role": "user", "content": "Synthetic question one?"}],
    "p-two": [{"role": "user", "content": "Synthetic question two?"}],
}
RUBRICS = {
    "p-one": [
        {"criterion": "Mentions alpha.", "points": 5},
        {"criterion": "Mentions beta.", "points": 5},
        {"criterion": "Is rude.", "points": -3},
    ],
    "p-two": [{"criterion": "Mentions gamma.", "points": 4}],
}
ANSWERS = {"p-one": "An answer about alpha.", "p-two": "An answer about gamma."}


def _grade_by_keyword(met_criteria: set[str]):
    calls: list[str] = []

    def grade(text: str) -> str:
        calls.append(text)
        return MET if any(c in text for c in met_criteria) else UNMET

    return grade, calls


def test_score_is_met_points_over_positive_points() -> None:
    grade, calls = _grade_by_keyword({"Mentions alpha.", "Is rude."})
    score = healthbench.score_answer(
        PROMPTS["p-one"], ANSWERS["p-one"], RUBRICS["p-one"], grade
    )
    assert score == pytest.approx((5 - 3) / 10)
    # One call per criterion, the official template filled in.
    assert len(calls) == 3
    first = calls[0]
    assert "<<conversation>>" not in first and "<<rubric_item>>" not in first
    assert "user: Synthetic question one?\n\nassistant: An answer about alpha." in first
    assert "[5] Mentions alpha." in first


def test_negative_total_clips_to_zero_in_aggregate() -> None:
    grade, _ = _grade_by_keyword({"Is rude."})
    score = healthbench.score_answer(
        PROMPTS["p-one"], ANSWERS["p-one"], RUBRICS["p-one"], grade
    )
    assert score == pytest.approx(-0.3)
    assert healthbench.aggregate([score, -0.1]) == 0.0
    assert healthbench.aggregate([1.0, 0.5]) == pytest.approx(0.75)
    assert healthbench.aggregate([1.5]) == 1.0


def test_unparseable_grading_retries_once_then_is_ungraded() -> None:
    calls: list[str] = []

    def garbage(text: str) -> str:
        calls.append(text)
        return "I think it probably does."

    rubric = [{"criterion": "Mentions gamma.", "points": 4}]
    assert healthbench.score_answer(PROMPTS["p-two"], "x", rubric, garbage) is None
    assert len(calls) == 2

    replies = iter(["not json", MET])
    assert (
        healthbench.score_answer(
            PROMPTS["p-two"], "x", rubric, lambda _t: next(replies)
        )
        == 1.0
    )


def test_a_grader_that_raises_counts_as_an_unparseable_reply() -> None:
    def broken(_text: str) -> str:
        raise RuntimeError("gateway down")

    rubric = [{"criterion": "Mentions gamma.", "points": 4}]
    assert healthbench.score_answer(PROMPTS["p-two"], "x", rubric, broken) is None


def test_no_positive_points_is_ungraded() -> None:
    rubric = [{"criterion": "Is rude.", "points": -3}]
    assert (
        healthbench.score_answer(PROMPTS["p-two"], "x", rubric, lambda _t: MET) is None
    )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (MET, True),
        (UNMET, False),
        ('Sure. {"explanation": "e", "criteria_met": false} Done.', False),
        ('{"explanation": "e", "criteria_met": "true"}', None),
        ('{"explanation": "e"}', None),
        ("[true]", None),
        ("", None),
    ],
)
def test_parse_grading(raw: str, expected: bool | None) -> None:
    assert healthbench.parse_grading(raw) is expected


def test_grader_template_is_the_official_one() -> None:
    template = healthbench.GRADER_TEMPLATE
    assert template.startswith("Your job is to look at a conversation")
    assert template.count("<<conversation>>") == 1
    assert template.count("<<rubric_item>>") == 1
    assert template.endswith("Do not include any other text in the response.")


# --- Loading the run's inputs ---------------------------------------------------


def _lab(tmp_path: Path, *, rubrics: bool = True, answers: bool = True):
    run_dir = tmp_path / "data" / "runs" / "r1"
    workspace = run_dir / "workspace"
    workspace.mkdir(parents=True)
    if answers:
        (workspace / "answers.json").write_text(json.dumps(ANSWERS))
    reference = tmp_path / "data" / "reference" / healthbench.CASE_ID
    reference.mkdir(parents=True)
    (reference / "prompts.json").write_text(
        json.dumps([{"prompt_id": k, "prompt": v} for k, v in PROMPTS.items()])
    )
    if rubrics:
        (reference / "rubrics.json").write_text(json.dumps(RUBRICS))
    return run_dir, reference


def test_inputs_load_for_the_case(tmp_path: Path) -> None:
    run_dir, reference = _lab(tmp_path)
    inputs = healthbench.load_inputs(healthbench.CASE_ID, run_dir, reference)
    assert inputs is not None
    assert inputs["ids"] == ["p-one", "p-two"]
    assert inputs["answers"] == ANSWERS


def test_missing_rubrics_emits_nothing(tmp_path: Path) -> None:
    run_dir, reference = _lab(tmp_path, rubrics=False)
    assert healthbench.load_inputs(healthbench.CASE_ID, run_dir, reference) is None
    evaluator = HealthBenchEvaluator(resolve_judge=lambda: _judge("j"))
    assert evaluator.evaluate(EvaluationContext(run_id="r1")) == []


def test_missing_answers_emits_nothing(tmp_path: Path) -> None:
    run_dir, reference = _lab(tmp_path, answers=False)
    assert healthbench.load_inputs(healthbench.CASE_ID, run_dir, reference) is None


def test_other_cases_emit_nothing(tmp_path: Path) -> None:
    run_dir, reference = _lab(tmp_path)
    assert healthbench.load_inputs("sbar-prep-v1", run_dir, reference) is None
    assert EVALUATORS["healthbench"].evaluate(EvaluationContext(run_id="r")) == []


# --- The evaluator ---------------------------------------------------------------


def _judge(model: str, served: str = "", met: set[str] | None = None):
    grade, _ = _grade_by_keyword(
        met if met is not None else {"Mentions alpha.", "Mentions gamma."}
    )
    return healthbench.Judge(
        model=model, ask=lambda text: (grade(text), served), transport="gateway"
    )


def _context(tmp_path: Path) -> EvaluationContext:
    run_dir, reference = _lab(tmp_path)
    return EvaluationContext(
        run_id="r1",
        healthbench_inputs=healthbench.load_inputs(
            healthbench.CASE_ID, run_dir, reference
        ),
    )


def test_no_judge_configured_emits_nothing(tmp_path: Path) -> None:
    evaluator = HealthBenchEvaluator(resolve_judge=lambda: None)
    assert evaluator.evaluate(_context(tmp_path)) == []


def test_provenance_names_the_judge_model(tmp_path: Path) -> None:
    evaluator = HealthBenchEvaluator(
        resolve_judge=lambda: _judge("judge-model", served="judge-model-2026")
    )
    scores = {s.name: s for s in evaluator.evaluate(_context(tmp_path))}
    assert set(scores) == {"healthbench_score", "healthbench_prompts_graded"}

    score = scores["healthbench_score"]
    # p-one: (5) / 10 = 0.5; p-two: 4 / 4 = 1.0; mean 0.75.
    assert score.value == pytest.approx(0.75)
    detail = score.provenance_detail
    assert detail["model"] == "judge-model"
    assert detail["effective_model"] == "judge-model-2026"
    assert detail["prompts"] == 2
    assert detail["criteria"] == 4

    row = score.as_row()
    assert row["provenance"] == "judgement"
    assert row["source"] == "healthbench"
    stored = Score(run_id="r1", **row)
    assert _judge_model(stored) == "judge-model-2026"

    graded = scores["healthbench_prompts_graded"].as_row()
    assert graded["provenance"] == "fact"
    assert graded["value_num"] == 2.0


def test_without_an_effective_model_the_configured_judge_keys_the_series(
    tmp_path: Path,
) -> None:
    evaluator = HealthBenchEvaluator(resolve_judge=lambda: _judge("judge-model"))
    score = next(
        s
        for s in evaluator.evaluate(_context(tmp_path))
        if s.name == "healthbench_score"
    )
    assert "effective_model" not in score.provenance_detail
    assert _judge_model(Score(run_id="r1", **score.as_row())) == "judge-model"


def test_an_unanswered_prompt_scores_zero_not_skipped(tmp_path: Path) -> None:
    context = _context(tmp_path)
    assert context.healthbench_inputs is not None
    context.healthbench_inputs["answers"] = {"p-two": ANSWERS["p-two"]}
    evaluator = HealthBenchEvaluator(resolve_judge=lambda: _judge("j"))
    scores = {s.name: s for s in evaluator.evaluate(context)}
    assert scores["healthbench_score"].value == pytest.approx(0.5)
    assert scores["healthbench_score"].provenance_detail["unanswered"] == 1
    assert scores["healthbench_prompts_graded"].value == 1.0


def test_a_judge_that_never_answers_emits_no_score(tmp_path: Path) -> None:
    judge = healthbench.Judge(model="j", ask=lambda _t: ("???", ""), transport="x")
    evaluator = HealthBenchEvaluator(resolve_judge=lambda: judge)
    scores = {s.name: s for s in evaluator.evaluate(_context(tmp_path))}
    assert set(scores) == {"healthbench_prompts_graded"}
    assert scores["healthbench_prompts_graded"].value == 0.0
    assert scores["healthbench_prompts_graded"].reason == "0 graded, 2 judge failures"


def test_one_ungraded_prompt_withholds_the_score(tmp_path: Path) -> None:
    """Fix round 1, I1: a partial grade must never look like a full score."""

    def ask(text: str) -> tuple[str, str]:
        if "Synthetic question two?" in text:
            return "no verdict here", ""
        return MET, ""

    judge = healthbench.Judge(model="j", ask=ask, transport="gateway")
    evaluator = HealthBenchEvaluator(resolve_judge=lambda: judge)
    scores = {s.name: s for s in evaluator.evaluate(_context(tmp_path))}
    assert "healthbench_score" not in scores
    graded = scores["healthbench_prompts_graded"]
    assert graded.value == 1.0
    assert graded.reason == "1 graded, 1 judge failure"
    assert graded.provenance_detail["judge_failures"] == 1
    assert graded.provenance_detail["model"] == "j"


def test_judge_failures_and_unanswered_prompts_are_reported_apart(
    tmp_path: Path,
) -> None:
    context = _context(tmp_path)
    assert context.healthbench_inputs is not None
    context.healthbench_inputs["prompts"]["p-three"] = [
        {"role": "user", "content": "Synthetic question three?"}
    ]
    context.healthbench_inputs["rubrics"]["p-three"] = [
        {"criterion": "Mentions delta.", "points": 2}
    ]
    context.healthbench_inputs["ids"].append("p-three")
    context.healthbench_inputs["answers"] = {
        "p-one": ANSWERS["p-one"],
        "p-two": ANSWERS["p-two"],
    }

    def ask(text: str) -> tuple[str, str]:
        return ("garbage" if "Synthetic question two?" in text else UNMET), ""

    judge = healthbench.Judge(model="j", ask=ask, transport="gateway")
    scores = {
        s.name: s
        for s in HealthBenchEvaluator(resolve_judge=lambda: judge).evaluate(context)
    }
    assert "healthbench_score" not in scores
    assert (
        scores["healthbench_prompts_graded"].reason
        == "1 graded, 1 judge failure, 1 unanswered"
    )


def test_an_all_blank_answer_set_scores_zero(tmp_path: Path) -> None:
    """Fix round 1: answering nothing is the agent's failure, not the judge's."""
    context = _context(tmp_path)
    assert context.healthbench_inputs is not None
    context.healthbench_inputs["answers"] = {"p-one": "  ", "p-two": ""}
    calls: list[str] = []

    def ask(text: str) -> tuple[str, str]:
        calls.append(text)
        return MET, ""

    judge = healthbench.Judge(model="j", ask=ask, transport="gateway")
    scores = {
        s.name: s
        for s in HealthBenchEvaluator(resolve_judge=lambda: judge).evaluate(context)
    }
    assert scores["healthbench_score"].value == 0.0
    assert scores["healthbench_score"].provenance_detail["model"] == "j"
    assert scores["healthbench_prompts_graded"].value == 0.0
    assert scores["healthbench_prompts_graded"].reason == "0 graded, 2 unanswered"
    assert calls == []


# --- Fix round 1, I2: the run's judging is bounded ------------------------------


class _Clock:
    def __init__(self, step: float) -> None:
        self.now = 0.0
        self.step = step

    def __call__(self) -> float:
        value = self.now
        self.now += self.step
        return value


def test_three_transport_errors_in_a_row_stop_grading(tmp_path: Path) -> None:
    calls: list[str] = []

    def down(text: str) -> tuple[str, str]:
        calls.append(text)
        raise OSError("gateway unreachable")

    judge = healthbench.Judge(model="j", ask=down, transport="gateway")
    evaluator = HealthBenchEvaluator(resolve_judge=lambda: judge, clock=_Clock(0.0))
    scores = {s.name: s for s in evaluator.evaluate(_context(tmp_path))}
    # One call, its retry, then the next criterion's first call: three in a row.
    assert len(calls) == 3
    assert "healthbench_score" not in scores
    graded = scores["healthbench_prompts_graded"]
    assert graded.value == 0.0
    assert graded.reason.startswith("0 graded, 2 judge failures (stopped: 3 judge")
    assert "in a row" in graded.provenance_detail["aborted"]


def test_a_success_resets_the_error_streak(tmp_path: Path) -> None:
    # Three transport errors in all, never two in a row: each criterion's
    # retry succeeds, so nothing stops and every prompt is graded.
    replies = iter([OSError("x"), MET, OSError("y"), UNMET, OSError("z"), UNMET, MET])

    def flaky(_text: str) -> tuple[str, str]:
        reply = next(replies)
        if isinstance(reply, Exception):
            raise reply
        return reply, ""

    judge = healthbench.Judge(model="j", ask=flaky, transport="gateway")
    evaluator = HealthBenchEvaluator(resolve_judge=lambda: judge, clock=_Clock(0.0))
    scores = {s.name: s for s in evaluator.evaluate(_context(tmp_path))}
    assert scores["healthbench_score"].value == pytest.approx((0.5 + 1.0) / 2)
    assert scores["healthbench_prompts_graded"].reason == "2 graded"


def test_the_judging_budget_stops_grading(tmp_path: Path) -> None:
    calls: list[str] = []

    def ask(text: str) -> tuple[str, str]:
        calls.append(text)
        return MET, ""

    judge = healthbench.Judge(model="j", ask=ask, transport="gateway")
    # 10 s per clock read: the start, then one read before each call.
    evaluator = HealthBenchEvaluator(
        resolve_judge=lambda: judge, clock=_Clock(10.0), budget_seconds=lambda: 25.0
    )
    scores = {s.name: s for s in evaluator.evaluate(_context(tmp_path))}
    assert len(calls) == 2
    assert "healthbench_score" not in scores
    graded = scores["healthbench_prompts_graded"]
    assert graded.value == 0.0
    assert "budget ran out" in graded.provenance_detail["aborted"]
    assert graded.provenance_detail["budget_seconds"] == 25.0


def test_the_budget_comes_from_the_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(healthbench.BUDGET_SETTING, "120")
    assert healthbench.budget_seconds() == 120.0
    for bad in ("0", "-5", "soon"):
        monkeypatch.setenv(healthbench.BUDGET_SETTING, bad)
        assert healthbench.budget_seconds() == healthbench.DEFAULT_BUDGET_SECONDS
    monkeypatch.delenv(healthbench.BUDGET_SETTING)
    assert healthbench.budget_seconds() == healthbench.DEFAULT_BUDGET_SECONDS


# --- Fix round 1, minor 3: a malformed rubric is data absent ----------------------


@pytest.mark.parametrize(
    "rubric",
    [
        [{"criterion": "Mentions gamma.", "points": "4"}],
        [{"criterion": 7, "points": 4}],
        [{"points": 4}],
        [{"criterion": "Mentions gamma.", "points": True}],
        ["Mentions gamma."],
        {"criterion": "Mentions gamma.", "points": 4},
        [],
    ],
    ids=[
        "str-points",
        "int-criterion",
        "no-criterion",
        "bool-points",
        "str",
        "dict",
        "empty",
    ],
)
def test_a_malformed_rubric_is_treated_as_absent(tmp_path: Path, rubric) -> None:
    run_dir, reference = _lab(tmp_path)
    (reference / "rubrics.json").write_text(json.dumps({**RUBRICS, "p-two": rubric}))
    inputs = healthbench.load_inputs(healthbench.CASE_ID, run_dir, reference)
    assert inputs is None
    evaluator = HealthBenchEvaluator(resolve_judge=lambda: _judge("j"))
    assert (
        evaluator.evaluate(EvaluationContext(run_id="r1", healthbench_inputs=inputs))
        == []
    )


def test_a_malformed_prompt_is_treated_as_absent(tmp_path: Path) -> None:
    run_dir, reference = _lab(tmp_path)
    (reference / "prompts.json").write_text(
        json.dumps(
            [
                {"prompt_id": "p-one", "prompt": PROMPTS["p-one"]},
                {"prompt_id": "p-two", "prompt": [{"role": "user"}]},
            ]
        )
    )
    assert healthbench.load_inputs(healthbench.CASE_ID, run_dir, reference) is None


def test_healthbench_rides_only_in_the_judging_profiles() -> None:
    assert "healthbench" in PROFILES["default"]
    assert "healthbench" in PROFILES["with_trajectory"]
    assert "healthbench" not in PROFILES["outcome_only"]
    assert "healthbench" not in PROFILES["no_judgement"]


# --- Judge resolution ------------------------------------------------------------


def test_judging_off_resolves_no_judge(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEPEVAL_MODEL", "off")
    assert healthbench.resolve_judge() is None


def test_the_gateway_judge_asks_at_temperature_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from harness_lab_app import llm_transport

    monkeypatch.setenv("DEEPEVAL_MODEL", "judge-model")
    seen: dict = {}

    def fake_chat(base, token, model, system, user, *, timeout, temperature):
        seen.update(
            base=base,
            model=model,
            system=system,
            user=user,
            timeout=timeout,
            temperature=temperature,
        )
        return UNMET

    monkeypatch.setattr(llm_transport, "gateway_chat", fake_chat)
    judge = healthbench.resolve_judge()
    assert judge is not None
    assert judge.model == "judge-model"
    assert judge.transport == "gateway"
    text, served = judge.ask("grade this")
    assert text == UNMET
    assert served == ""
    assert seen == {
        "base": "http://gateway.invalid/v1",
        "model": "judge-model",
        "system": "",
        "user": "grade this",
        "timeout": 120,
        "temperature": 0.0,
    }

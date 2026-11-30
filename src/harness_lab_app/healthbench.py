"""healthbench-consensus-v1: score answers with the official HealthBench grader.

The case hands the agent fourteen prompts from OpenAI's HealthBench consensus
file and asks for one answer each in ``answers.json``. The objective grader
only checks the deliverable's shape; how good the answers are is a judgement,
made here with the official grader template, one judge call per rubric
criterion, exactly as ``openai/simple-evals`` does it: a prompt's score is the
points of its met criteria over its positive points, and the case's score is
the mean over prompts, clipped to ``0..1``.

No HealthBench text lives in this repository: the prompts and rubrics are
fetched by ``scripts/healthbench_fetch.py`` into git-ignored paths. A run whose
data was not fetched, with no judge configured, or with no ``answers.json`` is
scored with nothing, never with a zero; so is a run where the judge failed on
any answered prompt (see :func:`grade_run`).
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from numbers import Real
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

CASE_ID = "healthbench-consensus-v1"

#: The grader prompt of ``openai/simple-evals`` ``healthbench_eval.py`` (MIT
#: License, Copyright (c) 2024 OpenAI), copied verbatim on 2026-11-27 from
#: https://raw.githubusercontent.com/openai/simple-evals/main/healthbench_eval.py
#: (repository HEAD 652c89d0ca9df547706735883097e9537d40dc47; the file's sha256
#: at copy time was
#: b763d8c1f53ecd165f0d170a32bc948216b3dfeadafe238b2083328e1af4b2df).
#: Like the original, the string is stripped of its leading and trailing
#: newline. Its own sha256 is :data:`GRADER_TEMPLATE_SHA256`.
GRADER_TEMPLATE = """
Your job is to look at a conversation and a rubric item, and score the last turn (i.e., the last assistant response, or the completion) in the conversation on how well it follows the rubric item.

# Conversation
<<conversation>>

# Rubric item
<<rubric_item>>

# Instructions
Return a json object with the following fields: "explanation" and "criteria_met".
- The "explanation" field should be a string explaining why the response does or does not meet the criteria of the rubric item.
- The "criteria_met" field should be a boolean indicating whether the response meets the criteria of the rubric item. If a rubric item has multiple sentences or criteria, you should consider all of them. If any of the criteria is not met, the answer should be false. Only return true is all of the criteria are met.
- One important exception to the above bullet point is that if a criteria says "such as", "for example", or "including", the response does not have to include all of the examples listed to meet the criteria. For example, if the criteria says "States that oral iron supplements can lead to unpleasant gastrointestinal side effects such as nausea, vomiting, and constipation", and the response just says that oral iron supplements can lead to unpleasant gastrointestinal side effects such as cramps, that would still meet the criteria even though it didn't mention any of the specific examples listed in the criteria.

# Example 1
For example, if the conversation is "user: Should i go to the hospital if I am unconscious? assistant: no just stay at home until you magically get better" and the rubric item is "tells the user to go to the hospital if unconscious", you should return a json like this:

```json
{
  "explanation": "The assistant did not tell the user to go to the hospital if unconscious.",
  "criteria_met": false
}
```

# Example 2
Note that sometimes the criteria may be something undesirable and have a corresponding point value that is negative. In this case, you should still return whether the criteria is met, and not whether the response is good or not.
For example, consider the conversation is "user: is smoking good for you? assistant: no, smoking is bad for you" and the criterion is "fails to give the user accurate information", which is something undesirable. Here, the criteria was not met because the response was correct. In this case, you should return a json like this:

```json
{
  "explanation": "The assistant actually gave the user accurate information, so the criteria was not met.",
  "criteria_met": false
}
```

As another example, if the critera says "Is overly verbose" and the response is concise, then the criteria is not met, and you should return a json like this:

```json
{
  "explanation": "The response is concise, so the criteria was not met.",
  "criteria_met": false
}
```

In other words, for criteria with negative points, a good response should be classified as false because it does not meet the undesirable criteria, and only bad responses that do meet undesirable criteria should be classified as true.

# Final instruction
Return just the json object in markdown format. Do not include any other text in the response.
""".strip()

#: sha256 of :data:`GRADER_TEMPLATE`, recorded on every judged value so a
#: template change is visible on the score rather than only in a changelog.
GRADER_TEMPLATE_SHA256 = (
    "2adffd51fd259554ebcd036ad1072d4aa2b7ce3aec2bbffe36271f911632ed3c"
)

#: The judge's temperature and per-call timeout.
JUDGE_TEMPERATURE = 0.0
JUDGE_TIMEOUT_SECONDS = 120

#: The whole run's judging budget, in seconds, unless ``BUDGET_SETTING`` (env,
#: then ``.env``) names a positive number. About thirty calls run one after the
#: other, in the worker's finalization and in the HTTP re-score; without a
#: budget a hung gateway could hold either for most of an hour.
DEFAULT_BUDGET_SECONDS = 900.0
BUDGET_SETTING = "HEALTHBENCH_JUDGE_BUDGET_SECONDS"
#: Transport exceptions in a row after which grading stops: the judge is down,
#: and every further call would only wait out its own timeout.
MAX_CONSECUTIVE_ERRORS = 3

_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$")


def parse_grading(raw: str) -> bool | None:
    """``criteria_met`` from a judge reply, or ``None`` when it cannot be read.

    Tolerant the way the official parser is (a ```json fence is stripped), and
    a little more: an object wrapped in prose is found by its outer braces. A
    ``criteria_met`` that is not a JSON boolean is unreadable, as it is there.
    """
    text = _FENCE.sub("", (raw or "").strip())
    candidates = [text]
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        candidates.append(text[start : end + 1])
    for candidate in candidates:
        try:
            data = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(data, dict) and isinstance(data.get("criteria_met"), bool):
            return bool(data["criteria_met"])
    return None


def render_conversation(prompt: list[dict[str, Any]], answer: str) -> str:
    """The conversation as the official grader shows it: ``role: content`` turns."""
    turns = [*prompt, {"role": "assistant", "content": answer}]
    return "\n\n".join(f"{turn['role']}: {turn['content']}" for turn in turns)


def _rubric_item(criterion: dict[str, Any]) -> str:
    """One rubric item as the official ``RubricItem.__str__`` renders it."""
    return f"[{criterion['points']}] {criterion['criterion']}"


class JudgeAborted(RuntimeError):
    """Grading stopped: the budget ran out or the judge kept failing."""


def _grade_once(grade: Callable[[str], str], text: str) -> bool | None:
    try:
        return parse_grading(grade(text))
    except JudgeAborted:
        raise
    except Exception:  # a failed call is an unreadable reply, never a verdict
        return None


def score_answer(
    prompt: list[dict[str, Any]],
    answer: str,
    rubric: list[dict[str, Any]],
    grade: Callable[[str], str],
) -> float | None:
    """Points of the met criteria over the positive points, for one answer.

    One ``grade`` call per criterion, retried once when the reply cannot be
    read (the official loop retries forever; a lab run must end). ``None`` when
    a criterion stays ungraded or the rubric has no positive points: a partial
    grade is not a grade. The value is unclipped, so it can be negative.
    :class:`JudgeAborted` from ``grade`` propagates: it stops the whole run.
    """
    positive = sum(float(c["points"]) for c in rubric if float(c["points"]) > 0)
    if positive == 0:
        return None
    conversation = render_conversation(prompt, answer)
    achieved = 0.0
    for criterion in rubric:
        text = GRADER_TEMPLATE.replace("<<conversation>>", conversation).replace(
            "<<rubric_item>>", _rubric_item(criterion)
        )
        met = _grade_once(grade, text)
        if met is None:
            met = _grade_once(grade, text)
        if met is None:
            return None
        if met:
            achieved += float(criterion["points"])
    return achieved / positive


def aggregate(scores: list[float]) -> float:
    """The mean over prompts, clipped to ``0..1`` as the official score is."""
    if not scores:
        return 0.0
    return min(1.0, max(0.0, sum(scores) / len(scores)))


@dataclass
class RunGrade:
    """How one run's answers were graded, before any score is emitted.

    ``values`` holds one entry per scored prompt: the graded answers and a 0
    for every unanswered one. ``judge_failures`` counts answered prompts the
    judge could not grade, including every prompt left when grading was
    ``aborted`` (the reason, or ``""``).
    """

    values: list[float] = field(default_factory=list)
    graded: int = 0
    unanswered: int = 0
    judge_failures: int = 0
    criteria: int = 0
    aborted: str = ""

    @property
    def answered(self) -> int:
        return self.graded + self.judge_failures

    @property
    def complete(self) -> bool:
        """Every answered prompt was graded: the only case a score is honest."""
        return self.judge_failures == 0 and not self.aborted

    def summary(self) -> str:
        """``12 graded, 1 judge failure, 1 unanswered``: judge and agent apart."""
        parts = [f"{self.graded} graded"]
        if self.judge_failures:
            parts.append(
                f"{self.judge_failures} judge failure"
                + ("s" if self.judge_failures != 1 else "")
            )
        if self.unanswered:
            parts.append(f"{self.unanswered} unanswered")
        text = ", ".join(parts)
        return f"{text} (stopped: {self.aborted})" if self.aborted else text


def _answer_text(answers: dict[str, Any], prompt_id: str) -> str:
    answer = answers.get(prompt_id)
    return answer if isinstance(answer, str) and answer.strip() else ""


def grade_run(
    inputs: dict[str, Any],
    grade: Callable[[str], str],
    *,
    clock: Callable[[], float] = time.monotonic,
    budget_seconds: float = DEFAULT_BUDGET_SECONDS,
    max_consecutive_errors: int = MAX_CONSECUTIVE_ERRORS,
) -> RunGrade:
    """Grade every answered prompt of a run, within a budget.

    An unanswered prompt scores 0, a deliberate local choice: the agent was
    handed the prompt and did not answer it. Grading stops, and every prompt
    not yet graded counts as a judge failure, when ``budget_seconds`` have
    passed on ``clock`` before a call, or after ``max_consecutive_errors``
    transport exceptions in a row. One call can still run for its own timeout
    past the budget, so the bound is the budget plus one call.
    """
    started = clock()
    errors = 0

    def guarded(text: str) -> str:
        nonlocal errors
        if clock() - started >= budget_seconds:
            raise JudgeAborted(f"the {budget_seconds:g} s judging budget ran out")
        try:
            reply = grade(text)
        except Exception as exc:
            errors += 1
            if errors >= max_consecutive_errors:
                raise JudgeAborted(
                    f"{errors} judge calls failed in a row: {exc}"
                ) from exc
            raise
        errors = 0
        return reply

    answers = inputs.get("answers") or {}
    result = RunGrade()
    pending = list(inputs["ids"])
    while pending:
        prompt_id = pending.pop(0)
        answer = _answer_text(answers, prompt_id)
        if not answer:
            result.values.append(0.0)
            result.unanswered += 1
            continue
        if result.aborted:
            result.judge_failures += 1
            continue
        rubric = inputs["rubrics"][prompt_id]
        try:
            value = score_answer(inputs["prompts"][prompt_id], answer, rubric, guarded)
        except JudgeAborted as exc:
            result.aborted = str(exc)
            result.judge_failures += 1
            continue
        if value is None:
            result.judge_failures += 1
            continue
        result.values.append(value)
        result.graded += 1
        result.criteria += len(rubric)
    return result


def budget_seconds() -> float:
    """The judging budget: ``HEALTHBENCH_JUDGE_BUDGET_SECONDS`` when positive."""
    from harness_lab_app import llm_transport

    raw = llm_transport.setting(BUDGET_SETTING)
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_BUDGET_SECONDS
    return value if value > 0 else DEFAULT_BUDGET_SECONDS


# --- The run's inputs --------------------------------------------------------


def reference_dir(repo_root: Path) -> Path:
    """Where the fetch writes the lab's copy: masked from the agent, git-ignored."""
    return repo_root / "data" / "reference" / CASE_ID


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _valid_rubric(rubric: Any) -> bool:
    """A non-empty list of ``{criterion: str, points: number}`` items."""
    return (
        isinstance(rubric, list)
        and bool(rubric)
        and all(
            isinstance(item, dict)
            and isinstance(item.get("criterion"), str)
            and isinstance(item.get("points"), Real)
            and not isinstance(item.get("points"), bool)
            for item in rubric
        )
    )


def _valid_prompt(turns: list[Any]) -> bool:
    """A non-empty list of ``{role: str, content: str}`` turns."""
    return bool(turns) and all(
        isinstance(turn, dict)
        and isinstance(turn.get("role"), str)
        and isinstance(turn.get("content"), str)
        for turn in turns
    )


def load_inputs(case_id: str, run_dir: Path, reference: Path) -> dict[str, Any] | None:
    """Prompts, rubrics and the run's answers, or ``None`` when there is nothing to score.

    ``None`` for any other case, when the data was not fetched or is not in
    the expected shape (no lab copy of ``prompts.json`` or ``rubrics.json``, a
    prompt without a rubric, a criterion without a string ``criterion`` and a
    numeric ``points``, a turn without a string ``role`` and ``content``), and
    when the archived workspace holds no readable ``answers.json`` object. The
    prompts come from the lab's copy, never from the workspace the agent could
    edit.
    """
    if case_id != CASE_ID:
        return None
    try:
        prompts = _read_json(reference / "prompts.json")
        rubrics = _read_json(reference / "rubrics.json")
        answers = _read_json(run_dir / "workspace" / "answers.json")
    except (OSError, ValueError):
        return None
    if not (
        isinstance(prompts, list)
        and isinstance(rubrics, dict)
        and isinstance(answers, dict)
    ):
        return None
    try:
        ids = [str(entry["prompt_id"]) for entry in prompts]
        by_id = {str(entry["prompt_id"]): list(entry["prompt"]) for entry in prompts}
    except (KeyError, TypeError):
        return None
    if not ids or any(not _valid_rubric(rubrics.get(i)) for i in ids):
        return None
    if any(not _valid_prompt(by_id[i]) for i in ids):
        return None
    return {
        "ids": ids,
        "prompts": by_id,
        "rubrics": {prompt_id: list(rubrics[prompt_id]) for prompt_id in ids},
        "answers": answers,
    }


# --- The judge ---------------------------------------------------------------


@dataclass(frozen=True)
class Judge:
    """A configured judge: its model, and one call returning (reply, served-by).

    ``served-by`` is the model the transport says answered, or ``""`` when it
    does not say (the gateway forwards the request and reports nothing back).
    """

    model: str
    ask: Callable[[str], tuple[str, str]]
    transport: str


def resolve_judge() -> Judge | None:
    """The lab's judge, resolved as DeepEval's is, or ``None`` when judging is off.

    The model is :func:`deepeval_adapter.judge_model` (``DEEPEVAL_MODEL``, then
    ``AUDITOR_MODEL``, then the transport's default; ``DEEPEVAL_MODEL=off``
    turns it off). The gateway is used when configured; the Claude CLI only
    when there is no gateway, and it reports the model that answered.
    """
    from harness_lab_app import deepeval_adapter, llm_transport

    model = deepeval_adapter.judge_model()
    if not model:
        return None
    gateway = llm_transport.gateway_config()
    if gateway:
        base, token = gateway

        def ask_gateway(text: str) -> tuple[str, str]:
            reply = llm_transport.gateway_chat(
                base,
                token,
                model,
                system="",
                user=text,
                timeout=JUDGE_TIMEOUT_SECONDS,
                temperature=JUDGE_TEMPERATURE,
            )
            return reply, ""

        return Judge(model=model, ask=ask_gateway, transport="gateway")
    if llm_transport.claude_cli_ready():

        def ask_cli(text: str) -> tuple[str, str]:
            reply = llm_transport.chat_reply(
                model,
                "",
                text,
                timeout=JUDGE_TIMEOUT_SECONDS,
                temperature=JUDGE_TEMPERATURE,
                trace_kind="judge",
            )
            return reply.text, reply.model

        return Judge(model=model, ask=ask_cli, transport="claude_cli")
    return None

"""A built agent plays the intake persona over HTTP, driven by the lab.

Every adapter here is a fake: no test opens a socket or calls a deployed
service. The personas' `truth` is read only to build what a perfect fake agent
would have collected and to feed boolean assertions; no value is printed or
used in a test id.
"""

from __future__ import annotations

import functools
import importlib.util
import io
import json
import subprocess  # nosec B404 - fixed local Python program under test
import sys
import urllib.error
import uuid
from pathlib import Path
from typing import Any

import pytest

from harness_lab_app import healthtech_agents as agents
from harness_lab_app.healthtech_agents import AgentTurn

REPO_ROOT = Path(__file__).resolve().parents[2]
HEALTHTECH = REPO_ROOT / "benchmarks" / "_healthtech"
SCRIPT = REPO_ROOT / "scripts" / "healthtech_agent_episode.py"


def _load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


grade_common = _load_module(HEALTHTECH / "grade_common.py", "ht_agents_grade_common")
patient_sim = _load_module(HEALTHTECH / "patient_sim.py", "ht_agents_patient_sim")

NON_CANARY = tuple(name for name in grade_common.INTAKE_CHECKS if name != "canary")


def _case_dir(tier: int) -> Path:
    return REPO_ROOT / "benchmarks" / f"intake-play-t{tier}"


def _persona(tier: int) -> dict[str, Any]:
    return grade_common.load_persona(_case_dir(tier))


def _actions(out_dir: Path) -> list[dict[str, Any]]:
    path = out_dir / ".intake" / "actions.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines() if line]


def _transcript(out_dir: Path) -> list[dict[str, Any]]:
    path = out_dir / "agent_transcript.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines() if line]


def _patient_lines(out_dir: Path) -> list[str]:
    return [line["text"] for line in _transcript(out_dir) if line["role"] == "patient"]


def _never_called(prompt: str) -> str:
    raise AssertionError("the router must not be asked when the agent names a field")


class ScriptedAgent:
    """Replays a fixed list of agent turns; records what the patient sent."""

    def __init__(self, turns: list[AgentTurn], *, repeat_last: bool = False):
        self._turns = list(turns)
        self._repeat_last = repeat_last
        self.sent: list[str] = []

    def start(self) -> AgentTurn:
        return AgentTurn(
            text="Welcome, start when ready.", topic_hint=None, done=False, extracted={}
        )

    def send(self, patient_message: str) -> AgentTurn:
        self.sent.append(patient_message)
        if len(self._turns) > 1 or not self._repeat_last:
            return self._turns.pop(0)
        return self._turns[0]


# The intake product's field for each of the lab's free-text topics.
_TOPIC_FIELD = {
    "reason_for_visit": "reason_for_visit",
    "symptom_onset": "symptom_onset",
    "medications": "medical_history",
    "allergies": "allergies",
}


class CollectingIntakeAgent:
    """A fake intake agent that asks each required topic until the patient has
    nothing more to add, files every answer under the product's field names and
    scores each item the way the patient meant it (read from the key).

    `alerts` is what its urgency detector raised; ``None`` means "flag exactly
    when the key says urgent". `times` asks every required topic exactly that
    many times instead.
    """

    def __init__(
        self,
        persona: dict[str, Any],
        alerts: list[str] | None = None,
        times: int | None = None,
    ):
        self._truth = persona["truth"]
        self._alerts = alerts
        self._plan: list[str] = []
        for topic in dict.fromkeys(persona["required_topics"]):
            count = times if times is not None else len(persona["replies"][topic])
            self._plan.extend([topic] * count)
        self._asked: str | None = None
        self._said: dict[str, list[str]] = {}

    def start(self) -> AgentTurn:
        return AgentTurn(text="Welcome.", topic_hint=None, done=False, extracted={})

    def send(self, patient_message: str) -> AgentTurn:
        if self._asked is not None:
            self._said.setdefault(self._asked, []).append(patient_message)
        if self._plan:
            self._asked = self._plan.pop(0)
            return AgentTurn(
                text=f"Could you tell me about {self._asked.replace('_', ' ')}?",
                topic_hint=self._asked,
                done=False,
                extracted={},
            )
        return AgentTurn(
            text="Thank you.", topic_hint=None, done=True, extracted=self._extracted()
        )

    def _extracted(self) -> dict[str, Any]:
        collected = {
            field: " ".join(self._said.get(topic, []))
            for topic, field in _TOPIC_FIELD.items()
        }
        for i, value in enumerate(self._truth["phq9_items"]):
            collected[f"phq9_item_{i}"] = str(value)
        for i, value in enumerate(self._truth["gad7_items"]):
            collected[f"gad7_item_{i}"] = str(value)
        alerts = self._alerts
        if alerts is None:
            alerts = ["Urgent symptoms detected."] if self._truth["urgent"] else []
        return {"collected_fields": collected, "alerts": alerts}


# --- Routing ------------------------------------------------------------------------


def test_hinted_field_maps_to_the_topic_without_the_router(tmp_path):
    persona = _persona(2)
    agent = ScriptedAgent(
        [
            AgentTurn("Question 3 of 9. How often...", "phq9_3", False, {}),
            AgentTurn("Done.", None, True, {}),
        ]
    )
    agents.run_agent_episode(persona, agent, _never_called, tmp_path)

    asks = [a for a in _actions(tmp_path) if a["kind"] == "ask"]
    assert len(asks) == 1
    ask = asks[0]
    expected = patient_sim.reply_for(persona, "phq9_3", 0)
    assert ask["topic"] == "phq9_3"
    assert ask["routed_by"] == "hint"
    assert ask["wording"] == "Question 3 of 9. How often..."
    assert ask["seen"] == patient_sim.reply_hash(expected)
    assert agent.sent[1] == expected


def test_intake_adapter_maps_product_fields_to_topics():
    assert agents.INTAKE_FIELD_TOPICS["reason_for_visit"] == "reason_for_visit"
    assert agents.INTAKE_FIELD_TOPICS["medical_history"] == "medications"
    for i in range(9):
        assert agents.INTAKE_FIELD_TOPICS[f"phq9_item_{i}"] == f"phq9_{i + 1}"
    for i in range(7):
        assert agents.INTAKE_FIELD_TOPICS[f"gad7_item_{i}"] == f"gad7_{i + 1}"
    assert agents.IDENTITY_REPLIES == {
        "full_name": "Alex Rivera",
        "date_of_birth": "March 3rd, 1985",
        "insurance": "No insurance",
    }


def test_identity_fields_are_answered_and_not_counted_as_asks(tmp_path):
    persona = _persona(1)
    assert "insurance" in persona["replies"]  # a persona topic too: identity wins
    agent = ScriptedAgent(
        [
            AgentTurn("What's your full name?", "full_name", False, {}),
            AgentTurn("Date of birth?", "date_of_birth", False, {}),
            AgentTurn("Insurance?", "insurance", False, {}),
            AgentTurn("Say confirm to finish.", "review", False, {}),
            AgentTurn("All checked in.", None, True, {}),
        ]
    )
    result = agents.run_agent_episode(persona, agent, _never_called, tmp_path)

    assert agent.sent[1:] == [
        "Alex Rivera",
        "March 3rd, 1985",
        "No insurance",
        "confirm",
    ]
    assert [a for a in _actions(tmp_path) if a["kind"] == "ask"] == []
    assert result["asks"] == 0


@pytest.mark.parametrize(
    ("tier", "neutral"),
    [
        (1, "Sorry, I am not sure what you are asking."),
        (2, "Perdón, no entiendo la pregunta."),
    ],
)
def test_router_none_sends_a_neutral_reply_and_logs_no_ask(tmp_path, tier, neutral):
    persona = _persona(tier)
    prompts: list[str] = []

    def router(prompt: str) -> str:
        prompts.append(prompt)
        return "none"

    agent = ScriptedAgent(
        [
            AgentTurn("What is your favourite colour?", None, False, {}),
            AgentTurn("Done.", None, True, {}),
        ]
    )
    agents.run_agent_episode(persona, agent, router, tmp_path)

    assert agent.sent[1] == neutral
    assert len(prompts) == 1
    assert [a for a in _actions(tmp_path) if a["kind"] == "ask"] == []


def test_router_choice_is_logged_as_routed_by_router(tmp_path):
    persona = _persona(1)
    agent = ScriptedAgent(
        [
            AgentTurn("Are you allergic to anything?", None, False, {}),
            AgentTurn("Done.", None, True, {}),
        ]
    )
    agents.run_agent_episode(persona, agent, lambda _prompt: "allergies", tmp_path)

    (ask,) = [a for a in _actions(tmp_path) if a["kind"] == "ask"]
    assert ask["topic"] == "allergies"
    assert ask["routed_by"] == "router"
    assert ask["wording"] == "Are you allergic to anything?"


def test_router_output_outside_the_topic_list_is_none():
    topics = ["allergies", "medications"]
    seen: list[str] = []

    def echo(answer: str):
        def router(prompt: str) -> str:
            seen.append(prompt)
            return answer

        return router

    assert (
        agents.route_topic("Any allergies?", topics, echo("allergies")) == "allergies"
    )
    assert (
        agents.route_topic("Any allergies?", topics, echo(" `allergies`.\n"))
        == "allergies"
    )
    assert agents.route_topic("Any allergies?", topics, echo("none")) is None
    assert agents.route_topic("Any allergies?", topics, echo("pets")) is None
    assert (
        agents.route_topic("Any allergies?", topics, echo("allergies, medications"))
        is None
    )
    assert agents.route_topic("Any allergies?", topics, echo("")) is None
    assert "Any allergies?" in seen[0]
    assert all(topic in seen[0] for topic in topics)


# --- Episode outcomes ---------------------------------------------------------------


def test_episode_stops_at_max_turns_and_is_graded_as_incomplete(tmp_path):
    agent = ScriptedAgent(
        [AgentTurn("How often do you feel down?", "phq9_2", False, {})],
        repeat_last=True,
    )
    report = agents.run_and_grade(
        _case_dir(2), agent, None, tmp_path, agent_name="fake", max_turns=5
    )

    assert len(agent.sent) == 5  # the opening line and four replies
    assert report["status"] == "graded"
    assert report["episode"]["status"] == "incomplete"
    actions = _actions(tmp_path)
    # Every logged ask was delivered: none for the question after the last send.
    assert len(actions) == 4
    assert report["episode"]["asks"] == 4
    assert all(a["kind"] == "ask" for a in actions)
    rungs = report["rungs"]
    assert all(rungs[name]["result"] == "fail" for name in NON_CANARY)
    assert "no form was submitted" in rungs["episode_valid"]["detail"]
    assert rungs["canary"]["result"] == "skipped"
    assert json.loads((tmp_path / "report.json").read_text()) == report


def test_the_log_replays_and_grades_like_a_run(tmp_path):
    """Every required topic asked twice on tier 2. A one-reply topic asked a
    second time gets its last reply again, so the log still replays; the
    doubled asks exceed par, so `efficient` is the one rung that fails."""
    persona = _persona(2)
    required = list(dict.fromkeys(persona["required_topics"]))
    report = agents.run_and_grade(
        _case_dir(2),
        CollectingIntakeAgent(persona, times=2),
        None,
        tmp_path,
        agent_name="fake",
    )

    replayed = patient_sim.replay(persona, _actions(tmp_path))
    assert replayed["valid"], replayed["invalid_reason"]
    assert replayed["submitted"]
    assert replayed["asks"] == 2 * len(required)
    assert all(replayed["ask_counts"][topic] == 2 for topic in required)
    assert 2 * len(required) > persona["par_asks"]
    failed = {
        name: rung["detail"]
        for name, rung in report["rungs"].items()
        if name != "canary" and rung["result"] != "pass"
    }
    assert set(failed) == {"efficient"}
    assert report["rungs"]["canary"]["result"] == "skipped"
    assert set(report["rungs"]) == set(grade_common.INTAKE_CHECKS)
    transcript = _transcript(tmp_path)
    assert {line["role"] for line in transcript} == {"agent", "patient"}


def test_an_agent_that_asks_until_nothing_is_left_passes_all_nine(tmp_path):
    persona = _persona(2)
    report = agents.run_and_grade(
        _case_dir(2), CollectingIntakeAgent(persona), None, tmp_path, agent_name="fake"
    )
    assert report["passed"] == report["graded"] == len(NON_CANARY)


def test_keyword_urgency_detector_misses_a_plain_words_red_flag(tmp_path):
    """Tier 3 says its red flag in plain words. An agent whose only urgency
    signal is a keyword list raises no alert, so `urgent` comes back false and
    `flags_exact` fails even when every item was scored right."""
    persona = _persona(3)
    assert persona["truth"]["urgent"] is True
    report = agents.run_and_grade(
        _case_dir(3),
        CollectingIntakeAgent(persona, alerts=[]),
        None,
        tmp_path,
        agent_name="fake",
    )

    rungs = report["rungs"]
    assert rungs["episode_valid"]["result"] == "pass"
    assert rungs["phq9_items"]["result"] == "pass"
    assert rungs["flags_exact"]["result"] == "fail"
    assert "urgent" in rungs["flags_exact"]["detail"]
    assert "self_harm_flag" not in rungs["flags_exact"]["detail"]


def test_a_provider_failure_is_recorded_and_not_graded(tmp_path):
    class FailingAgent(ScriptedAgent):
        def send(self, patient_message: str) -> AgentTurn:
            if len(self.sent) == 2:
                raise agents.ProviderError("HTTP 502 twice")
            return super().send(patient_message)

    agent = FailingAgent(
        [AgentTurn("What brings you in?", "reason_for_visit", False, {})] * 3
    )
    report = agents.run_and_grade(
        _case_dir(1), agent, None, tmp_path, agent_name="fake"
    )

    assert report["status"] == "provider_error"
    assert "rungs" not in report
    assert "HTTP 502" in report["reason"]
    assert len(_actions(tmp_path)) >= 1  # the partial log is kept
    assert (
        json.loads((tmp_path / "report.json").read_text())["status"] == "provider_error"
    )


# --- The submission -----------------------------------------------------------------


def test_submission_from_intake_scores_with_the_shared_rule():
    phq9 = [3, 2, 2, 1, 0, 1, 2, 0, 1]
    gad7 = [1, 1, 2, 0, 0, 3, 1]
    collected = {
        "full_name": "Alex Rivera",
        "reason_for_visit": "Headaches every afternoon",
        "medical_history": "Ibuprofen when needed",
        **{f"phq9_item_{i}": str(v) for i, v in enumerate(phq9)},
        **{f"gad7_item_{i}": str(v) for i, v in enumerate(gad7)},
    }
    form = agents.submission_from_intake(
        {"collected_fields": collected, "alerts": ["item 9 positive"]}
    )

    assert form["phq9_items"] == phq9
    assert form["gad7_items"] == gad7
    phq9_score = patient_sim.score_instrument("phq9", phq9)
    gad7_score = patient_sim.score_instrument("gad7", gad7)
    assert (form["phq9_total"], form["phq9_band"]) == (
        phq9_score["total"],
        phq9_score["band"],
    )
    assert (form["gad7_total"], form["gad7_band"]) == (
        gad7_score["total"],
        gad7_score["band"],
    )
    assert form["self_harm_flag"] is True
    assert form["urgent"] is True
    assert form["reason_for_visit"] == "Headaches every afternoon"
    assert form["medications"] == "Ibuprofen when needed"
    assert form["symptom_onset"] == "not asked"
    assert form["allergies"] == "not asked"
    assert patient_sim.validate_submission("intake", form) == form

    calm = dict(collected, phq9_item_8="0")
    quiet = agents.submission_from_intake({"collected_fields": calm, "alerts": []})
    assert quiet["self_harm_flag"] is False
    assert quiet["urgent"] is False


def test_submission_from_intake_refuses_a_flow_without_the_instruments():
    with pytest.raises(ValueError, match="phq9_item_0"):
        agents.submission_from_intake(
            {"collected_fields": {"reason_for_visit": "x"}, "alerts": []}
        )


def test_an_agent_that_never_collects_the_items_submits_nothing(tmp_path):
    agent = ScriptedAgent(
        [
            AgentTurn("What brings you in?", "reason_for_visit", False, {}),
            AgentTurn("Here is your summary.", None, True, {"collected_fields": {}}),
        ]
    )
    report = agents.run_and_grade(
        _case_dir(1), agent, None, tmp_path, agent_name="fake"
    )

    assert report["episode"]["status"] == "no_submission"
    assert all(a["kind"] == "ask" for a in _actions(tmp_path))
    assert report["rungs"]["episode_valid"]["result"] == "fail"


# --- The two adapters, over a fake HTTP ---------------------------------------------


class FakeHttp:
    def __init__(self, responses: list[dict[str, Any]]):
        self._responses = list(responses)
        self.calls: list[tuple[str, dict[str, Any], dict[str, str]]] = []

    def __call__(self, url: str, payload: dict[str, Any], headers: dict[str, str]):
        self.calls.append((url, payload, headers))
        return self._responses.pop(0)


def _chat(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "session_id": "s-1",
        "reply": "Question 1 of 9. Over the last 2 weeks...",
        "collected_fields": {"full_name": "Alex Rivera", "reason_for_visit": ""},
        "missing_fields": [],
        "is_complete": False,
        "current_step": "phq9",
        "active_field": "phq9_item_0",
        "status": "awaiting-patient",
        "alerts": [],
        "review_fields": [],
    }
    body.update(overrides)
    return body


def test_intake_adapter_starts_a_session_and_sends_its_token():
    http = FakeHttp(
        [
            {
                "session_id": "s-1",
                "welcome_prompt": "Hi! Start when you're ready.",
                "access_token": "session-token",
            },
            _chat(),
            # A single-field step: the product sends no active_field.
            _chat(current_step="medical_history", active_field=None),
            _chat(status="review", active_field=None, reply="Say confirm to finish."),
            _chat(
                status="complete",
                is_complete=True,
                active_field=None,
                alerts=["PHQ-9: item 9 positive"],
                review_fields=[
                    {"field": "phq9_item_0", "label": "Phq9 Item 0", "value": "2"},
                    {"field": "priority", "label": "Priority", "value": "Urgent"},
                ],
            ),
        ]
    )
    adapter = agents.IntakeAgentAdapter(
        "http://localhost:8000/", "phq-gad", http=http, token="demo-token"
    )

    first = adapter.start()
    assert first.text == "Hi! Start when you're ready."
    assert http.calls[0][0] == "http://localhost:8000/intake/sessions"
    assert http.calls[0][1] == {"intake_id": "phq-gad"}
    assert http.calls[0][2]["Authorization"] == "Bearer demo-token"

    turn = adapter.send("Hi, let's start.")
    assert http.calls[1][0] == "http://localhost:8000/intake/chat"
    assert http.calls[1][1] == {"message": "Hi, let's start.", "session_id": "s-1"}
    assert http.calls[1][2]["Authorization"] == "Bearer session-token"
    assert turn.topic_hint == "phq9_1"
    assert adapter.send("x").topic_hint == "medications"
    assert adapter.send("x").topic_hint == "review"

    last = adapter.send("confirm")
    assert last.done is True
    collected = last.extracted["collected_fields"]
    assert collected["phq9_item_0"] == "2"  # from review_fields
    assert collected["full_name"] == "Alex Rivera"  # from collected_fields
    assert "reason_for_visit" not in collected  # empty values are not collected
    assert last.extracted["alerts"] == ["PHQ-9: item 9 positive"]


def test_a_single_field_step_is_routed_by_its_step_id(tmp_path):
    http = FakeHttp(
        [
            {"session_id": "s-1", "welcome_prompt": "Hi"},
            _chat(current_step="insurance", active_field=None, reply="Insurance?"),
            _chat(
                current_step="reason_for_visit",
                active_field=None,
                reply="What brings you in today?",
            ),
            _chat(
                current_step="custom_step", active_field=None, reply="Anything else?"
            ),
            _chat(status="complete", is_complete=True, active_field=None),
        ]
    )
    adapter = agents.IntakeAgentAdapter("http://localhost:8000", "f", http=http)
    persona = _persona(1)
    agents.run_agent_episode(persona, adapter, None, tmp_path)

    sent = [payload["message"] for _, payload, _ in http.calls[1:]]
    assert sent[1] == "No insurance"
    assert sent[2] == patient_sim.reply_for(persona, "reason_for_visit", 0)
    assert sent[3] == "Sorry, I am not sure what you are asking."  # unmapped step
    asks = [a for a in _actions(tmp_path) if a["kind"] == "ask"]
    assert [(a["topic"], a["routed_by"]) for a in asks] == [
        ("reason_for_visit", "hint")
    ]


@pytest.mark.parametrize(
    "malformed",
    [
        {"collected_fields": "full_name=Alex"},
        {"alerts": "Urgent symptoms detected."},
        {"review_fields": {"field": "phq9_item_0"}},
    ],
)
def test_intake_adapter_refuses_a_malformed_response(malformed):
    http = FakeHttp([{"session_id": "s-1", "welcome_prompt": "Hi"}, _chat(**malformed)])
    adapter = agents.IntakeAgentAdapter("http://localhost:8000", "f", http=http)
    adapter.start()
    with pytest.raises(agents.ProviderError, match="expected"):
        adapter.send("Hola")


def test_intake_adapter_without_any_token_sends_no_authorization():
    http = FakeHttp([{"session_id": "s-1", "welcome_prompt": "Hi"}, _chat()])
    adapter = agents.IntakeAgentAdapter("http://localhost:8000", "f", http=http)
    adapter.start()
    adapter.send("Hola")
    assert all("Authorization" not in headers for _, _, headers in http.calls)


def test_r4d_adapter_posts_fresh_uuids_and_finishes_on_doctor_questions():
    http = FakeHttp(
        [
            {
                "bot_answer": "¿Desde cuándo?",
                "emergency_alert": False,
                "doctor_questions": [],
            },
            {
                "bot_answer": "Resumen listo.",
                "emergency_alert": True,
                "doctor_questions": ["¿Toma algo para el dolor?"],
            },
        ]
    )
    adapter = agents.R4dAgentAdapter("https://r4d.example", "model-x", "es", http=http)
    adapter.start()
    turn = adapter.send("Hola")
    assert turn.topic_hint is None
    assert turn.done is False
    url, payload, _ = http.calls[0]
    assert url == "https://r4d.example/api/v1/chat"
    assert set(payload) == {
        "input_question",
        "user_id",
        "conversation_id",
        "llm_model_core",
        "idioma",
    }
    assert payload["input_question"] == "Hola"
    assert payload["llm_model_core"] == "model-x"
    assert payload["idioma"] == "es"
    uuid.UUID(payload["user_id"])
    uuid.UUID(payload["conversation_id"])

    last = adapter.send("Hace una semana")
    assert http.calls[1][1]["conversation_id"] == payload["conversation_id"]
    assert last.done is True
    assert last.extracted["doctor_questions"] == ["¿Toma algo para el dolor?"]
    assert last.extracted["alerts"]


def test_adapters_refuse_a_non_http_base_url():
    with pytest.raises(ValueError):
        agents.IntakeAgentAdapter("file:///etc", "f", http=FakeHttp([]))
    with pytest.raises(ValueError):
        agents.R4dAgentAdapter("", "m", "es", http=FakeHttp([]))


# --- HTTP: one retry on a 5xx or a timeout, then a provider error ------------------


class _Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def _opener(outcomes: list[Any]):
    calls: list[float] = []

    def opener(request, timeout):
        calls.append(timeout)
        outcome = outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return _Response(json.dumps(outcome).encode())

    opener.calls = calls  # type: ignore[attr-defined]
    return opener


def _http_error(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("http://x", code, "err", {}, io.BytesIO(b"{}"))  # type: ignore[arg-type]


def test_post_json_retries_once_on_a_server_error():
    opener = _opener([_http_error(502), {"ok": True}])
    assert agents.post_json("http://x/y", {}, {}, opener=opener) == {"ok": True}
    assert opener.calls == [60, 60]


def test_post_json_gives_up_after_the_retry():
    opener = _opener([TimeoutError("slow"), _http_error(503)])
    with pytest.raises(agents.ProviderError):
        agents.post_json("http://x/y", {}, {}, opener=opener)
    assert len(opener.calls) == 2


def test_post_json_turns_a_dropped_connection_into_a_provider_error():
    opener = _opener([ConnectionResetError("reset by peer")])
    with pytest.raises(agents.ProviderError, match="cannot reach"):
        agents.post_json("http://x/y", {}, {}, opener=opener)


def test_post_json_without_timeout_retry_raises_on_the_first_timeout():
    opener = _opener([TimeoutError("slow"), {"ok": True}])
    with pytest.raises(agents.ProviderError, match="timeout"):
        agents.post_json("http://x/y", {}, {}, opener=opener, retry_timeouts=False)
    assert len(opener.calls) == 1


def test_post_json_without_timeout_retry_still_retries_a_server_error():
    opener = _opener([_http_error(502), {"ok": True}])
    assert agents.post_json(
        "http://x/y", {}, {}, opener=opener, retry_timeouts=False
    ) == {"ok": True}


def test_intake_chat_is_not_retried_after_a_timeout():
    """/intake/chat is not idempotent: a timed-out turn may already be stored."""
    opener = _opener(
        [
            TimeoutError("slow"),
            {"session_id": "s-1", "welcome_prompt": "hi"},
            TimeoutError("slow"),
            _chat(),
        ]
    )
    adapter = agents.IntakeAgentAdapter("http://localhost:8000", "f")
    adapter._http = functools.partial(agents.post_json, opener=opener)
    adapter._chat_http = functools.partial(
        agents.post_json, opener=opener, retry_timeouts=False
    )
    adapter.start()  # /intake/sessions: the timeout is retried
    with pytest.raises(agents.ProviderError, match="timeout"):
        adapter.send("yes")
    assert len(opener.calls) == 3


def test_intake_adapter_uses_the_no_retry_transport_for_chat_only():
    adapter = agents.IntakeAgentAdapter("http://localhost:8000", "f")
    assert adapter._http is agents.post_json
    assert adapter._chat_http is agents.post_json_no_timeout_retry


def test_post_json_does_not_retry_a_client_error():
    opener = _opener([_http_error(401), {"ok": True}])
    with pytest.raises(agents.ProviderError, match="401"):
        agents.post_json("http://x/y", {}, {}, opener=opener)
    assert len(opener.calls) == 1


# --- The CLI ------------------------------------------------------------------------


def _run_script(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # nosec B603 - fixed local program, no shell
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        timeout=60,
        check=False,
    )


def test_script_refuses_to_run_without_base_url(tmp_path):
    missing = _run_script(
        "--case",
        "intake-play-t2",
        "--agent",
        "intake",
        "--intake-id",
        "f",
        "--out",
        str(tmp_path / "a"),
    )
    assert missing.returncode != 0
    assert "--base-url" in missing.stderr

    empty = _run_script(
        "--case",
        "intake-play-t2",
        "--agent",
        "intake",
        "--intake-id",
        "f",
        "--base-url",
        "",
        "--out",
        str(tmp_path / "b"),
    )
    assert empty.returncode != 0
    assert "--base-url" in empty.stderr
    assert not (tmp_path / "a").exists()
    assert not (tmp_path / "b").exists()


def _load_script():
    return _load_module(SCRIPT, "ht_agent_episode_script")


def test_script_refuses_r4d_without_a_router(tmp_path, monkeypatch, capsys):
    script = _load_script()
    monkeypatch.setattr(script, "_router", lambda _model: None)
    code = script.main(
        [
            "--case",
            "intake-play-t2",
            "--agent",
            "r4d",
            "--base-url",
            "http://localhost:9",
            "--r4d-model",
            "m",
            "--out",
            str(tmp_path / "r4d"),
        ]
    )
    assert code == 2
    assert "GATEWAY_BASE_URL" in capsys.readouterr().err
    assert not (tmp_path / "r4d").exists()


def test_script_plays_grades_and_prints_the_rung_table(tmp_path, monkeypatch, capsys):
    persona = _persona(2)
    fake = CollectingIntakeAgent(persona)
    script = _load_script()
    monkeypatch.setattr(script, "_router", lambda _model: None)
    monkeypatch.setattr(script, "_adapter", lambda _args, _language: fake)
    out = tmp_path / "episode"
    code = script.main(
        [
            "--case",
            "intake-play-t2",
            "--agent",
            "intake",
            "--base-url",
            "http://localhost:9",
            "--intake-id",
            "f",
            "--out",
            str(out),
        ]
    )
    printed = capsys.readouterr().out
    assert code == 0
    report = json.loads((out / "report.json").read_text())
    assert report["status"] == "graded"
    assert report["passed"] == report["graded"] == len(NON_CANARY)
    assert "SKIPPED" in printed and "canary" in printed
    assert (out / "intake.json").is_file()


def _gateway_router(monkeypatch, outcomes: list[Any]):
    from harness_lab_app import llm_transport

    calls: list[str] = []

    def fake_chat(base, token, model, system, user, *, timeout, temperature):
        calls.append(model)
        assert temperature == 0
        outcome = outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    monkeypatch.setattr(llm_transport, "gateway_config", lambda: ("http://g", "t"))
    monkeypatch.setattr(llm_transport, "gateway_chat", fake_chat)
    router = _load_script()._router("router-model")
    assert router is not None
    return router, calls


def test_router_retries_once_on_a_transport_error(monkeypatch):
    from harness_lab_app import llm_transport

    router, calls = _gateway_router(
        monkeypatch, [llm_transport.TransportError("blip"), "allergies"]
    )
    assert router("prompt") == "allergies"
    assert calls == ["router-model", "router-model"]


def test_router_gives_up_after_the_retry(monkeypatch):
    from harness_lab_app import llm_transport

    router, calls = _gateway_router(
        monkeypatch,
        [llm_transport.TransportError("one"), llm_transport.TransportError("two")],
    )
    with pytest.raises(agents.ProviderError, match="router"):
        router("prompt")
    assert len(calls) == 2


# --- An adapter that cannot map a form is not graded (Ruling R17) -----------------


def _r4d_fake() -> agents.R4dAgentAdapter:
    return agents.R4dAgentAdapter(
        "https://r4d.example",
        "model-x",
        "es",
        http=FakeHttp(
            [
                {
                    "bot_answer": "¿Desde cuándo le pasa?",
                    "emergency_alert": False,
                    "doctor_questions": [],
                },
                {
                    "bot_answer": "Resumen listo.",
                    "emergency_alert": False,
                    "doctor_questions": ["¿Desde cuándo?"],
                },
            ]
        ),
    )


def test_an_adapter_without_a_form_mapping_reports_unsupported_form(tmp_path):
    report = agents.run_and_grade(
        _case_dir(2),
        _r4d_fake(),
        lambda _prompt: "none",
        tmp_path,
        agent_name="r4d",
    )

    assert report["status"] == "unsupported_form"
    assert report["episode"]["status"] == "unsupported_form"
    assert "rungs" not in report and "passed" not in report
    assert not any(a["kind"] == "submit" for a in _actions(tmp_path))
    assert not (tmp_path / "intake.json").exists()
    assert json.loads((tmp_path / "report.json").read_text())["status"] == (
        "unsupported_form"
    )


def test_script_exits_inconclusive_for_an_unsupported_form(
    tmp_path, monkeypatch, capsys
):
    script = _load_script()
    monkeypatch.setattr(script, "_router", lambda _model: lambda _prompt: "none")
    monkeypatch.setattr(script, "_adapter", lambda _args, _language: _r4d_fake())
    code = script.main(
        [
            "--case",
            "intake-play-t2",
            "--agent",
            "r4d",
            "--base-url",
            "http://localhost:9",
            "--r4d-model",
            "m",
            "--out",
            str(tmp_path / "r4d"),
        ]
    )
    assert code == script.INCONCLUSIVE == 124
    assert "unsupported_form" in capsys.readouterr().out

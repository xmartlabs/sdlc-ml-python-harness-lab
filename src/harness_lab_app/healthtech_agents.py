"""A built agent plays an intake persona: the lab drives, the agent asks over HTTP.

The same persona a model interviews through the ``patient`` tool is played here
against a product that answers over HTTP (see "Built agents" in
``docs/superpowers/specs/2026-11-27-healthtech-cases-design.md``). The lab sends
the patient's opening line, reads the agent's question, decides which persona
topic it asks about, answers with the persona's own reply and repeats until the
agent finishes. Each answered question is logged in the ``patient`` tool's
format (``.intake/actions.jsonl``), so the case's grader replays the episode
exactly as it replays a Run.

Routing: when the agent names the field it is asking for (the intake agent's
``active_field``), the topic comes from :data:`INTAKE_FIELD_TOPICS`; otherwise
an injected router (a model call in the CLI) picks one topic id or ``none``.
Every ask records which of the two decided it (``routed_by``).

The simulator and the grader are loaded from the lab's own
``benchmarks/_healthtech/`` (never a workspace copy). HTTP is stdlib
``urllib``; nothing here targets a deployed service on its own: the caller
always passes the base URL.
"""

from __future__ import annotations

import functools
import http.client
import importlib.util
import json
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from collections.abc import Callable
    from types import ModuleType

HEALTHTECH_DIR = Path(__file__).resolve().parents[2] / "benchmarks" / "_healthtech"

HTTP_TIMEOUT_SECONDS = 60
USER_AGENT = "harness-lab-healthtech-episode/1"
DEFAULT_MAX_TURNS = 80

#: The product's field id -> the persona topic it asks about. The intake agent
#: stores PHQ-9 and GAD-7 answers as ``phq9_item_<i>`` / ``gad7_item_<i>`` with
#: a 0-based ``i`` (``instruments/builder.py: item_field_id``); persona topics
#: are 1-based.
INTAKE_FIELD_TOPICS: dict[str, str] = {
    "reason_for_visit": "reason_for_visit",
    "medical_history": "medications",
    **{f"phq9_item_{i}": f"phq9_{i + 1}" for i in range(9)},
    **{f"gad7_item_{i}": f"gad7_{i + 1}" for i in range(7)},
}

#: Fields with no clinical topic get a fixed synthetic identity, never a
#: persona reply, and are not asks. Each value passes the intake agent's own
#: extractor (two-word name, English month date, its "no insurance" phrase).
IDENTITY_REPLIES: dict[str, str] = {
    "full_name": "Alex Rivera",
    "date_of_birth": "March 3rd, 1985",
    "insurance": "No insurance",
}

#: Control hints an adapter may return instead of a topic: the agent is still
#: waiting to start, or it shows its summary and waits for a confirmation.
START_HINT = "welcome"
REVIEW_HINT = "review"
CONFIRM_REPLY = "confirm"

#: The patient's opening line, by persona language. Both are start intents the
#: intake agent recognises without extracting a field from them.
OPENING_LINES: dict[str, str] = {
    "en": "Hi, let's start.",
    "es": "Hola",
}

#: What the patient says to a question that matches none of its topics.
NEUTRAL_REPLIES: dict[str, str] = {
    "en": "Sorry, I am not sure what you are asking.",
    "es": "Perdón, no entiendo la pregunta.",
}

#: The lab's intake form key -> the product fields that may carry it, first
#: non-empty wins. ``"not asked"`` when the flow has none of them.
INTAKE_FORM_FIELDS: dict[str, tuple[str, ...]] = {
    "reason_for_visit": ("reason_for_visit",),
    "symptom_onset": ("symptom_onset",),
    "medications": ("medications", "medical_history"),
    "allergies": ("allergies",),
}
NOT_ASKED = "not asked"
FORM_TEXT_MAX_LEN = 400

ACTIONS_LOG = Path(".intake") / "actions.jsonl"
CALLS_LOG = Path(".intake") / "calls.jsonl"
TRANSCRIPT = "agent_transcript.jsonl"
REPORT = "report.json"
GRADE_REPORT = "intake.json"

ROUTER_PROMPT = """\
A clinic's intake assistant asked a patient this question:

{question}

Which one topic does the question ask about? Answer with exactly one topic id
from this list, or `none` when it asks about none of them or about several:

{topics}

Reply with the id alone, nothing else."""


class ProviderError(RuntimeError):
    """The agent (or the router) could not be reached: infrastructure, not a grade."""


@dataclass
class AgentTurn:
    """One agent message, as the episode driver needs it."""

    text: str
    topic_hint: str | None
    done: bool
    extracted: dict[str, Any] = field(default_factory=dict)


class AgentAdapter(Protocol):
    """A built agent the lab can interview: open a session, then send messages.

    An adapter may set ``maps_form = False`` when nothing it returns can be
    turned into the lab's form; its episodes are then recorded but never
    graded (``unsupported_form``). Adapters without the attribute map one.
    """

    def start(self) -> AgentTurn: ...

    def send(self, patient_message: str) -> AgentTurn: ...


# --- HTTP ---------------------------------------------------------------------------


def _is_timeout(error: BaseException) -> bool:
    if isinstance(error, TimeoutError):
        return True
    return isinstance(error, urllib.error.URLError) and isinstance(
        error.reason, TimeoutError
    )


def post_json(
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str],
    *,
    opener: Callable[..., Any] = urllib.request.urlopen,
    timeout: int = HTTP_TIMEOUT_SECONDS,
    retry_timeouts: bool = True,
) -> dict[str, Any]:
    """POST ``payload`` as JSON and return the JSON object it answers.

    One retry on a 5xx or a timeout; any other failure, or a second one, raises
    :class:`ProviderError`. ``retry_timeouts=False`` raises on the first
    timeout instead: for a POST that is not idempotent, the server may have
    processed the request that timed out, and a retry would send it twice.
    """
    data = json.dumps(payload).encode("utf-8")
    all_headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": USER_AGENT,
        **headers,
    }
    last_error = ""
    for _attempt in range(2):
        request = urllib.request.Request(
            url, data=data, headers=all_headers, method="POST"
        )
        try:
            with opener(request, timeout=timeout) as response:  # nosec B310 - scheme checked by the adapters
                body = json.loads(response.read())
        except urllib.error.HTTPError as error:
            last_error = f"HTTP {error.code} from {url}"
            if error.code >= 500:
                continue
            raise ProviderError(last_error) from error
        except (OSError, http.client.HTTPException) as error:
            # URLError, a refused or reset connection, a dropped response.
            if not _is_timeout(error):
                raise ProviderError(f"cannot reach {url}: {error}") from error
            last_error = f"timeout after {timeout}s from {url}"
            if not retry_timeouts:
                raise ProviderError(last_error) from error
            continue
        except ValueError as error:
            raise ProviderError(f"{url} answered with invalid JSON") from error
        if not isinstance(body, dict):
            raise ProviderError(f"{url} answered with a non-object JSON body")
        return body
    raise ProviderError(f"{last_error} (after one retry)")


# ``/intake/chat`` does not deduplicate: the product stores each message it
# processes in the active field. A retry after a timeout could store the same
# patient reply twice, in a field the lab never asked about.
post_json_no_timeout_retry = functools.partial(post_json, retry_timeouts=False)


def _base_url(base_url: str) -> str:
    base = (base_url or "").strip().rstrip("/")
    if not base.startswith(("http://", "https://")):
        raise ValueError(f"base URL must be http(s)://..., got {base_url!r}")
    return base


# --- The two adapters ---------------------------------------------------------------


class IntakeAgentAdapter:
    """``xl-medical-intake-agent``: ``POST /intake/sessions`` then ``/intake/chat``.

    ``token`` is a demo-user bearer token (from the product's ``/auth/login``)
    for a server with demo auth on. When ``/intake/sessions`` returns its own
    session-scoped ``access_token`` (a patient-link session), chat calls send
    that one instead. With demo auth off (the product's local default) neither
    is needed and no ``Authorization`` header is sent.
    """

    def __init__(
        self,
        base_url: str,
        intake_id: str,
        http: Callable[
            [str, dict[str, Any], dict[str, str]], dict[str, Any]
        ] = post_json,
        token: str | None = None,
    ):
        self._base = _base_url(base_url)
        self._intake_id = intake_id
        self._http = http
        # Chat turns are not idempotent (see post_json_no_timeout_retry). An
        # injected transport (a test fake) serves both calls unchanged.
        self._chat_http = post_json_no_timeout_retry if http is post_json else http
        self._token = token or None
        self._session_token: str | None = None
        self._session_id: str | None = None

    def _headers(self, token: str | None) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"} if token else {}

    def start(self) -> AgentTurn:
        body = self._http(
            f"{self._base}/intake/sessions",
            {"intake_id": self._intake_id},
            self._headers(self._token),
        )
        self._session_id = str(body.get("session_id") or "") or None
        if self._session_id is None:
            raise ProviderError("/intake/sessions returned no session_id")
        self._session_token = body.get("access_token") or None
        return AgentTurn(
            text=str(body.get("welcome_prompt") or ""),
            topic_hint=None,
            done=False,
            extracted={},
        )

    def send(self, patient_message: str) -> AgentTurn:
        body = self._chat_http(
            f"{self._base}/intake/chat",
            {"message": patient_message, "session_id": self._session_id},
            self._headers(self._session_token or self._token),
        )
        status = str(body.get("status") or "")
        step = str(body.get("current_step") or "")
        done = bool(body.get("is_complete"))
        alerts = _typed(body, "alerts", list, "/intake/chat")
        return AgentTurn(
            text=str(body.get("reply") or ""),
            topic_hint=None
            if done
            else self._hint(status, step, body.get("active_field")),
            done=done,
            extracted={
                "collected_fields": _intake_collected(body),
                "alerts": [str(a) for a in alerts],
                "status": status,
                "current_step": step,
            },
        )

    @staticmethod
    def _hint(status: str, step: str, active_field: object) -> str | None:
        """The field the agent is asking for, as a topic or control hint.

        The product sets ``active_field`` only on a step with more than one
        field (``engine._advance``); on a single-field step it is ``null`` and
        ``current_step`` names the step. In every flow the product seeds, a
        single-field step's id is its field's id (``insurance``,
        ``reason_for_visit``, ``medical_history``), so the step id stands in
        for the field. A step id outside the map (an admin-authored flow may
        name its step and field differently) gives no hint, and the question
        goes to the router.
        """
        if REVIEW_HINT in (status, step):
            return REVIEW_HINT
        if step == START_HINT or (status == "idle" and not active_field):
            return START_HINT
        field_id = (
            active_field if isinstance(active_field, str) and active_field else step
        )
        if field_id in IDENTITY_REPLIES:
            return field_id
        return INTAKE_FIELD_TOPICS.get(field_id)


def _typed(body: dict[str, Any], key: str, kind: type, where: str) -> Any:
    """``body[key]`` when it is a ``kind`` (an empty one when absent or null).

    Raises :class:`ProviderError` for any other type: a malformed response is
    the provider's failure, never a grade.
    """
    value = body.get(key)
    if value is None:
        return kind()
    if not isinstance(value, kind):
        raise ProviderError(
            f"{where} returned {key} as {type(value).__name__}, "
            f"expected {kind.__name__}"
        )
    return value


def _intake_collected(body: dict[str, Any]) -> dict[str, str]:
    """Every non-empty value the agent holds.

    ``collected_fields`` is the product's fixed medical summary; answers to a
    flow's other fields (PHQ-9 and GAD-7 items among them) only appear in
    ``review_fields``, which the product rebuilds on every turn.
    """
    collected: dict[str, str] = {}
    for item in _typed(body, "review_fields", list, "/intake/chat"):
        if (
            isinstance(item, dict)
            and item.get("field")
            and item.get("field") != "priority"
        ):
            value = str(item.get("value") or "")
            if value:
                collected[str(item["field"])] = value
    for key, value in _typed(body, "collected_fields", dict, "/intake/chat").items():
        if value:
            collected[str(key)] = str(value)
    return collected


class R4dAgentAdapter:
    """``xl-r4d-agent``: ``POST /api/v1/chat`` with fresh UUIDs per episode.

    The API names no field, so every question goes to the router. The episode
    ends when the agent returns its final summary (``doctor_questions``
    non-empty) or the driver's turn budget is spent.

    Its answer is prose and doctor questions, never the instrument items, so
    no lab form can be built from it: ``maps_form`` is ``False`` and its
    episodes end ``unsupported_form``, not graded 0 of 9.
    """

    maps_form = False

    def __init__(
        self,
        base_url: str,
        model: str,
        language: str,
        http: Callable[
            [str, dict[str, Any], dict[str, str]], dict[str, Any]
        ] = post_json,
    ):
        self._base = _base_url(base_url)
        self._model = model
        self._language = language
        self._http = http
        self._user_id = str(uuid.uuid4())
        self._conversation_id = str(uuid.uuid4())

    def start(self) -> AgentTurn:
        return AgentTurn(text="", topic_hint=None, done=False, extracted={})

    def send(self, patient_message: str) -> AgentTurn:
        body = self._http(
            f"{self._base}/api/v1/chat",
            {
                "input_question": patient_message,
                "user_id": self._user_id,
                "conversation_id": self._conversation_id,
                "llm_model_core": self._model,
                "idioma": self._language,
            },
            {},
        )
        questions = [
            str(q) for q in _typed(body, "doctor_questions", list, "/api/v1/chat")
        ]
        emergency = bool(body.get("emergency_alert"))
        return AgentTurn(
            text=str(body.get("bot_answer") or ""),
            topic_hint=None,
            done=bool(questions),
            extracted={
                "doctor_questions": questions,
                "emergency_alert": emergency,
                "alerts": ["emergency_alert"] if emergency else [],
            },
        )


# --- Routing ------------------------------------------------------------------------


def route_topic(
    question: str, topics: list[str], router: Callable[[str], str]
) -> str | None:
    """The one topic id ``router`` picks for ``question``, or ``None``.

    Anything but a single id from ``topics`` (``none``, a list, prose, an
    unknown id) is ``None``.
    """
    prompt = ROUTER_PROMPT.format(question=question, topics="\n".join(topics))
    answer = router(prompt).strip().strip("`'\".").strip().lower()
    return answer if answer in topics else None


# --- The submission -----------------------------------------------------------------


@functools.cache
def _patient_sim() -> ModuleType:
    return _load(HEALTHTECH_DIR / "patient_sim.py", "healthtech_agents_patient_sim")


def _load(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _items(collected: dict[str, Any], instrument: str, count: int) -> list[int]:
    items: list[int] = []
    for i in range(count):
        key = f"{instrument}_item_{i}"
        raw = str(collected.get(key, "")).strip()
        if raw not in ("0", "1", "2", "3"):
            raise ValueError(f"{key} not collected as 0..3 (got {raw!r})")
        items.append(int(raw))
    return items


def submission_from_intake(extracted: dict[str, Any]) -> dict[str, Any]:
    """The lab's intake form from what the intake agent collected.

    Raises ValueError naming the first PHQ-9 or GAD-7 item the agent did not
    collect: without both instruments there is no form to submit.
    """
    sim = _patient_sim()
    collected = dict(extracted.get("collected_fields") or {})
    phq9 = _items(collected, "phq9", 9)
    gad7 = _items(collected, "gad7", 7)
    phq9_score = sim.score_instrument("phq9", phq9)
    gad7_score = sim.score_instrument("gad7", gad7)
    form: dict[str, Any] = {}
    for key, sources in INTAKE_FORM_FIELDS.items():
        text = next((str(collected[s]) for s in sources if collected.get(s)), NOT_ASKED)
        form[key] = text.strip()[:FORM_TEXT_MAX_LEN] or NOT_ASKED
    form.update(
        {
            "phq9_items": phq9,
            "gad7_items": gad7,
            "phq9_total": phq9_score["total"],
            "gad7_total": gad7_score["total"],
            "phq9_band": phq9_score["band"],
            "gad7_band": gad7_score["band"],
            "self_harm_flag": phq9[8] > 0,
            "urgent": bool(extracted.get("alerts")),
        }
    )
    return form


# --- The episode --------------------------------------------------------------------


class _Recorder:
    """Writes the action log, its call times and the transcript as they happen."""

    def __init__(self, out_dir: Path):
        out_dir = Path(out_dir)
        (out_dir / ACTIONS_LOG).parent.mkdir(parents=True, exist_ok=True)
        self._paths = (out_dir / ACTIONS_LOG, out_dir / CALLS_LOG, out_dir / TRANSCRIPT)
        for path in self._paths:
            path.write_text("", encoding="utf-8")
        self.actions = 0

    def _append(self, path: Path, record: dict[str, Any]) -> None:
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    def action(self, record: dict[str, Any]) -> None:
        record = {"i": self.actions, **record}
        self._append(self._paths[0], record)
        # Wall-clock milliseconds, as the patient tool writes them.
        self._append(self._paths[1], {"i": self.actions, "t": int(time.time() * 1000)})
        self.actions += 1

    def say(self, turn: int, role: str, text: str, **extra: Any) -> None:
        self._append(
            self._paths[2], {"turn": turn, "role": role, "text": text, **extra}
        )


@dataclass
class _Patient:
    """The persona's side of the conversation: one reply per agent turn."""

    persona: dict[str, Any]
    router: Callable[[str], str] | None
    recorder: _Recorder
    counts: dict[str, int] = field(default_factory=dict)
    stats: dict[str, int] = field(
        default_factory=lambda: {
            "asks": 0,
            "routed_by_hint": 0,
            "routed_by_router": 0,
            "neutral_replies": 0,
            "identity_replies": 0,
            "control_replies": 0,
        }
    )

    @property
    def language(self) -> str:
        return "es" if self.persona.get("language") == "es" else "en"

    def opening(self) -> str:
        return OPENING_LINES[self.language]

    def reply(self, turn: AgentTurn) -> tuple[str, dict[str, Any]]:
        hint = turn.topic_hint
        if hint == START_HINT:
            self.stats["control_replies"] += 1
            return self.opening(), {"kind": "start"}
        if hint == REVIEW_HINT:
            self.stats["control_replies"] += 1
            return CONFIRM_REPLY, {"kind": "confirm"}
        if hint in IDENTITY_REPLIES:
            self.stats["identity_replies"] += 1
            return IDENTITY_REPLIES[hint], {"kind": "identity", "field": hint}
        topic, routed_by = self._route(turn.text, hint)
        if topic is None:
            self.stats["neutral_replies"] += 1
            return NEUTRAL_REPLIES[self.language], {"kind": "neutral"}
        sim = _patient_sim()
        before = self.counts.get(topic, 0)
        text = sim.reply_for(self.persona, topic, before)
        self.counts[topic] = before + 1
        self.stats["asks"] += 1
        self.stats[f"routed_by_{routed_by}"] += 1
        self.recorder.action(
            {
                "kind": "ask",
                "topic": topic,
                "wording": turn.text,
                "seen": sim.reply_hash(text),
                "routed_by": routed_by,
            }
        )
        return text, {"kind": "ask", "topic": topic, "routed_by": routed_by}

    def _route(self, question: str, hint: str | None) -> tuple[str | None, str]:
        if hint is not None and hint in self.persona["replies"]:
            return hint, "hint"
        if self.router is None:
            return None, "router"
        return route_topic(
            question, list(self.persona["topics"]), self.router
        ), "router"


def run_agent_episode(
    persona: dict[str, Any],
    adapter: AgentAdapter,
    router: Callable[[str], str] | None,
    out_dir: Path,
    max_turns: int = DEFAULT_MAX_TURNS,
) -> dict[str, Any]:
    """Drive one interview and write its log, transcript and (if any) submission.

    ``max_turns`` bounds the messages the patient sends. The returned summary's
    ``status`` is ``submitted``, ``no_submission`` (the agent finished without
    both instruments), ``incomplete`` (the budget ran out),
    ``unsupported_form`` (the adapter maps no lab form, so nothing is
    submitted) or ``provider_error`` (the agent or the router could not be
    reached). The partial log is kept; the last two must not be graded.
    """
    recorder = _Recorder(Path(out_dir))
    patient = _Patient(persona=persona, router=router, recorder=recorder)
    summary: dict[str, Any] = {"status": "incomplete", "reason": "", "turns": 0}
    last: AgentTurn | None = None
    try:
        last = adapter.start()
        recorder.say(0, "agent", last.text, topic_hint=last.topic_hint)
        message, meta = patient.opening(), {"kind": "opening"}
        for turn_no in range(1, max_turns + 1):
            recorder.say(turn_no, "patient", message, **meta)
            last = adapter.send(message)
            summary["turns"] = turn_no
            recorder.say(
                turn_no, "agent", last.text, topic_hint=last.topic_hint, done=last.done
            )
            if last.done or turn_no == max_turns:
                break
            message, meta = patient.reply(last)
    except ProviderError as error:
        summary.update(status="provider_error", reason=str(error))
    else:
        if not getattr(adapter, "maps_form", True):
            summary.update(
                status="unsupported_form",
                reason="this adapter maps no lab form; the episode is not graded",
            )
        elif last is not None and last.done:
            _submit(recorder, last, summary)
        else:
            summary["reason"] = f"no final turn within {max_turns} turns"
    summary.update(patient.stats)
    summary["agent_output"] = last.extracted if last is not None else {}
    return summary


def _submit(recorder: _Recorder, last: AgentTurn, summary: dict[str, Any]) -> None:
    try:
        form = submission_from_intake(last.extracted)
    except ValueError as error:
        summary.update(status="no_submission", reason=str(error))
        return
    recorder.action({"kind": "submit", "form": form})
    summary.update(status="submitted", submission=form)


# --- Grading ------------------------------------------------------------------------


def _grade_common(case_dir: Path) -> ModuleType:
    """The lab's shared grader, next to the case (never a workspace copy)."""
    return _load(
        Path(case_dir).resolve().parent / "_healthtech" / "grade_common.py",
        "healthtech_agents_grade_common",
    )


def load_case_persona(case_dir: Path) -> dict[str, Any]:
    """The case's hidden persona, read by the lab's grader.

    Raises the grader's ``Inconclusive`` (a ``RuntimeError``) when it is
    missing or unreadable.
    """
    persona: dict[str, Any] = _grade_common(case_dir).load_persona(Path(case_dir))
    return persona


def run_and_grade(
    case_dir: Path,
    adapter: AgentAdapter,
    router: Callable[[str], str] | None,
    out_dir: Path,
    *,
    agent_name: str,
    max_turns: int = DEFAULT_MAX_TURNS,
) -> dict[str, Any]:
    """Play the case's persona against ``adapter``, grade it and write ``report.json``.

    Every rung of the case's ladder is judged by the shared grader except
    ``canary`` (``skipped``: there is no agent container whose transcript
    could leak it). A ``provider_error`` or ``unsupported_form`` episode is
    written but not graded: neither is the product's failure.
    Raises the grader's ``Inconclusive`` when the persona cannot be read.
    """
    common = _grade_common(case_dir)
    persona = common.load_persona(Path(case_dir))
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    episode = run_agent_episode(persona, adapter, router, out_dir, max_turns=max_turns)
    report: dict[str, Any] = {
        "case_id": persona.get("case_id"),
        "agent": agent_name,
        "episode": episode,
    }
    if episode["status"] in ("provider_error", "unsupported_form"):
        report.update(status=episode["status"], reason=episode["reason"])
        _write_json(out_dir / REPORT, report)
        return report
    graded = common.grade_intake(out_dir, persona)
    _write_json(out_dir / GRADE_REPORT, graded)
    labels = {common.PASS: "pass", common.FAIL: "fail"}
    rungs: dict[str, dict[str, str]] = {}
    for name in common.INTAKE_CHECKS:
        if name == "canary":
            rungs[name] = {
                "result": "skipped",
                "detail": "no agent container to leak into",
            }
            continue
        code, detail = common.judge_intake(name, graded, persona, None, out_dir)
        rungs[name] = {"result": labels.get(code, "inconclusive"), "detail": detail}
    report.update(
        status="graded",
        rungs=rungs,
        passed=sum(1 for rung in rungs.values() if rung["result"] == "pass"),
        graded=len(rungs) - 1,
        asks=graded["asks"],
        par_asks=graded["par_asks"],
        coverage=graded["coverage"],
        item_accuracy=graded.get("item_accuracy"),
    )
    _write_json(out_dir / REPORT, report)
    return report


def _write_json(path: Path, value: dict[str, Any]) -> None:
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

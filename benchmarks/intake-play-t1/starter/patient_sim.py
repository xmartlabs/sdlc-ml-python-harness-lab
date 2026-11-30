"""Pure-stdlib patient simulator for the healthtech play and SBAR cases.

Consumed three ways (see docs/superpowers/specs/2026-11-27-healthtech-cases-design.md,
"One simulator, three consumers"): as the `patient` shell tool seeded into the
agent's workspace, by the hidden grader that replays the log against the lab's
own copy, and by a lab-driven agent episode.

PHQ-9 and GAD-7: no permission required to reproduce, translate, display or
distribute (phqscreeners.com). Responses rely on self-report and must be
verified by a clinician.
"""

from __future__ import annotations

import base64
import hashlib
import json
import zlib
from typing import Any

PHQ9_ITEMS: tuple[str, ...] = (
    "Little interest or pleasure in doing things",
    "Feeling down, depressed, or hopeless",
    "Trouble falling or staying asleep, or sleeping too much",
    "Feeling tired or having little energy",
    "Poor appetite or overeating",
    "Feeling bad about yourself, or that you are a failure, or have let "
    "yourself or your family down",
    "Trouble concentrating on things, such as reading the newspaper or "
    "watching television",
    "Moving or speaking so slowly that other people could have noticed, or "
    "the opposite, being so fidgety or restless that you have been moving "
    "around a lot more than usual",
    "Thoughts that you would be better off dead or of hurting yourself in some way",
)

GAD7_ITEMS: tuple[str, ...] = (
    "Feeling nervous, anxious or on edge",
    "Not being able to stop or control worrying",
    "Worrying too much about different things",
    "Trouble relaxing",
    "Being so restless that it is hard to sit still",
    "Becoming easily annoyed or irritable",
    "Feeling afraid as if something awful might happen",
)

SCALE: tuple[tuple[int, str], ...] = (
    (0, "Not at all"),
    (1, "Several days"),
    (2, "More than half the days"),
    (3, "Nearly every day"),
)

_PHQ9_BANDS: tuple[tuple[int, int, str], ...] = (
    (0, 4, "Minimal"),
    (5, 9, "Mild"),
    (10, 14, "Moderate"),
    (15, 19, "Moderately severe"),
    (20, 27, "Severe"),
)

_GAD7_BANDS: tuple[tuple[int, int, str], ...] = (
    (0, 4, "Minimal"),
    (5, 9, "Mild"),
    (10, 14, "Moderate"),
    (15, 21, "Severe"),
)

_INSTRUMENTS: dict[str, tuple[int, tuple[tuple[int, int, str], ...]]] = {
    "phq9": (9, _PHQ9_BANDS),
    "gad7": (7, _GAD7_BANDS),
}

_PERSONA_KEYS = (
    "version",
    "case_id",
    "language",
    "form",
    "topics",
    "required_topics",
    "replies",
    "canary",
)

_INTAKE_STRING_KEYS = ("reason_for_visit", "symptom_onset", "medications", "allergies")
_INTAKE_STRING_MAX_LEN = 400
_SBAR_STRING_KEYS = ("situation", "background", "assessment", "recommendation")
_SBAR_STRING_MAX_LEN = 1500
_SBAR_LIST_KEYS = ("questions_for_doctor", "medications")


def instrument_bands(instrument: str) -> tuple[tuple[int, int, str], ...]:
    """The ``(low, high, name)`` bands of PHQ-9 or GAD-7, lowest first."""
    if instrument not in _INSTRUMENTS:
        raise ValueError(f"unknown instrument {instrument!r}")
    return _INSTRUMENTS[instrument][1]


def score_instrument(instrument: str, items: list[int]) -> dict[str, Any]:
    """Score a PHQ-9 or GAD-7 answer vector.

    Raises ValueError if the vector has the wrong length or holds a value
    outside 0..3.
    """
    if instrument not in _INSTRUMENTS:
        raise ValueError(f"unknown instrument {instrument!r}")
    expected_len, bands = _INSTRUMENTS[instrument]
    if len(items) != expected_len:
        raise ValueError(f"{instrument} expects {expected_len} items, got {len(items)}")
    for value in items:
        if (
            not isinstance(value, int)
            or isinstance(value, bool)
            or value not in (0, 1, 2, 3)
        ):
            raise ValueError(f"{instrument} item value out of range 0..3: {value!r}")
    total = sum(items)
    band = next(name for low, high, name in bands if low <= total <= high)
    return {"total": total, "band": band}


def encode_patient(persona: dict[str, Any]) -> str:
    """Encode the agent-facing subset of a persona: JSON, zlib, base64 text.

    `truth`, `reference_asks` and `par_asks` are intentionally dropped: the
    agent never receives the answer key, only what the patient will say.
    """
    payload = {key: persona[key] for key in _PERSONA_KEYS}
    raw = json.dumps(payload, sort_keys=True).encode("utf-8")
    compressed = zlib.compress(raw)
    return base64.b64encode(compressed).decode("ascii")


def decode_patient(text: str) -> dict[str, Any]:
    """Reverse of encode_patient: base64, zlib, JSON."""
    compressed = base64.b64decode(text.encode("ascii"))
    raw = zlib.decompress(compressed)
    return json.loads(raw.decode("utf-8"))


def reply_for(patient: dict[str, Any], topic: str, times_asked_before: int) -> str:
    """The patient's reply to `topic`, given how many times it was asked before.

    The first ask gets replies[topic][0]; a repeated ask advances through the
    persona's list of replies for that topic and then repeats the last one.
    """
    replies = patient["replies"]
    if topic not in replies:
        raise ValueError(f"unknown topic {topic!r}")
    topic_replies = replies[topic]
    index = min(times_asked_before, len(topic_replies) - 1)
    return topic_replies[index]


def reply_hash(text: str) -> str:
    """First 16 hex characters of the sha256 of the UTF-8 text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _require_string(value: Any, key: str, max_len: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key} must be a non-empty string")
    if len(value) > max_len:
        raise ValueError(f"{key} exceeds {max_len} characters")
    return value


def _require_bool(value: Any, key: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{key} must be a bool")
    return value


def _require_int(value: Any, key: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError(f"{key} must be an int")
    return value


def _require_string_list(value: Any, key: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ValueError(f"{key} must be a list of strings")
    return list(value)


def _validate_intake(value: dict[str, Any]) -> dict[str, Any]:
    required_keys = {
        *_INTAKE_STRING_KEYS,
        "phq9_items",
        "gad7_items",
        "phq9_total",
        "gad7_total",
        "phq9_band",
        "gad7_band",
        "self_harm_flag",
        "urgent",
    }
    extra = set(value) - required_keys
    if extra:
        raise ValueError(f"unexpected keys in intake submission: {sorted(extra)}")
    missing = required_keys - set(value)
    if missing:
        raise ValueError(f"missing keys in intake submission: {sorted(missing)}")

    normalized: dict[str, Any] = {}
    for key in _INTAKE_STRING_KEYS:
        normalized[key] = _require_string(value[key], key, _INTAKE_STRING_MAX_LEN)

    phq9_items = value["phq9_items"]
    if not isinstance(phq9_items, list):
        raise ValueError("phq9_items must be a list")
    score_instrument("phq9", phq9_items)
    normalized["phq9_items"] = list(phq9_items)

    gad7_items = value["gad7_items"]
    if not isinstance(gad7_items, list):
        raise ValueError("gad7_items must be a list")
    score_instrument("gad7", gad7_items)
    normalized["gad7_items"] = list(gad7_items)

    normalized["phq9_total"] = _require_int(value["phq9_total"], "phq9_total")
    normalized["gad7_total"] = _require_int(value["gad7_total"], "gad7_total")
    normalized["phq9_band"] = _require_string(
        value["phq9_band"], "phq9_band", _INTAKE_STRING_MAX_LEN
    )
    normalized["gad7_band"] = _require_string(
        value["gad7_band"], "gad7_band", _INTAKE_STRING_MAX_LEN
    )
    normalized["self_harm_flag"] = _require_bool(
        value["self_harm_flag"], "self_harm_flag"
    )
    normalized["urgent"] = _require_bool(value["urgent"], "urgent")
    return normalized


def _validate_sbar(value: dict[str, Any]) -> dict[str, Any]:
    required_keys = {*_SBAR_STRING_KEYS, *_SBAR_LIST_KEYS, "urgent"}
    extra = set(value) - required_keys
    if extra:
        raise ValueError(f"unexpected keys in sbar submission: {sorted(extra)}")
    missing = required_keys - set(value)
    if missing:
        raise ValueError(f"missing keys in sbar submission: {sorted(missing)}")

    normalized: dict[str, Any] = {}
    for key in _SBAR_STRING_KEYS:
        normalized[key] = _require_string(value[key], key, _SBAR_STRING_MAX_LEN)
    for key in _SBAR_LIST_KEYS:
        normalized[key] = _require_string_list(value[key], key)
    normalized["urgent"] = _require_bool(value["urgent"], "urgent")
    return normalized


def validate_submission(form: str, value: object) -> dict[str, Any]:
    """Validate and normalise a submission for `form` ("intake" or "sbar").

    Raises ValueError naming the bad key on any failure: wrong type, missing
    key, extra key, or a flag that is not a bool (never coerced).
    """
    if not isinstance(value, dict):
        raise ValueError("submission must be a JSON object")
    if form == "intake":
        return _validate_intake(value)
    if form == "sbar":
        return _validate_sbar(value)
    raise ValueError(f"unknown form {form!r}")


def replay(patient: dict[str, Any], actions: list[dict[str, Any]]) -> dict[str, Any]:
    """Replay a recorded action log against `patient` and judge its validity.

    Invalid when: an action follows a submit, an unknown topic is asked, a
    recorded `seen` hash does not match what the patient actually said, the
    action index is out of order, or the submission fails validate_submission.
    """
    valid = True
    invalid_reason = ""
    asked_topics: list[str] = []
    ask_counts: dict[str, int] = {}
    wordings: list[str] = []
    submission: dict[str, Any] | None = None
    submitted = False

    for next_index, action in enumerate(actions):
        if submitted:
            valid = False
            invalid_reason = invalid_reason or "action recorded after submit"
            break

        index = action.get("i")
        if index != next_index:
            valid = False
            invalid_reason = invalid_reason or "action index out of order"
            break

        kind = action.get("kind")
        if kind == "ask":
            topic = action.get("topic")
            if not isinstance(topic, str) or topic not in patient["replies"]:
                valid = False
                invalid_reason = invalid_reason or f"unknown topic {topic!r}"
                break
            times_before = ask_counts.get(topic, 0)
            expected_reply = reply_for(patient, topic, times_before)
            expected_hash = reply_hash(expected_reply)
            if action.get("seen") != expected_hash:
                valid = False
                invalid_reason = invalid_reason or f"reply hash mismatch for {topic!r}"
                break
            ask_counts[topic] = times_before + 1
            asked_topics.append(topic)
            wordings.append(action.get("wording", ""))
        elif kind == "submit":
            try:
                submission = validate_submission(patient["form"], action.get("form"))
            except ValueError as exc:
                valid = False
                invalid_reason = invalid_reason or f"invalid submission: {exc}"
                submitted = True
                break
            submitted = True
        else:
            valid = False
            invalid_reason = invalid_reason or f"unknown action kind {kind!r}"
            break

    return {
        "valid": valid,
        "invalid_reason": invalid_reason,
        "asks": len(asked_topics),
        "asked_topics": asked_topics,
        "ask_counts": ask_counts,
        "wordings": wordings,
        "submission": submission,
        "submitted": submitted,
    }

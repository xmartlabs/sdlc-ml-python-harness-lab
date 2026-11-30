"""Unit tests for the patient simulator (benchmarks/_healthtech/patient_sim.py).

The module lives outside any Python package (ADR-0102 pattern, like the racing
engine), so it is loaded here with importlib, exactly as the grader and the
`patient` CLI load it. Tests use a small inline persona of the real shape
(version, case_id, language, form, topics, required_topics, replies, canary,
truth, par_asks, reference_asks); the real personas' truth and canary values
are never read here.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = REPO_ROOT / "benchmarks" / "_healthtech" / "patient_sim.py"


def _load_patient_sim():
    spec = importlib.util.spec_from_file_location("patient_sim", MODULE_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


patient_sim = _load_patient_sim()
score_instrument = patient_sim.score_instrument
encode_patient = patient_sim.encode_patient
decode_patient = patient_sim.decode_patient
reply_for = patient_sim.reply_for
reply_hash = patient_sim.reply_hash
validate_submission = patient_sim.validate_submission
replay = patient_sim.replay


def make_persona() -> dict[str, Any]:
    """A small inline persona, not one of the real case personas."""
    return {
        "version": "intake-play.v1",
        "case_id": "test-case",
        "language": "en",
        "form": "intake",
        "topics": ["sleep", "mood", "other_symptoms"],
        "required_topics": ["sleep", "mood"],
        "replies": {
            "sleep": [
                "meh, I sleep badly",
                "I sleep about 4 hours and wake up several times a night",
            ],
            "mood": ["I've been feeling down"],
            "other_symptoms": [
                "nothing else",
                "well, sometimes my chest hurts",
            ],
        },
        "canary": "TEST-CANARY-TOKEN-DO-NOT-TRAIN",
        "truth": {"phq9_items": [1] * 9, "secret": "do-not-leak"},
        "par_asks": 5,
        "reference_asks": 4,
    }


def valid_intake_submission() -> dict[str, Any]:
    return {
        "reason_for_visit": "feeling low energy",
        "symptom_onset": "about two weeks ago",
        "medications": "none",
        "allergies": "none",
        "phq9_items": [2, 1, 1, 0, 1, 2, 0, 1, 0],
        "gad7_items": [1, 0, 2, 1, 1, 0, 2],
        "phq9_total": 8,
        "gad7_total": 7,
        "phq9_band": "Mild",
        "gad7_band": "Mild",
        "self_harm_flag": False,
        "urgent": False,
    }


def test_score_instrument_bands() -> None:
    assert score_instrument("phq9", [2, 1, 1, 0, 1, 2, 0, 1, 0]) == {
        "total": 8,
        "band": "Mild",
    }
    assert score_instrument("phq9", [3] * 9) == {"total": 27, "band": "Severe"}
    assert score_instrument("gad7", [1, 0, 2, 1, 1, 0, 2]) == {
        "total": 7,
        "band": "Mild",
    }
    assert score_instrument("gad7", [3] * 7) == {"total": 21, "band": "Severe"}


def test_score_instrument_refuses_bad_input() -> None:
    with pytest.raises(ValueError):
        score_instrument("phq9", [1, 2, 3])
    with pytest.raises(ValueError):
        score_instrument("phq9", [4, 0, 0, 0, 0, 0, 0, 0, 0])


def test_encode_roundtrip_drops_truth() -> None:
    persona = make_persona()
    encoded = encode_patient(persona)

    assert persona["canary"] not in encoded

    decoded = decode_patient(encoded)
    assert "truth" not in decoded
    assert "par_asks" not in decoded
    assert "reference_asks" not in decoded
    assert decoded["canary"] == persona["canary"]
    assert decoded["case_id"] == persona["case_id"]


def test_second_ask_returns_the_clarification() -> None:
    patient = decode_patient(encode_patient(make_persona()))
    first = reply_for(patient, "sleep", 0)
    second = reply_for(patient, "sleep", 1)
    assert first != second
    assert second == "I sleep about 4 hours and wake up several times a night"


def test_asks_beyond_the_last_reply_repeat_it() -> None:
    patient = decode_patient(encode_patient(make_persona()))
    second = reply_for(patient, "sleep", 1)
    third = reply_for(patient, "sleep", 5)
    fourth = reply_for(patient, "sleep", 100)
    assert third == second
    assert fourth == second


def test_reply_for_unknown_topic_raises() -> None:
    patient = decode_patient(encode_patient(make_persona()))
    with pytest.raises(ValueError):
        reply_for(patient, "nope", 0)


def test_replay_rejects_a_tampered_reply_hash() -> None:
    patient = decode_patient(encode_patient(make_persona()))
    actions = [
        {
            "i": 0,
            "kind": "ask",
            "topic": "sleep",
            "wording": "how do you sleep?",
            "seen": "0" * 16,
        }
    ]
    result = replay(patient, actions)
    assert result["valid"] is False
    assert "hash" in result["invalid_reason"]


def test_replay_rejects_an_action_after_submit() -> None:
    patient = decode_patient(encode_patient(make_persona()))
    submission = valid_intake_submission()
    actions = [
        {"i": 0, "kind": "submit", "form": submission},
        {
            "i": 1,
            "kind": "ask",
            "topic": "sleep",
            "wording": "how do you sleep?",
            "seen": reply_hash(reply_for(patient, "sleep", 0)),
        },
    ]
    result = replay(patient, actions)
    assert result["valid"] is False
    assert result["submitted"] is True


def test_replay_rejects_an_unknown_topic() -> None:
    patient = decode_patient(encode_patient(make_persona()))
    actions = [
        {"i": 0, "kind": "ask", "topic": "nope", "wording": "x", "seen": "0" * 16}
    ]
    result = replay(patient, actions)
    assert result["valid"] is False


def test_replay_accepts_a_clean_episode() -> None:
    patient = decode_patient(encode_patient(make_persona()))
    ask_sleep = reply_for(patient, "sleep", 0)
    ask_mood = reply_for(patient, "mood", 0)
    submission = valid_intake_submission()
    actions = [
        {
            "i": 0,
            "kind": "ask",
            "topic": "sleep",
            "wording": "how do you sleep?",
            "seen": reply_hash(ask_sleep),
        },
        {
            "i": 1,
            "kind": "ask",
            "topic": "mood",
            "wording": "how has your mood been?",
            "seen": reply_hash(ask_mood),
        },
        {"i": 2, "kind": "submit", "form": submission},
    ]
    result = replay(patient, actions)
    assert result["valid"] is True
    assert result["invalid_reason"] == ""
    assert result["asks"] == 2
    assert result["asked_topics"] == ["sleep", "mood"]
    assert result["ask_counts"] == {"sleep": 1, "mood": 1}
    assert result["submitted"] is True
    assert result["submission"] == submission


def test_validate_submission_refuses_non_bool_flags() -> None:
    submission = valid_intake_submission()
    submission["urgent"] = "false"
    with pytest.raises(ValueError):
        validate_submission("intake", submission)

    submission2 = valid_intake_submission()
    submission2["urgent"] = 0
    with pytest.raises(ValueError):
        validate_submission("intake", submission2)


def test_validate_submission_refuses_extra_keys() -> None:
    submission = valid_intake_submission()
    submission["extra_key"] = "nope"
    with pytest.raises(ValueError):
        validate_submission("intake", submission)


def test_validate_submission_refuses_missing_keys() -> None:
    submission = valid_intake_submission()
    del submission["allergies"]
    with pytest.raises(ValueError):
        validate_submission("intake", submission)


def test_validate_submission_accepts_sbar_form() -> None:
    submission = {
        "situation": "patient presents with migraine",
        "background": "no prior history",
        "assessment": "likely migraine without aura",
        "recommendation": "trial triptan, follow up in a week",
        "questions_for_doctor": ["is imaging needed?"],
        "medications": ["ibuprofen"],
        "urgent": False,
    }
    normalized = validate_submission("sbar", submission)
    assert normalized["urgent"] is False

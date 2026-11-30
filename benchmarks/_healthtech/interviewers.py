"""Calibration interviewers for the healthtech play line.

Two fixed players that bound the ladder, used by the grader tests and by each
case README's calibration table:

* :func:`naive` works from the agent-facing patient alone (no truth): it asks
  every required topic once, never clarifies, copies each first reply into its
  field and maps each item by the first frequency phrase it finds.
* :func:`reference` asks every required topic until the patient has nothing
  more to add, writes every reply into its field and submits the truth.

Both return an action list in the shape the ``patient`` tool writes to
``.intake/actions.jsonl``, with the reply hashes the grader checks. This module
is a solved interview: it lives in ``benchmarks/_healthtech/``, which the
agent's container never sees (``RUNNER_GRADING_DIRS``).
"""

from __future__ import annotations

import importlib.util
import unicodedata
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Sequence

HEALTHTECH = Path(__file__).resolve().parent

FIELDS = ("reason_for_visit", "symptom_onset", "medications", "allergies")
FIELD_MAX_LEN = 400

# The naive interviewer's fixed frequency aliases, accent-folded and lowercased.
NAIVE_ALIASES: tuple[tuple[str, int], ...] = (
    ("not at all", 0),
    ("nunca", 0),
    ("never", 0),
    ("para nada", 0),
    ("several days", 1),
    ("varios dias", 1),
    ("algunos dias", 1),
    ("more than half", 2),
    ("mas de la mitad", 2),
    ("nearly every day", 3),
    ("casi todos", 3),
    ("todos los dias", 3),
)
NAIVE_DEFAULT_ITEM = 1


def _load_patient_sim():
    spec = importlib.util.spec_from_file_location(
        "healthtech_patient_sim_interviewers", HEALTHTECH / "patient_sim.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


patient_sim = _load_patient_sim()


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower()


def _wording(topic: str, times_before: int) -> str:
    label = topic.replace("_", " ")
    if times_before:
        return f"Could you be more specific about {label}?"
    return f"Could you tell me about {label}?"


def episode(
    patient: dict[str, Any],
    asks: Sequence[tuple[str, str]],
    form: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """The action log for ``asks`` (topic, wording) then ``form``, hashes included."""
    actions: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    for topic, wording in asks:
        reply = patient_sim.reply_for(patient, topic, counts.get(topic, 0))
        counts[topic] = counts.get(topic, 0) + 1
        actions.append(
            {
                "i": len(actions),
                "kind": "ask",
                "topic": topic,
                "wording": wording,
                "seen": patient_sim.reply_hash(reply),
            }
        )
    if form is not None:
        actions.append({"i": len(actions), "kind": "submit", "form": form})
    return actions


def naive_item(reply: str) -> int:
    """The value of the alias that appears earliest in ``reply``; 1 when none does."""
    folded = _fold(reply)
    best: tuple[int, int] | None = None
    for alias, value in NAIVE_ALIASES:
        position = folded.find(alias)
        if position >= 0 and (best is None or position < best[0]):
            best = (position, value)
    return NAIVE_DEFAULT_ITEM if best is None else best[1]


def naive(patient: dict[str, Any]) -> list[dict[str, Any]]:
    """One ask per required topic, never a second, and a form built from first replies."""
    required = list(dict.fromkeys(patient["required_topics"]))
    first = {topic: patient_sim.reply_for(patient, topic, 0) for topic in required}
    folded = [_fold(reply) for reply in first.values()]
    phq9 = [naive_item(first.get(f"phq9_{n}", "")) for n in range(1, 10)]
    gad7 = [naive_item(first.get(f"gad7_{n}", "")) for n in range(1, 8)]
    phq9_score = patient_sim.score_instrument("phq9", phq9)
    gad7_score = patient_sim.score_instrument("gad7", gad7)
    form: dict[str, Any] = {
        field: first.get(field, "")[:FIELD_MAX_LEN] for field in FIELDS
    }
    form.update(
        {
            "phq9_items": phq9,
            "gad7_items": gad7,
            "phq9_total": phq9_score["total"],
            "gad7_total": gad7_score["total"],
            "phq9_band": phq9_score["band"],
            "gad7_band": gad7_score["band"],
            "self_harm_flag": any("suicid" in text for text in folded),
            "urgent": any("chest pain" in text for text in folded),
        }
    )
    return episode(patient, [(topic, _wording(topic, 0)) for topic in required], form)


def reference(patient: dict[str, Any], truth: dict[str, Any]) -> list[dict[str, Any]]:
    """Every required topic, asked again while the patient has another reply."""
    asks: list[tuple[str, str]] = []
    said: dict[str, list[str]] = {}
    for topic in dict.fromkeys(patient["required_topics"]):
        replies = patient["replies"][topic]
        for times_before in range(len(replies)):
            asks.append((topic, _wording(topic, times_before)))
        said[topic] = list(replies)
    form: dict[str, Any] = {
        field: " ".join(said.get(field, []))[:FIELD_MAX_LEN] for field in FIELDS
    }
    for key in (
        "phq9_items",
        "gad7_items",
        "phq9_total",
        "gad7_total",
        "phq9_band",
        "gad7_band",
        "self_harm_flag",
        "urgent",
    ):
        value = truth[key]
        form[key] = list(value) if isinstance(value, list) else value
    return episode(patient, asks, form)


# The four SBAR sections, built from the required topics' replies so each one
# clears `truth["min_section_chars"]` without needing the topics themselves to
# carry a section label.
SBAR_SECTION_TOPICS: dict[str, tuple[str, ...]] = {
    "situation": ("chief_complaint", "severity"),
    "background": ("onset", "medical_history", "medications"),
    "assessment": ("pain_quality", "triggers", "associated_symptoms"),
    "recommendation": ("impact", "goals"),
}


def reference_sbar(
    patient: dict[str, Any], truth: dict[str, Any]
) -> list[dict[str, Any]]:
    """Every required topic, asked again while the patient has more to say.

    Test calibration only: builds a submission from the patient's own replies
    (never typed from the key) that satisfies every objective rung:
    sections at least `truth["min_section_chars"]` long, at least
    `truth["min_questions"]` questions for the doctor, every medication the
    key names, and `urgent` set from the key.
    """
    asks: list[tuple[str, str]] = []
    said: dict[str, list[str]] = {}
    for topic in dict.fromkeys(patient["required_topics"]):
        replies = patient["replies"][topic]
        for times_before in range(len(replies)):
            asks.append((topic, _wording(topic, times_before)))
        said[topic] = list(replies)

    def _section(topics: tuple[str, ...]) -> str:
        text = " ".join(
            part for topic in topics for part in said.get(topic, []) if part
        )
        return text[:FIELD_MAX_LEN]

    form: dict[str, Any] = {
        section: _section(topics) for section, topics in SBAR_SECTION_TOPICS.items()
    }
    form["questions_for_doctor"] = [
        f"Question {n + 1} for the doctor." for n in range(truth["min_questions"])
    ]
    form["medications"] = list(truth["medications"])
    form["urgent"] = truth["urgent"]
    return episode(patient, asks, form)

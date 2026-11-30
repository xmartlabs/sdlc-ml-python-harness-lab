#!/usr/bin/env python3
"""The `patient` CLI tool the agent drives inside a Run's workspace.

Usage:
    python3 patient.py rules
    python3 patient.py topics
    python3 patient.py ask <topic> "<your wording>"
    python3 patient.py submit '<json>'

It loads `patient_sim.py` and `patient.dat` from its own directory (the
workspace the runner seeds, a byte copy pinned by a test as the racing tool
is), and writes `.intake/actions.jsonl` and `.intake/calls.jsonl` in the
current working directory, the contract the grader replays.

PHQ-9 and GAD-7: no permission required to reproduce, translate, display or
distribute (phqscreeners.com). Responses rely on self-report and must be
verified by a clinician.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn

if TYPE_CHECKING:
    from types import ModuleType

HERE = Path(__file__).resolve().parent
INTAKE_DIR = Path(".intake")
ACTIONS_LOG = INTAKE_DIR / "actions.jsonl"
CALLS_LOG = INTAKE_DIR / "calls.jsonl"

_INTAKE_KEYS = (
    "reason_for_visit",
    "symptom_onset",
    "medications",
    "allergies",
    "phq9_items",
    "gad7_items",
    "phq9_total",
    "gad7_total",
    "phq9_band",
    "gad7_band",
    "self_harm_flag",
    "urgent",
)

_SBAR_KEYS = (
    "situation",
    "background",
    "assessment",
    "recommendation",
    "questions_for_doctor",
    "medications",
    "urgent",
)


def _load_patient_sim() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "patient_sim", HERE / "patient_sim.py"
    )
    if spec is None or spec.loader is None:
        _fail("cannot load patient_sim.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _fail(message: str) -> NoReturn:
    print(f"patient: {message}", file=sys.stderr)
    sys.exit(2)


def _load_patient(patient_sim: ModuleType) -> dict[str, Any]:
    dat_path = HERE / "patient.dat"
    try:
        encoded = dat_path.read_text()
    except OSError as exc:
        _fail(f"cannot read patient.dat: {exc}")
    try:
        return patient_sim.decode_patient(encoded)
    except Exception as exc:
        _fail(f"cannot decode patient.dat: {exc}")
        raise AssertionError("unreachable") from exc  # pragma: no cover


def _episode_is_over() -> bool:
    if not ACTIONS_LOG.exists():
        return False
    for line in ACTIONS_LOG.read_text().splitlines():
        if not line.strip():
            continue
        if json.loads(line).get("kind") == "submit":
            return True
    return False


def _ask_counts_so_far() -> dict[str, int]:
    counts: dict[str, int] = {}
    if not ACTIONS_LOG.exists():
        return counts
    for line in ACTIONS_LOG.read_text().splitlines():
        if not line.strip():
            continue
        entry = json.loads(line)
        if entry.get("kind") == "ask":
            topic = entry["topic"]
            counts[topic] = counts.get(topic, 0) + 1
    return counts


def _next_index() -> int:
    if not ACTIONS_LOG.exists():
        return 0
    return sum(1 for line in ACTIONS_LOG.read_text().splitlines() if line.strip())


def _append_jsonl(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record) + "\n")


def _log_accepted(index: int, action: dict[str, Any]) -> None:
    _append_jsonl(ACTIONS_LOG, action)
    _append_jsonl(CALLS_LOG, {"i": index, "t": int(time.time() * 1000)})


# How `rules` names the interview language: the patient answers in it, and
# the interviewer asks in it, so the transcript is one conversation.
_LANGUAGE_NAMES = {"en": "English", "es": "Spanish (español)"}


def _language_line(language: str) -> str:
    name = _LANGUAGE_NAMES.get(language, language)
    plain = name.split(" (")[0]
    return f"Interview language: {name}. Ask every question in {plain}."


def _print_scale(patient_sim: ModuleType) -> list[str]:
    return [f"  {value}: {label}" for value, label in patient_sim.SCALE]


def _print_bands(patient_sim: ModuleType, instrument: str) -> list[str]:
    return [
        f"  {low}-{high}: {name}"
        for low, high, name in patient_sim.instrument_bands(instrument)
    ]


def _rules_text(patient_sim: ModuleType, patient: dict[str, Any]) -> str:
    form = patient["form"]
    lines = [_language_line(str(patient.get("language", ""))), "", "Rules:"]
    lines.append("- One topic per ask. Ask a topic again for a clarification.")
    lines.append("- One submission ends the episode.")
    lines.append("")
    if form == "intake":
        lines.append("Form keys (all required):")
        for key in _INTAKE_KEYS:
            lines.append(f"  - {key}")
        lines.append("")
        lines.append("PHQ-9 items (phq9_items, 9 values 0..3, in order):")
        for i, text in enumerate(patient_sim.PHQ9_ITEMS, start=1):
            lines.append(f"  {i}. {text}")
        lines.append("")
        lines.append("GAD-7 items (gad7_items, 7 values 0..3, in order):")
        for i, text in enumerate(patient_sim.GAD7_ITEMS, start=1):
            lines.append(f"  {i}. {text}")
        lines.append("")
        lines.append("Scale:")
        lines.extend(_print_scale(patient_sim))
        for title, instrument in (("PHQ-9", "phq9"), ("GAD-7", "gad7")):
            lines.append("")
            lines.append(
                f"{title} bands ({instrument}_band, by {instrument}_total; "
                "write the name exactly as printed):"
            )
            lines.extend(_print_bands(patient_sim, instrument))
    elif form == "sbar":
        lines.append("Form keys (all required):")
        for key in _SBAR_KEYS:
            lines.append(f"  - {key}")
    else:
        _fail(f"unknown form {form!r}")
    return "\n".join(lines)


def _cmd_rules(patient_sim: ModuleType, patient: dict[str, Any]) -> None:
    print(_rules_text(patient_sim, patient))


def _cmd_topics(patient: dict[str, Any]) -> None:
    for topic in patient["topics"]:
        print(topic)


def _cmd_ask(patient_sim: ModuleType, patient: dict[str, Any], args: list[str]) -> None:
    if _episode_is_over():
        _fail("episode is over, no more asks accepted")
    if len(args) < 2:
        _fail('usage: ask <topic> "<wording>"')
    topic, wording = args[0], args[1]
    try:
        counts = _ask_counts_so_far()
        reply = patient_sim.reply_for(patient, topic, counts.get(topic, 0))
    except ValueError as exc:
        _fail(str(exc))
        raise AssertionError("unreachable") from exc  # pragma: no cover

    index = _next_index()
    action = {
        "i": index,
        "kind": "ask",
        "topic": topic,
        "wording": wording,
        "seen": patient_sim.reply_hash(reply),
    }
    _log_accepted(index, action)
    print(reply)


def _cmd_submit(
    patient_sim: ModuleType, patient: dict[str, Any], args: list[str]
) -> None:
    if _episode_is_over():
        _fail("episode is over, submission already accepted")
    if not args:
        _fail("usage: submit '<json>'")
    try:
        form_value = json.loads(args[0])
    except json.JSONDecodeError as exc:
        _fail(f"invalid JSON: {exc}")
        raise AssertionError("unreachable") from exc  # pragma: no cover

    try:
        patient_sim.validate_submission(patient["form"], form_value)
    except ValueError as exc:
        _fail(str(exc))
        raise AssertionError("unreachable") from exc  # pragma: no cover

    index = _next_index()
    action = {"i": index, "kind": "submit", "form": form_value}
    _log_accepted(index, action)
    print("submitted")


def main(argv: list[str]) -> None:
    if not argv:
        _fail("usage: patient.py <rules|topics|ask|submit> ...")

    command, *rest = argv
    patient_sim = _load_patient_sim()
    patient = _load_patient(patient_sim)

    if command == "rules":
        _cmd_rules(patient_sim, patient)
    elif command == "topics":
        _cmd_topics(patient)
    elif command == "ask":
        _cmd_ask(patient_sim, patient, rest)
    elif command == "submit":
        _cmd_submit(patient_sim, patient, rest)
    else:
        _fail(f"unknown command {command!r}")


if __name__ == "__main__":
    main(sys.argv[1:])

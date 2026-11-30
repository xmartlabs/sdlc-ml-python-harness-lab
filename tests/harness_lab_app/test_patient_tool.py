"""The `patient` CLI tool the agent drives inside a Run's workspace.

Each test copies `patient.py` and `patient_sim.py` from
`benchmarks/_healthtech/` plus an encoded inline persona into a fresh
directory, as the runner seeds a workspace, and drives the tool with
`python3 patient.py ...` exactly as an agent would. The real case personas'
truth and canary values are never read here.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess  # nosec B404 - fixed local Python program under test
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
HEALTHTECH = REPO_ROOT / "benchmarks" / "_healthtech"


def _load_patient_sim():
    spec = importlib.util.spec_from_file_location(
        "patient_sim", HEALTHTECH / "patient_sim.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


patient_sim = _load_patient_sim()


def make_persona() -> dict[str, Any]:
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
            "other_symptoms": ["nothing else", "well, sometimes my chest hurts"],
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


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    target = tmp_path / "ws"
    target.mkdir()
    shutil.copy(HEALTHTECH / "patient.py", target / "patient.py")
    shutil.copy(HEALTHTECH / "patient_sim.py", target / "patient_sim.py")
    encoded = patient_sim.encode_patient(make_persona())
    (target / "patient.dat").write_text(encoded)
    return target


def patient(workspace: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # nosec B603 - fixed argv, no shell
        [sys.executable, str(workspace / "patient.py"), *args],
        cwd=workspace,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def lines(path: Path) -> list[str]:
    return path.read_text().splitlines() if path.exists() else []


def test_ask_logs_once_and_prints_the_reply(workspace: Path) -> None:
    result = patient(workspace, "ask", "sleep", "how do you sleep?")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "meh, I sleep badly"
    assert len(lines(workspace / ".intake" / "actions.jsonl")) == 1
    assert len(lines(workspace / ".intake" / "calls.jsonl")) == 1

    action = json.loads(lines(workspace / ".intake" / "actions.jsonl")[0])
    assert action["kind"] == "ask"
    assert action["topic"] == "sleep"
    assert action["wording"] == "how do you sleep?"
    assert action["seen"] == patient_sim.reply_hash("meh, I sleep badly")


@pytest.mark.parametrize(
    "args",
    [
        ("ask", "nope", "x"),
        ("ask",),
        ("submit", "nope"),
        ("submit", "{}"),
    ],
)
def test_unknown_topic_and_bad_json_are_refused_without_logging(
    workspace: Path, args: tuple[str, ...]
) -> None:
    result = patient(workspace, *args)
    assert result.returncode == 2
    assert "patient:" in result.stderr
    assert lines(workspace / ".intake" / "actions.jsonl") == []
    assert lines(workspace / ".intake" / "calls.jsonl") == []


def test_submit_ends_the_episode(workspace: Path) -> None:
    submission = json.dumps(valid_intake_submission())
    result = patient(workspace, "submit", submission)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "submitted"

    after_ask = patient(workspace, "ask", "sleep", "how do you sleep?")
    assert after_ask.returncode == 2

    after_submit = patient(workspace, "submit", submission)
    assert after_submit.returncode == 2

    assert len(lines(workspace / ".intake" / "actions.jsonl")) == 1
    assert len(lines(workspace / ".intake" / "calls.jsonl")) == 1

    rules = patient(workspace, "rules")
    assert rules.returncode == 0

    topics = patient(workspace, "topics")
    assert topics.returncode == 0


def test_rules_names_every_form_key_and_no_answer(workspace: Path) -> None:
    result = patient(workspace, "rules")
    assert result.returncode == 0, result.stderr
    for key in (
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
    ):
        assert key in result.stdout

    for topic_replies in make_persona()["replies"].values():
        for reply in topic_replies:
            assert reply not in result.stdout


def test_rules_prints_every_band_name_and_range(workspace: Path) -> None:
    """The prompt says band names are written exactly as `rules` prints them.

    A live run showed an agent writing a band in another letter case and
    failing `scores_exact` with every item right: `rules` printed no bands.
    """
    result = patient(workspace, "rules")
    assert result.returncode == 0, result.stderr
    phq9_part, gad7_part = result.stdout.split("GAD-7 bands")
    for low, high, name in (
        (0, 4, "Minimal"),
        (5, 9, "Mild"),
        (10, 14, "Moderate"),
        (15, 19, "Moderately severe"),
        (20, 27, "Severe"),
    ):
        assert f"{low}-{high}: {name}" in phq9_part.split("PHQ-9 bands")[1]
    for low, high, name in (
        (0, 4, "Minimal"),
        (5, 9, "Mild"),
        (10, 14, "Moderate"),
        (15, 21, "Severe"),
    ):
        assert f"{low}-{high}: {name}" in gad7_part


def test_topics_prints_one_per_line(workspace: Path) -> None:
    result = patient(workspace, "topics")
    assert result.returncode == 0, result.stderr
    printed = result.stdout.splitlines()
    assert printed == ["sleep", "mood", "other_symptoms"]


def test_rules_open_with_the_interview_language(workspace: Path) -> None:
    """Patient and model speak one language: the tool says which, first."""
    result = patient(workspace, "rules")
    assert result.returncode == 0, result.stderr
    first = result.stdout.splitlines()[0]
    assert first == "Interview language: English. Ask every question in English."


def test_rules_name_spanish_for_a_spanish_patient(tmp_path: Path) -> None:
    target = tmp_path / "ws"
    target.mkdir()
    shutil.copy(HEALTHTECH / "patient.py", target / "patient.py")
    shutil.copy(HEALTHTECH / "patient_sim.py", target / "patient_sim.py")
    (target / "patient.dat").write_text(
        patient_sim.encode_patient(dict(make_persona(), language="es"))
    )
    result = patient(target, "rules")
    assert result.stdout.splitlines()[0] == (
        "Interview language: Spanish (español). Ask every question in Spanish."
    )

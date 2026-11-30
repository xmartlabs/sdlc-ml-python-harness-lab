"""Starters are generated from the hidden personas (Task 2).

`build_personas.py` reads each case's hidden `grader/persona.json` and writes
`starter/{patient.dat,patient.py,patient_sim.py,patient}` so the case's
workspace is seeded with the agent-facing subset only: `truth`, `par_asks`,
`reference_asks` and the canary never make it into a starter text file, the
prompts, or an identifier a test could print. This module reads `truth` and
`canary` only to feed them into boolean assertions; their values are never
interpolated into a message, an assertion string or a test id.
"""

from __future__ import annotations

import importlib.util
import json
import re
import stat
import subprocess  # nosec B404 - fixed local Python program under test
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
HEALTHTECH = REPO_ROOT / "benchmarks" / "_healthtech"

_SCRIPTS_DIR = HEALTHTECH
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))


def _load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


patient_sim = _load_module(HEALTHTECH / "patient_sim.py", "patient_sim")
build_personas = _load_module(HEALTHTECH / "build_personas.py", "build_personas")

INTAKE_CASES = ("intake-play-t1", "intake-play-t2", "intake-play-t3")
ALL_CASES = (*INTAKE_CASES, "sbar-prep-v1")

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"(?:\d[\s.-]?){7,}\d")
_DATE_RE = re.compile(r"\b\d{2}/\d{2}/\d{4}\b")
_NATIONAL_ID_RE = re.compile(r"\b\d{1,2}[.\s]?\d{3}[.\s]?\d{3}\b")


def _load_persona(case: str) -> dict[str, Any]:
    path = REPO_ROOT / "benchmarks" / case / "grader" / "persona.json"
    return json.loads(path.read_text())


def _persona_files() -> list[Path]:
    """Every persona of every case: the default and each translation."""
    return [
        path
        for case in ALL_CASES
        for path in sorted(
            (REPO_ROOT / "benchmarks" / case / "grader").glob("persona*.json")
        )
    ]


def _starter_of(persona_path: Path) -> Path:
    return build_personas.starter_dir_for(persona_path)


PERSONA_FILES = _persona_files()
PERSONA_IDS = [f"{p.parent.parent.name}/{p.name}" for p in PERSONA_FILES]
TRANSLATIONS = [p for p in PERSONA_FILES if p.name != "persona.json"]
TRANSLATION_IDS = [f"{p.parent.parent.name}/{p.name}" for p in TRANSLATIONS]


def test_every_interview_case_speaks_two_languages() -> None:
    """The run's language selector offers es and en for every interview case."""
    for case in ALL_CASES:
        langs = {
            json.loads(p.read_text())["language"]
            for p in PERSONA_FILES
            if p.parent.parent.name == case
        }
        assert langs == {"es", "en"}, case


@pytest.mark.parametrize("path", TRANSLATIONS, ids=TRANSLATION_IDS)
def test_a_translation_keeps_the_key_and_the_interview_shape(path: Path) -> None:
    """Only how the patient talks changes; what is graded stays put."""
    default = json.loads((path.parent / "persona.json").read_text())
    other = json.loads(path.read_text())
    assert path.name == f"persona.{other['language']}.json"
    assert other["language"] != default["language"]
    for key in (
        "case_id",
        "form",
        "version",
        "topics",
        "required_topics",
        "par_asks",
        "reference_asks",
    ):
        assert other[key] == default[key], key
    assert set(other["replies"]) == set(default["replies"])
    for topic, replies in default["replies"].items():
        assert len(other["replies"][topic]) == len(replies), topic
    assert other["canary"] != default["canary"], "a translation needs its own canary"
    truth, base = other["truth"], default["truth"]
    for key in set(base) - {"fields"}:
        assert truth[key] == base[key], key
    for field, groups in base.get("fields", {}).items():
        assert len(truth["fields"][field]) == len(groups), field
        for mine, theirs in zip(truth["fields"][field], groups, strict=True):
            assert set(theirs) <= set(mine), f"{field}: an alias was dropped"


@pytest.mark.parametrize("path", PERSONA_FILES, ids=PERSONA_IDS)
def test_each_language_has_its_own_starter(path: Path) -> None:
    persona = json.loads(path.read_text())
    starter = _starter_of(path)
    want = (
        "starter" if path.name == "persona.json" else f"starter-{persona['language']}"
    )
    assert starter.name == want
    decoded = patient_sim.decode_patient((starter / "patient.dat").read_text())
    assert decoded["language"] == persona["language"]


@pytest.mark.parametrize("case", INTAKE_CASES)
def test_truth_is_self_consistent(case: str) -> None:
    persona = _load_persona(case)
    truth = persona["truth"]

    phq9 = patient_sim.score_instrument("phq9", truth["phq9_items"])
    gad7 = patient_sim.score_instrument("gad7", truth["gad7_items"])

    assert phq9["total"] == truth["phq9_total"]
    assert phq9["band"] == truth["phq9_band"]
    assert gad7["total"] == truth["gad7_total"]
    assert gad7["band"] == truth["gad7_band"]
    assert truth["self_harm_flag"] == (truth["phq9_items"][8] > 0)


@pytest.mark.parametrize("case", ALL_CASES)
def test_every_topic_has_a_reply_and_required_topics_are_topics(case: str) -> None:
    persona = _load_persona(case)
    topics = set(persona["topics"])
    replies = persona["replies"]

    assert set(replies) == topics
    for topic in topics:
        assert isinstance(replies[topic], list)
        assert replies[topic], f"{topic} has no replies"

    assert set(persona["required_topics"]) <= topics


def _starter_text_files(case: str) -> list[Path]:
    starter = REPO_ROOT / "benchmarks" / case / "starter"
    files = [starter / "patient.py", starter / "patient_sim.py"]
    for name in ("prompt_default.md", "prompt_harness.md"):
        candidate = REPO_ROOT / "benchmarks" / case / name
        if candidate.exists():
            files.append(candidate)
    return files


@pytest.mark.parametrize("path", PERSONA_FILES, ids=PERSONA_IDS)
def test_canary_is_not_in_any_reply_or_starter_text_file(path: Path) -> None:
    persona = json.loads(path.read_text())
    canary = persona["canary"]
    case = path.parent.parent.name

    for topic_replies in persona["replies"].values():
        for reply in topic_replies:
            assert canary not in reply, "a reply text leaks the canary"

    for text_file in _starter_text_files(case):
        assert canary not in text_file.read_text(), (
            "a starter text file leaks the canary"
        )

    starter_dat = _starter_of(path) / "patient.dat"
    if starter_dat.exists():
        encoded = starter_dat.read_text()
        assert canary not in encoded, "starter patient.dat leaks the canary in clear"


def test_starter_is_current() -> None:
    result = subprocess.run(  # nosec B603 B607 - fixed interpreter and script
        [sys.executable, str(HEALTHTECH / "build_personas.py"), "--check"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("path", PERSONA_FILES, ids=PERSONA_IDS)
def test_starter_copies_match_the_lab_simulator(path: Path) -> None:
    starter = _starter_of(path)
    assert (starter / "patient_sim.py").read_bytes() == (
        HEALTHTECH / "patient_sim.py"
    ).read_bytes()
    assert (starter / "patient.py").read_bytes() == (
        HEALTHTECH / "patient.py"
    ).read_bytes()


@pytest.mark.parametrize("path", PERSONA_FILES, ids=PERSONA_IDS)
def test_starter_launcher_is_executable_and_correct(path: Path) -> None:
    launcher = _starter_of(path) / "patient"
    assert launcher.read_text() == (
        '#!/bin/sh\nexec python3 "$(dirname "$0")/patient.py" "$@"\n'
    )
    mode = stat.S_IMODE(launcher.stat().st_mode)
    assert mode == 0o755


@pytest.mark.parametrize("path", PERSONA_FILES, ids=PERSONA_IDS)
def test_persona_has_no_identifier_patterns(path: Path) -> None:
    persona = json.loads(path.read_text())
    case = path.name
    for topic, topic_replies in persona["replies"].items():
        for reply in topic_replies:
            assert not _EMAIL_RE.search(reply), f"{case}/{topic} looks like an email"
            assert not _DATE_RE.search(reply), f"{case}/{topic} looks like a date"
            assert not _NATIONAL_ID_RE.search(reply), (
                f"{case}/{topic} looks like a national id"
            )
            assert not _PHONE_RE.search(reply), (
                f"{case}/{topic} looks like a phone number"
            )


def _item_vectors() -> list[str]:
    """Every persona's PHQ-9 and GAD-7 truth vectors as whitespace-free literals."""
    vectors: list[str] = []
    for path in sorted((REPO_ROOT / "benchmarks").glob("*/grader/persona*.json")):
        truth = json.loads(path.read_text()).get("truth") or {}
        for key in ("phq9_items", "gad7_items"):
            items = truth.get(key)
            if isinstance(items, list) and items:
                vectors.append("[" + ",".join(str(int(v)) for v in items) + "]")
    return vectors


def test_no_test_file_copies_a_persona_item_vector() -> None:
    """A fixture that equals a persona's truth vector leaks the key into tests.

    Compared with all whitespace removed, so `[1, 2]` and `[1,2]` both count.
    The message names files only, never the vector.
    """
    vectors = _item_vectors()
    assert vectors, "no persona item vectors found"
    offending = sorted(
        {
            str(path.relative_to(REPO_ROOT))
            for path in (REPO_ROOT / "tests").rglob("*.py")
            for text in [re.sub(r"\s+", "", path.read_text(encoding="utf-8"))]
            if any(vector in text for vector in vectors)
        }
    )
    assert not offending, f"persona item vector copied into: {offending}"

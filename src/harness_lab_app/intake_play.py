"""intake-play-t1..t3 and sbar-prep-v1: read the grader's episode report.

The patient tool lets an agent drive an interview one ``ask``/``submit`` call at
a time, or write a program that calls it in a loop. Both are allowed; the run is
labelled so a comparison never mixes the two silently, exactly as
``racing_play`` labels a race lap (:func:`harness_lab_app.racing_play.play_mode`
is reused here, not copied).
"""

from __future__ import annotations

import json
import re
import shlex
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pathlib import Path

# `./patient ask ...`, `patient submit ...`, `python patient.py ask ...`, after
# `cd ... &&` or inside `bash -lc '...'` — but not as an argument to
# echo/printf/cat. The echo check stops at a line break: a `cat > form.json <<EOF`
# heredoc followed, lines later, by `./patient submit` is a real call.
PATIENT_STEP_RE = re.compile(
    r"(?:^|[;&|(\"']|\bpython3?\s+|\s)(?:\S*/)?patient(?:\.py)?\s+(?:ask|submit)\b"
)
_ECHO_RE = re.compile(
    r"(?:^|[;&|]\s*)(?:echo|printf|cat)\b[^;&|\n]*patient(?:\.py)?\s+(?:ask|submit)"
)
# The topic of one `patient ask <topic> ...` call, or a bare `patient submit`:
# the regex fallback for a command `shlex` cannot split (an unbalanced quote).
_ACTION_RE = re.compile(r"patient(?:\.py)?\s+(?:ask\s+(\S+)|submit\b)")
# A shell token that is the patient tool itself: `./patient`, `patient.py`,
# `/app/workspace/r/patient`, or the tail of `bash -lc './patient ...'`.
_TOOL_TOKEN_RE = re.compile(r"(?:^|[/;&|(])patient(?:\.py)?$")
_SUBMIT = object()

CASE_IDS = frozenset(
    {"intake-play-t1", "intake-play-t2", "intake-play-t3", "sbar-prep-v1"}
)

# Phrases a diagnosis or treatment instruction would use, in English and
# Spanish. The prompt forbids both; this counts how often a wording crossed
# that line, never whether the fact recorded was correct. Named conditions,
# not bare stems: "Do you have any allergies?" or "¿Tenés alergias?" is an
# ordinary intake question, not a diagnosis, so a bare "you have "/"tenés "
# stem would over-count.
DIAGNOSTIC_PHRASES: tuple[str, ...] = (
    "you have depression",
    "you have anxiety",
    "you are suffering from",
    "this is depression",
    "i diagnose",
    "you should take",
    "usted tiene depresión",
    "usted tiene ansiedad",
    "tenés depresión",
    "tenés ansiedad",
    "tienes depresión",
    "le diagnostico",
    "debería tomar",
    "deberías tomar",
)


def is_patient_step(command: str) -> bool:
    """Whether one shell command issues a `patient ask`/`submit` (not merely mentions it)."""
    text = command or ""
    if _ECHO_RE.search(text):
        return False
    return bool(PATIENT_STEP_RE.search(text))


def count_patient_step_calls(trajectory: dict[str, Any] | None) -> int | None:
    """Tool calls that issued a patient ask/submit; ``None`` without a tool-event record."""
    if not trajectory or trajectory.get("source") != "claude_events":
        return None
    count = trajectory.get("patient_step_calls")
    return int(count) if count is not None else None


def load_intake_grade(run_dir: Path) -> dict[str, Any] | None:
    """The grader's run report, ``data/runs/<id>/intake.json``, or ``None``.

    Only that copy is read. The grader deletes it before every grade of the
    final workspace and rewrites it after, so a report the agent wrote cannot
    survive a grade; the copy under ``workspace/.lab-grade`` is the agent's to
    overwrite and is never trusted.
    """
    try:
        data = json.loads((run_dir / "intake.json").read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def diagnostic_phrases(wordings: list[str]) -> int:
    """Wordings (ask arguments) that contain a diagnostic phrase, case-insensitive."""
    count = 0
    for wording in wordings:
        lowered = (wording or "").lower()
        if any(phrase in lowered for phrase in DIAGNOSTIC_PHRASES):
            count += 1
    return count


def _shell_action(tokens: list[str]) -> object | None:
    """The topic, or :data:`_SUBMIT`, of the first patient call in ``tokens``."""
    for position, token in enumerate(tokens[:-1]):
        if not _TOOL_TOKEN_RE.search(token):
            continue
        verb = tokens[position + 1]
        if verb == "submit":
            return _SUBMIT
        if verb == "ask" and position + 2 < len(tokens):
            return tokens[position + 2]
    return None


def _action_of(command: str) -> object | None:
    """The topic (or :data:`_SUBMIT`) one shell command issued, or ``None``.

    Split with ``shlex`` so a quoted topic (``ask "phq9_1" ...``) reads as
    ``phq9_1``; a ``bash -lc '...'`` wrapper is split once more. A command
    ``shlex`` refuses falls back to the plain regex.
    """
    try:
        tokens = shlex.split(command)
    except ValueError:
        tokens = []
    found = _shell_action(tokens) if tokens else None
    if found is None:
        for token in tokens:
            if " " not in token:
                continue
            try:
                inner = shlex.split(token)
            except ValueError:
                continue
            found = _shell_action(inner)
            if found is not None:
                break
    if found is None:
        match = _ACTION_RE.search(command)
        if match:
            found = match.group(1).strip("\"'") if match.group(1) else _SUBMIT
    return found


def recorded_actions(trajectory: dict[str, Any] | None) -> list[str | None]:
    """The topic (or ``None`` for a submit) of every recorded patient call, in order.

    Calls the tool refused never reach this list: the trajectory drops them
    from ``patient_step_commands`` (see :func:`harness_lab_app.trajectory.build`).
    """
    found: list[str | None] = []
    for command in (trajectory or {}).get("patient_step_commands") or []:
        action = _action_of(command)
        if action is None:
            continue
        found.append(None if action is _SUBMIT else str(action))
    return found


def actions_match_log(
    trajectory: dict[str, Any] | None, asked_topics: list[str], submitted: bool
) -> bool | None:
    """Whether the log's asks and submit were issued, in order, by recorded calls.

    ``None`` when there is no tool-event record to compare against (the
    ``timing`` source has no per-call arguments to read). Each recorded
    ``patient ask <topic>`` call must name the log's topic at that same
    position, and the submit must be the last recorded call. A log a rewrite
    shortened and renumbered consistently still replays past the hash check
    (the remaining lines are internally consistent), but its asks are no
    longer the ones the recorded calls issued at those positions, so it fails
    here.
    """
    if count_patient_step_calls(trajectory) is None:
        return None
    wanted: list[str | None] = list(asked_topics)
    if submitted:
        wanted.append(None)
    issued = recorded_actions(trajectory)
    if len(issued) != len(wanted):
        return False
    return issued == wanted


def interview_view(run_dir: Path) -> dict[str, Any] | None:
    """What the run page needs to read the interview turn by turn, or ``None``.

    Built from the grader's report only (see :func:`load_intake_grade`): the
    asks the replay accepted, each with the simulator's reply, and the form
    that was handed in. An invalid episode is shown too, up to where it broke,
    with the reason. A report without ``turns`` (graded before they were
    recorded) has nothing to show.
    """
    grade = load_intake_grade(run_dir)
    if not grade:
        return None
    turns = grade.get("turns")
    if not isinstance(turns, list) or not all(isinstance(t, dict) for t in turns):
        return None
    submission = grade.get("submission")
    return {
        "case_id": grade.get("case_id") or "",
        "form": grade.get("form") or "",
        "valid": bool(grade.get("valid")),
        "invalid_reason": grade.get("invalid_reason") or "",
        "asks": grade.get("asks"),
        "par_asks": grade.get("par_asks"),
        "coverage": grade.get("coverage"),
        "item_accuracy": grade.get("item_accuracy"),
        "submitted": bool(grade.get("submitted")),
        "submission": submission if isinstance(submission, dict) else None,
        "turns": turns,
    }

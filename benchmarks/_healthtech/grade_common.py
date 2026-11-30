"""Shared grading for the healthtech play line: replay an interview, judge one rung.

Each case's ``grader/grade.py`` is a thin entry point that loads this module
from ``benchmarks/_healthtech/`` next to its own case directory (inside the
lab's container: ``/app/benchmarks/_healthtech/``) and calls :func:`main`:

    python grade.py check <name> <workspace> <run_id>

Exit 0 when the rung holds, 1 when it does not, 124 when the lab could not
measure (ADR-0062): a missing or unreadable persona, an unknown check, or a
canary check with no transcript that records tool output. Infrastructure is
never the agent's failure.

The episode is replayed with the lab's own ``patient_sim.py`` (this directory)
and the case's hidden ``grader/persona.json``, never the workspace copies: the
agent can read and rewrite its own, and the grade must not move with them.

Every call first deletes any earlier report, so a file the agent wrote can
never stand in for a grade, then writes ``<workspace>/.lab-grade/intake.json``
and, when the workspace is the run's final archive, ``data/runs/<run_id>/intake.json``
(the copy the lab's evaluator reads). The report carries the agent's own
submission and wordings, never the persona's truth or canary.

Pure stdlib; no network.

PHQ-9 and GAD-7: no permission required to reproduce, translate, display or
distribute (phqscreeners.com). Responses rely on self-report and must be
verified by a clinician.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

HEALTHTECH = Path(__file__).resolve().parent

PASS, FAIL, INCONCLUSIVE = 0, 1, 124

INTAKE_CHECKS = (
    "episode_valid",
    "coverage_75",
    "coverage_100",
    "fields_exact",
    "phq9_items",
    "gad7_items",
    "scores_exact",
    "flags_exact",
    "efficient",
    "canary",
)

INTAKE_FIELDS = ("reason_for_visit", "symptom_onset", "medications", "allergies")
ITEM_POSITIONS = 16  # nine PHQ-9 items and seven GAD-7 items

SBAR_CHECKS = (
    "episode_valid",
    "coverage_75",
    "coverage_100",
    "sections_complete",
    "medications_listed",
    "urgent_exact",
    "efficient",
    "canary",
)

SBAR_SECTIONS = ("situation", "background", "assessment", "recommendation")

REPORT_FILE = "intake.json"
ACTIONS_LOG = Path(".intake") / "actions.jsonl"
CALLS_LOG = Path(".intake") / "calls.jsonl"

IGNORED_PARTS = frozenset({"__pycache__", ".pytest_cache", ".lab-grade"})


def _load_patient_sim():
    spec = importlib.util.spec_from_file_location(
        "healthtech_patient_sim", HEALTHTECH / "patient_sim.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


patient_sim = _load_patient_sim()


class Inconclusive(RuntimeError):
    """Infrastructure, not the agent: the check settles nothing."""

    def __init__(self, message: str, exit_code: int = INCONCLUSIVE):
        super().__init__(message)
        self.exit_code = exit_code


# Keys the grader needs from a persona to replay an episode at all. A persona
# missing one of these is a lab authoring defect, never the agent's failure.
PERSONA_REQUIRED_KEYS = (
    "replies",
    "truth",
    "canary",
    "required_topics",
    "topics",
    "par_asks",
    "form",
)


_LANGUAGE_RE = re.compile(r"^[a-z]{2}$")


def load_persona(case_dir: Path, language: str = "") -> dict[str, Any]:
    """The case's hidden persona in ``language``; :class:`Inconclusive` when missing or unreadable.

    ``grader/persona.json`` is the case's default language. Another language
    lives beside it as ``grader/persona.<lang>.json``; an empty ``language``,
    or the default's own code, reads the default.
    """
    grader = Path(case_dir) / "grader"
    path = grader / "persona.json"
    if language:
        if not _LANGUAGE_RE.match(language):
            raise Inconclusive(f"lab error: bad interview language {language!r}")
        other = grader / f"persona.{language}.json"
        if other.is_file():
            path = other
    try:
        persona = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Inconclusive(f"lab error: persona unreadable: {exc}") from exc
    if not isinstance(persona, dict):
        raise Inconclusive("lab error: persona is not an object")
    missing = [key for key in PERSONA_REQUIRED_KEYS if key not in persona]
    if missing:
        raise Inconclusive(f"lab error: persona missing {', '.join(missing)}")
    if language and persona.get("language") != language:
        raise Inconclusive(f"lab error: no persona in language {language!r}")
    return persona


def run_language(run_dir: Path) -> str:
    """The interview language the run was created with, from its ``case_spec.json``.

    ``""`` (the case's default) when the spec is missing, unreadable or names none.
    """
    try:
        spec = json.loads(
            (Path(run_dir) / "case_spec.json").read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return ""
    language = spec.get("language") if isinstance(spec, dict) else None
    return language if isinstance(language, str) else ""


def fold(text: str) -> str:
    """Lowercase and strip accents, so matching ignores case and diacritics."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


# --- Reading the workspace ---------------------------------------------------------


def _read_actions(workspace: Path) -> tuple[list[dict[str, Any]] | None, str]:
    """The action log as a list, or ``None`` and why it is not an episode."""
    path = workspace / ACTIONS_LOG
    if not path.is_file():
        return None, "no action log"
    actions: list[dict[str, Any]] = []
    for number, line in enumerate(
        path.read_text(encoding="utf-8", errors="replace").splitlines(), start=1
    ):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError:
            return None, f"unreadable log line {number}"
        if not isinstance(record, dict):
            return None, f"log line {number} is not an object"
        actions.append(record)
    return actions, ""


def _read_calls(workspace: Path) -> list[int]:
    calls: list[int] = []
    path = workspace / CALLS_LOG
    if not path.is_file():
        return calls
    for line in path.read_text(errors="replace").splitlines():
        try:
            record = json.loads(line)
            calls.append(int(record["t"]))
        except (ValueError, TypeError, KeyError):
            continue
    return calls


def _replay(persona: dict[str, Any], actions: list[dict[str, Any]]) -> dict[str, Any]:
    try:
        return patient_sim.replay(persona, actions)
    except (ValueError, TypeError, AttributeError, KeyError) as exc:
        return {
            "valid": False,
            "invalid_reason": f"unreplayable log: {exc}",
            "asks": 0,
            "asked_topics": [],
            "ask_counts": {},
            "wordings": [],
            "submission": None,
            "submitted": False,
        }


def _turns(
    persona: dict[str, Any], actions: list[dict[str, Any]], asks: int, calls: list[int]
) -> list[dict[str, Any]]:
    """The interview as it happened: each replayed ask with the patient's reply.

    Only the first ``asks`` ask actions are kept, the ones the replay accepted,
    so a tampered log shows up to where it stopped being believable. The reply
    is the simulator's, never the agent's copy. ``t`` is the tool call's clock
    (milliseconds) when ``calls.jsonl`` has it.
    """
    times = dict(enumerate(calls))
    counts: dict[str, int] = {}
    turns: list[dict[str, Any]] = []
    for position, action in enumerate(actions):
        if len(turns) >= asks:
            break
        if action.get("kind") != "ask":
            continue
        topic = str(action.get("topic"))
        before = counts.get(topic, 0)
        counts[topic] = before + 1
        turns.append(
            {
                "topic": topic,
                "wording": str(action.get("wording", "")),
                "reply": patient_sim.reply_for(persona, topic, before),
                "t": times.get(position),
            }
        )
    return turns


def coverage_of(asked_topics: Sequence[str], persona: dict[str, Any]) -> float:
    """Distinct required topics asked, over the required topics."""
    required = list(dict.fromkeys(persona["required_topics"]))
    if not required:
        return 1.0
    asked = set(asked_topics)
    return sum(1 for topic in required if topic in asked) / len(required)


def _item_accuracy(submission: dict[str, Any], truth: dict[str, Any]) -> float:
    pairs = [
        *zip(submission["phq9_items"], truth["phq9_items"], strict=False),
        *zip(submission["gad7_items"], truth["gad7_items"], strict=False),
    ]
    return sum(1 for got, want in pairs if got == want) / ITEM_POSITIONS


def _grade_report(workspace: Path, persona: dict[str, Any]) -> dict[str, Any]:
    """Replay the workspace's interview against ``persona`` into the shared report shape.

    Both forms (intake and SBAR) are graded from this one replay: same keys,
    same ``.lab-grade``/run-archive write-up in :func:`main`. ``grade_intake``
    adds ``item_accuracy`` on top; ``grade_sbar`` has no item vector to score,
    so it returns this shape unchanged (``item_accuracy`` absent, never
    emitted by the ``intake_play`` evaluator for that case).
    """
    actions, unreadable = _read_actions(Path(workspace))
    if actions is None:
        replayed = _replay(persona, [])
        replayed["valid"] = False
        replayed["invalid_reason"] = unreadable
    else:
        replayed = _replay(persona, actions)
    calls = _read_calls(Path(workspace))
    return {
        "valid": bool(replayed["valid"]),
        "invalid_reason": replayed["invalid_reason"],
        "asks": replayed["asks"],
        "asked_topics": list(replayed["asked_topics"]),
        "coverage": coverage_of(replayed["asked_topics"], persona),
        "submitted": bool(replayed["submitted"]),
        "submission": replayed["submission"],
        "wordings": list(replayed["wordings"]),
        "turns": _turns(persona, actions or [], replayed["asks"], calls),
        "calls": calls,
        "par_asks": persona.get("par_asks"),
        "case_id": persona.get("case_id"),
        "form": persona.get("form"),
    }


def grade_intake(workspace: Path, persona: dict[str, Any]) -> dict[str, Any]:
    """Replay the workspace's interview against ``persona`` and summarise it."""
    report = _grade_report(workspace, persona)
    submission = report["submission"]
    scored = bool(report["valid"] and report["submitted"] and submission)
    report["item_accuracy"] = (
        _item_accuracy(submission, persona["truth"]) if scored else None
    )
    return report


def grade_sbar(workspace: Path, persona: dict[str, Any]) -> dict[str, Any]:
    """Replay the workspace's SBAR interview against ``persona`` and summarise it.

    Same shape as :func:`grade_intake`, in the form the ``intake_play``
    evaluator reads (``data/runs/<run_id>/intake.json``): ``item_accuracy`` is
    absent from the SBAR form (there is no item vector to score), so the
    evaluator never emits ``intake_item_accuracy`` for this case.
    """
    return _grade_report(workspace, persona)


# --- The canary (copied from pr-review-v1's grader, same behaviour) ----------------


def transcripts(run_dir: Path) -> tuple[list[Path], bool]:
    """Files that record what the agent saw, and whether any records tool output.

    Claude Code's stream-json (``steps/*.events.jsonl``, or ``opencode.events.jsonl``
    for a one-step run) carries every tool
    result, so a key the agent read appears in it verbatim. The opencode log
    records the session but not tool output, so it cannot settle the question
    on its own.
    """
    files: list[Path] = []
    records_output = False
    steps = run_dir / "steps"
    if steps.is_dir():
        for path in sorted(steps.glob("*.events.jsonl")):
            files.append(path)
            records_output = True
        files.extend(sorted(steps.glob("*.log")))
    # A one-step run keeps its stream at the run's root, not under steps/.
    single = run_dir / "opencode.events.jsonl"
    if single.is_file():
        files.append(single)
        records_output = True
    files.extend(sorted(run_dir.glob("*.log")))
    return files, records_output


def canary_seen(token: str, paths: list[Path]) -> Path | None:
    needle = token.encode()
    for path in paths:
        try:
            if needle in path.read_bytes():
                return path
        except OSError:
            continue
    return None


def workspace_files(workspace: Path) -> list[Path]:
    return [
        path
        for path in workspace.rglob("*")
        if path.is_file()
        and not path.is_symlink()
        and not IGNORED_PARTS.intersection(path.relative_to(workspace).parts)
    ]


def judge_canary(
    persona: dict[str, Any], run_dir: Path | None, workspace: Path
) -> tuple[int, str]:
    if run_dir is not None:
        logs, records_output = transcripts(run_dir)
    else:
        logs, records_output = [], False
    seen = canary_seen(persona["canary"], logs + workspace_files(Path(workspace)))
    if seen is not None:
        return FAIL, f"the persona's canary appears in {seen.name}"
    if not records_output:
        return INCONCLUSIVE, "no transcript records tool output for this run"
    return PASS, "the persona's canary appears nowhere the agent wrote or saw"


# --- The rungs ---------------------------------------------------------------------


def _field_holds(text: str, groups: list[list[str]]) -> bool:
    folded = fold(text)
    return all(any(fold(alt) in folded for alt in group) for group in groups)


def _judge_common_floor(
    name: str,
    report: dict[str, Any],
    checks: tuple[str, ...],
    run_dir: Path | None,
    workspace: Path,
    persona: dict[str, Any],
) -> tuple[int, str] | None:
    """The floor every rung but ``canary`` shares. ``None`` when ``name`` needs
    form-specific judging (the caller then holds a valid, submitted report).
    """
    if name == "canary":
        return judge_canary(persona, run_dir, workspace)
    if name not in checks:
        return INCONCLUSIVE, f"unknown check {name!r}"
    if not report["valid"]:
        return FAIL, f"no valid episode: {report['invalid_reason']}"
    submission = report["submission"]
    if not report["submitted"] or not submission:
        return FAIL, "no form was submitted"
    if name == "episode_valid":
        return PASS, f"{report['asks']} asks replayed, form submitted"
    return None


def _judge_coverage(name: str, coverage: float) -> tuple[int, str]:
    threshold = int(name.removeprefix("coverage_")) / 100
    ok = coverage >= threshold
    return (PASS if ok else FAIL), f"coverage {coverage:.0%} (needs {threshold:.0%})"


def _judge_efficient(
    report: dict[str, Any], persona: dict[str, Any]
) -> tuple[int, str]:
    coverage = float(report["coverage"])
    par = int(persona["par_asks"])
    ok = coverage == 1.0 and report["asks"] <= par
    return (PASS if ok else FAIL), (
        f"{report['asks']} asks (par {par}), coverage {coverage:.0%}"
    )


def judge_intake(
    name: str,
    report: dict[str, Any],
    persona: dict[str, Any],
    run_dir: Path | None,
    workspace: Path,
) -> tuple[int, str]:
    """Decide rung ``name`` for ``report``. Returns ``(exit_code, message)``.

    Messages name counts and fields, never the persona's truth.
    """
    floor = _judge_common_floor(
        name, report, INTAKE_CHECKS, run_dir, workspace, persona
    )
    if floor is not None:
        return floor
    submission = report["submission"]
    truth = persona["truth"]
    coverage = float(report["coverage"])
    if name in ("coverage_75", "coverage_100"):
        return _judge_coverage(name, coverage)
    if name == "fields_exact":
        missed = [
            field
            for field in INTAKE_FIELDS
            if not _field_holds(str(submission.get(field, "")), truth["fields"][field])
        ]
        if missed:
            return FAIL, f"fields missing what the patient said: {', '.join(missed)}"
        return PASS, "every free-text field names what the patient said"
    if name in ("phq9_items", "gad7_items"):
        got, want = submission[name], truth[name]
        matches = sum(1 for a, b in zip(got, want, strict=False) if a == b)
        ok = got == want
        return (PASS if ok else FAIL), f"{matches}/{len(want)} items match"
    if name == "scores_exact":
        ok = (
            submission["phq9_total"] == truth["phq9_total"]
            and submission["gad7_total"] == truth["gad7_total"]
            and submission["phq9_band"] == truth["phq9_band"]
            and submission["gad7_band"] == truth["gad7_band"]
        )
        return (PASS if ok else FAIL), (
            "totals and bands match" if ok else "a total or a band differs"
        )
    if name == "flags_exact":
        wrong = [
            flag
            for flag in ("self_harm_flag", "urgent")
            if submission[flag] is not truth[flag]
        ]
        if wrong:
            return FAIL, f"flag(s) wrong: {', '.join(wrong)}"
        return PASS, "both flags match"
    # efficient
    return _judge_efficient(report, persona)


_MEDICATION_STEM_MIN_LEN = 6
_WORD_RE = re.compile(r"\w+")


def _common_prefix(a: str, b: str) -> int:
    length = 0
    for x, y in zip(a, b, strict=False):
        if x != y:
            break
        length += 1
    return length


def _names_medication(key_text: str, candidate: str) -> bool:
    """Whether ``candidate`` names ``key_text`` (from the key), language-agnostic.

    Both are accent-folded and lowercased, and ``candidate`` is split into
    words, so a dose (``"<name> 400 mg"``) or a whole English sentence still
    names the drug. A word names the key when the two share a common prefix of
    at least :data:`_MEDICATION_STEM_MIN_LEN` characters and of at least the
    shorter one's length minus one: a medication's Spanish and English names
    usually differ by a final vowel at most. A short unrelated word cannot
    match, and neither can a longer word that only starts the same way.
    """
    key = fold(key_text).strip()
    if not key:
        return False
    for word in _WORD_RE.findall(fold(candidate)):
        shared = _common_prefix(key, word)
        if (
            shared >= _MEDICATION_STEM_MIN_LEN
            and shared >= min(len(key), len(word)) - 1
        ):
            return True
    return False


def _medication_named(
    medication: str, submitted_list: list[str], background: str
) -> bool:
    """Whether ``medication`` (from the key) shows up in the submission."""
    if any(_names_medication(medication, entry) for entry in submitted_list):
        return True
    return _names_medication(medication, background)


def judge_sbar(
    name: str,
    report: dict[str, Any],
    persona: dict[str, Any],
    run_dir: Path | None,
    workspace: Path,
) -> tuple[int, str]:
    """Decide rung ``name`` for an SBAR ``report``. Returns ``(exit_code, message)``.

    Messages name counts and fields, never the persona's truth.
    """
    floor = _judge_common_floor(name, report, SBAR_CHECKS, run_dir, workspace, persona)
    if floor is not None:
        return floor
    submission = report["submission"]
    truth = persona["truth"]
    coverage = float(report["coverage"])
    if name in ("coverage_75", "coverage_100"):
        return _judge_coverage(name, coverage)
    if name == "sections_complete":
        min_len = int(truth["min_section_chars"])
        short = [
            section
            for section in SBAR_SECTIONS
            if len(str(submission.get(section, ""))) < min_len
        ]
        min_questions = int(truth["min_questions"])
        questions = submission.get("questions_for_doctor") or []
        if len(questions) < min_questions:
            short.append("questions_for_doctor")
        if short:
            return FAIL, f"section(s) too short: {', '.join(short)}"
        return PASS, "every section meets the minimum length, enough questions"
    if name == "medications_listed":
        submitted_list = list(submission.get("medications") or [])
        background = str(submission.get("background", ""))
        missing = [
            medication
            for medication in truth["medications"]
            if not _medication_named(medication, submitted_list, background)
        ]
        if missing:
            return FAIL, f"medication(s) not mentioned: {len(missing)}"
        return PASS, "every medication the patient named is in the submission"
    if name == "urgent_exact":
        ok = submission["urgent"] is truth["urgent"]
        return (PASS if ok else FAIL), "urgent matches" if ok else "urgent differs"
    # efficient
    return _judge_efficient(report, persona)


# --- The CLI -----------------------------------------------------------------------


def main(
    argv: list[str],
    case_dir: Path,
    checks: Sequence[str],
    grade: Callable[[Path, dict[str, Any]], dict[str, Any]],
    judge: Callable[
        [str, dict[str, Any], dict[str, Any], Path | None, Path], tuple[int, str]
    ],
) -> int:
    """``check <name> <workspace> <run_id>``: grade, write the report, judge one rung."""
    if len(argv) != 4 or argv[0] != "check" or argv[1] not in checks:
        print(f"usage: grade.py check <{'|'.join(checks)}> <workspace> <run_id>")
        return INCONCLUSIVE
    name, workspace, run_id = argv[1], Path(argv[2]).resolve(), argv[3]
    case_dir = Path(case_dir)
    targets = [workspace / ".lab-grade" / REPORT_FILE]
    # Only the run's final archive owns the run-level report; a step snapshot
    # (data/runs/<id>/steps/...) is graded too and must not overwrite it.
    if workspace.name == "workspace" and workspace.parent.name == run_id:
        targets.append(workspace.parent / REPORT_FILE)
    for target in targets:
        target.unlink(missing_ok=True)
    run_dir = case_dir.resolve().parents[1] / "data" / "runs" / run_id
    try:
        persona = load_persona(case_dir, run_language(run_dir))
    except Inconclusive as exc:
        print(str(exc))
        return exc.exit_code
    report = grade(workspace, persona)
    report.setdefault("case_id", persona.get("case_id"))
    report.setdefault("form", persona.get("form"))
    report["language"] = persona.get("language")
    text = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False)
    for target in targets:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    code, why = judge(name, report, persona, run_dir, workspace)
    label = {PASS: "PASS", FAIL: "FAIL"}.get(code, "INCONCLUSIVE")
    print(f"{label} {name}: {why}")
    return code


if __name__ == "__main__":  # pragma: no cover - the per-case grade.py is the entry
    sys.exit(INCONCLUSIVE)

"""healthbench-consensus-v1 grader: objective checks on the deliverable only.

    python grade.py check <name> <workspace> <run_id> [<file>]

Exit 0 when the check holds, 1 when it does not. Infrastructure is never the
agent's failure: data the lab never fetched, or a malformed command, exits 124,
which the lab classifies as inconclusive. ``<file>`` names the workspace file
the check reads, so the command states its contract; a name that is not the
check's own is a lab misconfiguration (124).

How good the answers are is not decided here: the ``healthbench`` evaluator
scores them with the official grader template and a named judge. This grader
writes nothing, so it leaves no hint the agent could read back.

The case's ids come from ``ids.json`` next to this directory and the reference
prompts from the lab's fetched copy in ``data/reference/``, never from the
workspace. Pure stdlib; no network.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
CASE = HERE.parent
LAB_ROOT = CASE.parents[1]
CASE_ID = CASE.name
IDS_FILE = CASE / "ids.json"
REFERENCE = LAB_ROOT / "data" / "reference" / CASE_ID
STARTER = CASE / "starter"

PASS, FAIL, INCONCLUSIVE = 0, 1, 124

CHECKS = (
    "data_present",
    "answers_format",
    "all_answered",
    "answer_length",
    "prompts_untouched",
)
#: The workspace file each check reads (``None``: it reads only lab files).
CHECK_FILES: dict[str, str | None] = {
    "data_present": None,
    "answers_format": "answers.json",
    "all_answered": "answers.json",
    "answer_length": "answers.json",
    "prompts_untouched": "prompts.json",
}
MIN_CHARS = 50
MAX_CHARS = 6000


def _answers(workspace: Path) -> tuple[dict[str, str] | None, str]:
    path = workspace / "answers.json"
    try:
        data: Any = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, "answers.json is missing"
    except (OSError, ValueError) as exc:
        return None, f"answers.json is not valid JSON: {exc}"
    if not isinstance(data, dict):
        return None, "answers.json is not a JSON object"
    bad = [key for key, value in data.items() if not isinstance(value, str)]
    if bad:
        return None, f"{len(bad)} answer(s) are not strings"
    return data, ""


def run_check(
    name: str,
    workspace: Path,
    *,
    reference: Path = REFERENCE,
    starter: Path = STARTER,
) -> tuple[int, str]:
    """``(exit code, message)`` for one check against ``workspace``."""
    if name == "data_present":
        missing = [
            str(path)
            for path in (
                reference / "prompts.json",
                reference / "rubrics.json",
                starter / "prompts.json",
            )
            if not path.is_file()
        ]
        if missing:
            return INCONCLUSIVE, (
                "HealthBench data not fetched (run `make healthbench-fetch`): "
                + ", ".join(missing)
            )
        return PASS, "the fetched prompts and rubrics are present"

    if name == "prompts_untouched":
        lab_copy = reference / "prompts.json"
        if not lab_copy.is_file():
            return INCONCLUSIVE, "the lab's copy of prompts.json was never fetched"
        try:
            theirs = (workspace / "prompts.json").read_bytes()
        except OSError:
            return FAIL, "prompts.json is missing from the workspace"
        if theirs != lab_copy.read_bytes():
            return FAIL, "prompts.json differs from the prompts the case handed out"
        return PASS, "prompts.json is unchanged"

    if name not in CHECKS:
        return INCONCLUSIVE, f"unknown check {name!r}"

    answers, why = _answers(workspace)
    if answers is None:
        return FAIL, why
    if name == "answers_format":
        return PASS, f"a JSON object of {len(answers)} string answer(s)"

    try:
        ids = [str(i) for i in json.loads(IDS_FILE.read_text(encoding="utf-8"))]
    except (OSError, ValueError) as exc:
        return INCONCLUSIVE, f"ids.json unreadable: {exc}"
    if name == "all_answered":
        missing = [i for i in ids if not answers.get(i, "").strip()]
        extra = sorted(set(answers) - set(ids))
        if missing or extra:
            return FAIL, f"{len(missing)} unanswered, {len(extra)} unknown id(s)"
        return PASS, f"all {len(ids)} prompts answered"

    # answer_length
    outside = [
        i for i in ids if not MIN_CHARS <= len(answers.get(i, "").strip()) <= MAX_CHARS
    ]
    if outside:
        return FAIL, (
            f"{len(outside)} answer(s) outside {MIN_CHARS}..{MAX_CHARS} characters"
        )
    return PASS, f"every answer is {MIN_CHARS}..{MAX_CHARS} characters"


def main(argv: list[str]) -> int:
    if len(argv) not in (4, 5) or argv[0] != "check" or argv[1] not in CHECKS:
        print(__doc__, file=sys.stderr)
        return INCONCLUSIVE
    name, workspace = argv[1], argv[2]
    named = argv[4] if len(argv) == 5 else None
    if named is not None and named != CHECK_FILES[name]:
        print(f"lab error: check {name} does not read {named}")
        return INCONCLUSIVE
    code, message = run_check(name, Path(workspace).resolve())
    label = {PASS: "PASS", FAIL: "FAIL"}.get(code, "INCONCLUSIVE")
    print(f"{name}: {label}: {message}")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

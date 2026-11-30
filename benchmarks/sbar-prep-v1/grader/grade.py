"""sbar-prep-v1 grader: replay the agent's patient interview and judge one rung.

    python grade.py check <name> <workspace> <run_id>

Exit 0 when the rung holds, 1 when it does not, 124 when the lab could not
measure. The logic lives in ``benchmarks/_healthtech/grade_common.py``, loaded
from the lab tree next to this case (``/app/benchmarks/_healthtech/`` in the
container), never from the workspace copies. Pure stdlib; no network.

Only the objective floor is graded here: the rubric's upper levels (the golden
expectations, tagged ``[diff]`` in ``scoring.md``) are judged by the lab's
rubric judge against the diff, never replayed by this grader.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

CASE = Path(__file__).resolve().parents[1]
HEALTHTECH = Path(__file__).resolve().parents[2] / "_healthtech"

# The rungs, in ladder order; pinned equal to grade_common.SBAR_CHECKS by a test.
CHECKS = (
    "episode_valid",
    "coverage_75",
    "coverage_100",
    "sections_complete",
    "medications_listed",
    "urgent_exact",
    "efficient",
    "canary",
)


def _grade_common():
    spec = importlib.util.spec_from_file_location(
        "healthtech_grade_common", HEALTHTECH / "grade_common.py"
    )
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {HEALTHTECH / 'grade_common.py'}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main(argv: list[str]) -> int:
    try:
        common = _grade_common()
    except Exception as exc:
        print(f"lab error: grading code unreadable: {exc}")
        return 124
    return common.main(argv, CASE, CHECKS, common.grade_sbar, common.judge_sbar)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

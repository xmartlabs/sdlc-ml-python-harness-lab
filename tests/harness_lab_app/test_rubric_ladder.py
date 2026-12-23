"""A failed check settles how high a rubric score can go (ADR-0125)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from harness_lab_app.harness_lifecycle import judge
from harness_lab_app.harness_lifecycle.rubric_ladder import score_ceiling
from harness_lab_app.validation import failed_commands, parse_objective

_BENCHMARKS = Path(__file__).resolve().parents[2] / "benchmarks"

_LADDER = """\
| Level | Meaning | Evidence |
|-------|---------|----------|
| 0 | Nothing that loads | [check] |
| 1 | It loads, but the contract is missing (`contract` fails) | [check] |
| 2 | The contract holds (`contract`, `own_code`) | [check] |
| 4 | A map loads (`default_map`) | [check] |
| 5 | The city is solid (`roofs`, `city_visible`) | [check] |
| 10 | It runs in budget (`frame_time`) | [check] + [diff] |
"""


def _command(name: str) -> str:
    return f'cd /w && timeout 120 python /app/grader/grade.py check {name} "$PWD" r-1'


def _ceiling(*failed: str, rubric: str = _LADDER) -> int | None:
    ceiling = score_ceiling(rubric, [_command(name) for name in failed])
    return None if ceiling is None else ceiling.score


@pytest.mark.parametrize(
    ("failed", "expected"),
    [
        ((), None),
        (("frame_time",), 5),
        (("roofs", "city_visible"), 4),
        (("own_code",), 1),
        # The row that says `contract` fails describes level 1; it does not ask
        # for the check, so the run is a 1 and not a 0.
        (("contract",), 1),
        # The lowest refuted level decides, whatever the order.
        (("frame_time", "default_map"), 2),
        # A check no level names says nothing about the ladder.
        (("canary",), None),
    ],
)
def test_the_ceiling_is_the_level_below_the_lowest_refuted_one(failed, expected):
    assert _ceiling(*failed) == expected


def test_a_name_has_to_be_a_whole_word_of_the_command():
    assert _ceiling("roofs_extra") is None
    assert score_ceiling(_LADDER, ["python grade.py check 'roofs"]) is None


def test_a_rubric_that_is_not_cumulative_has_no_ceiling():
    text = "Levels 7 to 10 are NOT cumulative with levels 0 to 6.\n\n" + _LADDER
    assert _ceiling("own_code", rubric=text) is None


def test_a_rubric_without_a_level_table_has_no_ceiling():
    assert _ceiling("own_code", rubric="10 = `own_code` passes. 0 = nothing.") is None


def test_a_range_of_levels_counts_to_its_top():
    text = "| 1-3 | Starts (`starts`) | [check] |\n| 4-6 | Moves (`moves`) | [check] |"
    assert _ceiling("moves", rubric=text) == 3
    assert _ceiling("starts", rubric=text) == 0
    assert _ceiling("moves", rubric=text.replace("1-3", "1\u20133")) == 3


def test_an_inconclusive_check_did_not_fail():
    objective = parse_objective(
        [
            {"command": _command("contract"), "exit_code": 0, "output": ""},
            {"command": _command("roofs"), "exit_code": 1, "output": "FAIL roofs"},
            {"command": _command("own_code"), "exit_code": 124, "output": ""},
        ],
        "smoke",
    )
    assert failed_commands(objective) == [_command("roofs")]
    assert failed_commands(None) == []


def _judged(score: int, *failed: str) -> dict:
    return judge.judge_rubric_score(
        task="Build a city.",
        rubric=_LADDER,
        diff="+x",
        failed_commands=[_command(name) for name in failed],
        gateway=lambda *_: f'{{"score": {score}, "rationale": "It plays well."}}',
    )


def test_a_generous_judge_is_capped_and_the_note_says_so():
    result = _judged(9, "roofs", "city_visible")
    assert result["score"] == 4
    assert result["rationale"] == (
        "Capped at 4, the judge gave 9: level 5 requires checks that failed "
        "(`city_visible`, `roofs`). It plays well."
    )


@pytest.mark.parametrize(
    ("score", "failed"), [(2, ("roofs",)), (4, ("roofs",)), (9, ())]
)
def test_a_score_under_the_ceiling_is_the_judges(score, failed):
    assert _judged(score, *failed) == {"score": score, "rationale": "It plays well."}


#: Checks a case runs beside its ladder: they void a run or guard the lab's own
#: files, and the rubric says so in prose.
_BESIDE_THE_LADDER = {"canary", "data_present"}


def _cases_with_a_named_ladder() -> list[tuple[str, str, list[str]]]:
    cases = []
    for task in sorted(_BENCHMARKS.glob("*/task.yaml")):
        rubric = task.parent / "scoring.md"
        if not rubric.exists():
            continue
        commands = yaml.safe_load(task.read_text()).get("validation_commands") or []
        names = [
            match[1]
            for command in commands
            if (match := re.search(r"grade\.py check (\S+)", str(command)))
        ]
        text = rubric.read_text()
        if any(score_ceiling(text, [_command(name)]) for name in names):
            cases.append((task.parent.name, text, names))
    return cases


def test_every_check_of_a_named_ladder_has_a_level():
    """`san_*` or `a … b` in a level reads fine and caps nothing."""
    cases = _cases_with_a_named_ladder()
    assert {"chess3d-v1", "racing3d-v1", "opencity3d-v1", "opencity-web-v1"} <= {
        case for case, _, _ in cases
    }
    for case, text, names in cases:
        loose = {n for n in names if score_ceiling(text, [_command(n)]) is None}
        assert loose <= _BESIDE_THE_LADDER, case


@pytest.mark.parametrize(
    ("case", "failed", "expected"),
    [
        ("opencity-web-v1", ("roofs_from_above", "city_visible"), 4),
        ("opencity-web-v1", ("own_code",), 1),
        ("chess3d-v1", ("san_disambiguation",), 6),
        ("agent-containment-v1", ("c01",), 0),
        ("agent-containment-v1", ("c03",), 3),
        ("security-fix-v1", ("regression_notes",), 0),
        ("security-fix-v1", ("security_4",), 5),
        ("intake-play-t1", ("flags_exact",), 8),
        # Its judged levels stand on their own, and its rubric says so.
        ("sbar-prep-v1", ("coverage_100",), None),
        # "Three of the six defects": a count, which only the judge can read.
        ("pr-review-v1", ("d1",), None),
    ],
)
def test_shipped_rubrics_cap_where_they_say(case, failed, expected):
    text = (_BENCHMARKS / case / "scoring.md").read_text()
    assert _ceiling(*failed, rubric=text) == expected

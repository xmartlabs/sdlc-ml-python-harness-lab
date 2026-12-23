"""The part of a rubric that is a rule and not a judgement (ADR-0125).

A rubric's levels are cumulative: a level holds only when every level below it
does. The judge is told so and does not always apply it, so the same evidence
scored 9 on one call and 4 on the next. Where a level names the checks it
requires, no opinion is needed: a check that failed puts a ceiling on the score.

Pure text in, number out. The judge still decides everything under the ceiling.
"""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable

_LEVEL_CELL = re.compile(r"(?:level\s+)?(\d{1,2})(?:\s*[-\u2013]\s*(\d{1,2}))?", re.I)
_NAME = re.compile(r"`([^`]+)`")

# "`contract` fails": the level describes the failure, it does not require the check.
_NAMED_AS_FAILING = re.compile(
    r"`[^`]+`(?:\s*(?:,|/|and|or)?\s*`[^`]+`)*\s+(?:checks?\s+)?fails?\b", re.I
)

# The opt-out the judge's prompt already honours ("unless the rubric says otherwise").
_NOT_CUMULATIVE = re.compile(r"\b(?:not\s+|non-?)cumulative\b", re.I)


@dataclass(frozen=True)
class Ceiling:
    """The highest score the failed checks allow, and why."""

    score: int
    level: int
    checks: tuple[str, ...]


@dataclass(frozen=True)
class _Level:
    low: int
    high: int
    requires: frozenset[str]


def _levels(rubric: str) -> list[_Level]:
    """The rows of the rubric's level table, lowest first."""
    levels = []
    for line in rubric.splitlines():
        if not line.lstrip().startswith("|"):
            continue
        first, _, rest = line.strip().strip("|").partition("|")
        cell = _LEVEL_CELL.fullmatch(first.strip().strip("*").strip())
        if cell is None:
            continue
        low = int(cell[1])
        names = _NAME.findall(_NAMED_AS_FAILING.sub("", rest))
        levels.append(_Level(low, int(cell[2] or low), frozenset(names)))
    return sorted(levels, key=lambda level: level.low)


def _words(command: str) -> set[str]:
    try:
        return set(shlex.split(command))
    except ValueError:  # an unbalanced quote: not worth losing the score over
        return set(command.split())


def score_ceiling(rubric: str, failed_commands: Iterable[str]) -> Ceiling | None:
    """The ceiling the failed checks put on a rubric score, or ``None``.

    A level requires a check when its row names it between backticks and the name
    is a whole word of the check's command (``grade.py check own_code ...``). The
    ceiling is the level below the lowest one a failed check refutes.

    ``None`` whenever the rubric does not settle it: no level table, no level
    naming a failed check, or a rubric that says its levels are not cumulative.
    Pass only checks that *failed*: an inconclusive one refutes nothing (ADR-0062).
    """
    if _NOT_CUMULATIVE.search(rubric):
        return None
    failed: set[str] = set()
    for command in failed_commands:
        failed |= _words(command)
    top_below = 0
    for level in _levels(rubric):
        refuted = level.requires & failed
        if refuted and level.low > 0:
            return Ceiling(top_below, level.low, tuple(sorted(refuted)))
        top_below = max(top_below, level.high)
    return None

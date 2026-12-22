"""The facts a comparison is shared with (ADR-0124).

The Share page turns 2 to 4 runs of one case into something to send to people
outside the lab: a page of numbers, a post, an image, a PDF and, for a browser
game, a video. This module answers with the numbers and the case's own words;
the page writes the sentences, in the reader's language.

A case may describe itself for that reader in ``benchmarks/<case>/share/``:

- ``share.json``: ``title``, ``request`` and ``credit``, each in ``en`` and ``es``.
- ``route.js``: how to film its game (see :mod:`harness_lab_app.share_capture`).

The folder is not part of ``task.yaml`` on purpose: that file's hash is the case's
version, and how a case is told must not split its runs into two versions.
"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any

from sqlmodel import select

from harness_lab_app.case_profile import CaseProfileError, play_web_for
from harness_lab_app.case_service import CaseService
from harness_lab_app.compare_audit_service import config_facts, split_constant
from harness_lab_app.config import get_settings
from harness_lab_app.models import Validation
from harness_lab_app.run_service import RunService

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from sqlmodel import Session

LANGS = ("en", "es")
TEXT_FIELDS = ("title", "request", "credit")
_MAX_TEXT = 400
_CASE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
# A grader that runs the program once and stores its answers does it as a command
# of its own. Passing says that the data was gathered, not that anything works.
_HARVEST_RE = re.compile(r"\bgrade\.py harvest\b")


def share_dir(case_id: str) -> Path | None:
    """``benchmarks/<case>/share/``, or None for an id that is not a folder name."""
    if not _CASE_ID_RE.match(case_id) or ".." in case_id:
        return None
    return get_settings().repo_root / "benchmarks" / case_id / "share"


def share_route(case_id: str) -> Path | None:
    """The case's film route, when it has one."""
    folder = share_dir(case_id)
    path = folder / "route.js" if folder else None
    return path if path and path.is_file() else None


def share_text(case_id: str) -> dict[str, dict[str, str]]:
    """The case's own words, per field and language; what is missing is left out.

    A text counts only when it is there in both languages: a page that switches
    language must not lose a sentence on the way.
    """
    folder = share_dir(case_id)
    if folder is None:
        return {}
    try:
        raw = json.loads((folder / "share.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out: dict[str, dict[str, str]] = {}
    for field in TEXT_FIELDS:
        value = raw.get(field) if isinstance(raw, dict) else None
        if not isinstance(value, dict):
            continue
        texts = {lang: str(value.get(lang) or "").strip() for lang in LANGS}
        if all(texts.values()) and all(len(t) <= _MAX_TEXT for t in texts.values()):
            out[field] = texts
    return out


def count_checks(objective: dict[str, Any]) -> tuple[int | None, int | None]:
    """Checks passed and counted in the final grade.

    An inconclusive check measured nothing, and a harvest that worked is not a
    check of the program, so neither is counted.
    """
    counted = [
        check
        for check in objective.get("checks") or []
        if check.get("conclusive") is not False
        and not (check.get("passed") and _HARVEST_RE.search(str(check.get("name"))))
    ]
    if not counted:
        return None, None
    return sum(1 for check in counted if check.get("passed")), len(counted)


def _steps(objective: dict[str, Any]) -> list[dict[str, int]]:
    per_step = objective.get("per_step")
    rows = per_step.get("steps") if isinstance(per_step, dict) else None
    return [
        {"step": row["step"], "passed": row["passed"], "total": row["total"]}
        for row in rows or []
        if all(isinstance(row.get(key), int) for key in ("step", "passed", "total"))
    ]


def _final_disagrees(passed: int | None, total: int | None, steps: list) -> bool:
    """Whether the final grade and the last step's grade tell two stories.

    Both grade the same files, so a difference is about the grading: a computer
    that slept through it, a machine under load. Worth another look before the
    number is published.
    """
    if passed is None or total is None or not steps:
        return False
    last = steps[-1]
    return last["total"] == total and last["passed"] != passed


def share_facts(session: Session, run_ids: Sequence[str]) -> dict[str, Any]:
    """Everything the Share page says about these runs, as data."""
    runs = RunService(session)
    rows: list[dict[str, Any]] = []
    configs = []
    for run_id in run_ids:
        run = runs.get_run(run_id)
        config = runs.get_run_config(run.run_config_id)
        configs.append(config)
        validation = session.exec(
            select(Validation).where(Validation.run_id == run_id)
        ).first()
        objective = (validation.objective if validation else None) or {}
        cost = (validation.cost if validation else None) or {}
        effort = (validation.effort if validation else None) or {}
        passed, total = count_checks(objective)
        steps = _steps(objective)
        exact = cost.get("cost_usd")
        rows.append(
            {
                "run_id": run_id,
                "harness": config.harness,
                "model": config.executor_model or cost.get("detected_model") or "",
                "effort": config.executor_effort,
                "passed": passed,
                "total": total,
                "steps": steps,
                "step_count": effort.get("steps"),
                # The run's own count is written when it is scored.
                "interventions": run.interventions
                if run.interventions is not None
                else effort.get("interventions"),
                "continued": bool(run.parent_run_id),
                "cost_usd": exact
                if exact is not None
                else cost.get("estimated_cost_usd"),
                # Priced by the lab from a price list, not reported by the CLI.
                "cost_estimated": exact is None
                or cost.get("cost_source") == "api_list_price_estimate",
                "minutes": cost.get("time_minutes"),
                "final_disagrees": _final_disagrees(passed, total, steps),
                "has_workspace": (
                    get_settings().data_runs_dir / run_id / "workspace"
                ).is_dir(),
            }
        )

    case_ids = list(dict.fromkeys(config.case_id for config in configs))
    case_id = case_ids[0]
    name, plays = case_id, False
    try:
        case = CaseService(session).get_case(case_id)
        name = case.name or case_id
        plays = bool(play_web_for(case))
    except (ValueError, CaseProfileError):
        pass  # deleted, or declaring a page the lab refuses: still has numbers
    _held, differed = split_constant([config_facts(config) for config in configs])
    if len({config.executor_effort for config in configs}) > 1:
        differed.append("executor_effort")
    same_case = len(case_ids) == 1
    return {
        "case_id": case_id,
        "case_name": name,
        "same_case": same_case,
        "text": share_text(case_id),
        "recordable": same_case and plays and share_route(case_id) is not None,
        "differed": differed,
        "runs": rows,
    }

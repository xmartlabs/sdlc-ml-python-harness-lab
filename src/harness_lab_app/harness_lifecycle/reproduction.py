"""Does the evidence's problem show again? Checked before a proposal is written.

A proposal drafted from one run can chase a fluke: HEP-2026-001 predicted fewer
steps after an evidence run that wandered for ten, and the control arm then
stopped at two on its own, so the experiment could only say "inconclusive". The
lab now asks the same condition again first (ADR-0109):

- **siblings** are the other finished runs with the evidence's
  ``condition_hash`` (same case, model, harness, prompt, skills);
- a sibling shows the **symptom** when it misses at least one of the draft's
  success criteria — the problem the proposal says it will fix is there;
- the problem **reproduces** when there are enough siblings and at least half of
  them show the symptom.

Pure functions over :class:`outcomes.RunRecord`; finding and loading the runs is
the CLI's job.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from harness_lab_app.harness_lifecycle.models import ReproductionRecord
from harness_lab_app.harness_lifecycle.outcomes import criterion_holds

if TYPE_CHECKING:
    from datetime import datetime
    from pathlib import Path

    from harness_lab_app.harness_lifecycle.models import SuccessCriterion
    from harness_lab_app.harness_lifecycle.outcomes import RunRecord

MIN_SIBLINGS = 2


def condition_of(run_dir: Path) -> tuple[str, str]:
    """``(condition_hash, case)`` of a run, from its metadata."""
    metadata = json.loads((run_dir / "metadata.json").read_text(encoding="utf-8"))
    return str(metadata.get("condition_hash") or ""), str(metadata.get("case") or "")


def sibling_run_ids(runs_dir: Path, evidence_run_id: str) -> list[str]:
    """Other runs recorded under the evidence's exact condition (any state)."""
    condition, case = condition_of(runs_dir / evidence_run_id)
    if not condition:
        return []
    siblings = []
    for metadata_path in sorted(runs_dir.glob("*/metadata.json")):
        run_id = metadata_path.parent.name
        if run_id == evidence_run_id:
            continue
        try:
            other, other_case = condition_of(metadata_path.parent)
        except (OSError, ValueError):
            continue
        if other == condition and other_case == case:
            siblings.append(run_id)
    return siblings


def shows_symptom(record: RunRecord, criteria: list[SuccessCriterion]) -> bool:
    """A run shows the problem when it misses a criterion it can be checked on."""
    for criterion in criteria:
        value = record.metrics.get(criterion.metric)
        if value is not None and not criterion_holds(criterion, value):
            return True
    return False


def check(
    criteria: list[SuccessCriterion],
    siblings: list[RunRecord],
    *,
    condition_hash: str,
    checked_at: datetime,
    min_siblings: int = MIN_SIBLINGS,
) -> ReproductionRecord:
    symptom = [r.run_id for r in siblings if shows_symptom(r, criteria)]
    return ReproductionRecord(
        checked_at=checked_at,
        condition_hash=condition_hash,
        runs=[r.run_id for r in siblings],
        symptom_runs=symptom,
        reproduces=len(siblings) >= min_siblings and 2 * len(symptom) >= len(siblings),
    )

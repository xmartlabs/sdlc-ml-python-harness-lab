"""The Lab runs a harness level as an experiment arm (ADR-0085, ADR-0126).

What a level is and how a project selects one is the template's, tested in
``test_levels.py``. These cover the Lab's own layer and the shipped files.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ml_python_base.skills_sync.config import load_registry
from ml_python_base.skills_sync.discovery import discover_skills
from ml_python_base.skills_sync.profiles import (
    FULL,
    LevelError,
    disabled_for,
    load_levels,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
CATALOG = ["alpha", "beta", "gamma"]


@pytest.fixture
def levels(tmp_path: Path):
    path = tmp_path / ".github/harness-levels.toml"
    path.parent.mkdir(parents=True)
    path.write_text(
        '[level.minimal]\nskills = ["alpha"]\n'
        '[level.core]\nextends = "minimal"\nskills = ["beta", "retired"]\n',
        encoding="utf-8",
    )
    return load_levels(tmp_path)


def test_disabled_for_is_the_ablation_that_yields_the_level(levels) -> None:
    assert disabled_for(CATALOG, levels, "minimal") == ["beta", "gamma"]
    assert disabled_for(CATALOG, levels, FULL) == []


def test_a_skill_the_catalog_no_longer_has_is_never_disabled(levels) -> None:
    # bench_run refuses to disable an unknown skill, so naming one here would
    # stop every run of the level.
    assert disabled_for(CATALOG, levels, "core") == ["gamma"]


def test_an_unknown_level_is_refused(levels) -> None:
    with pytest.raises(LevelError, match="tiny"):
        disabled_for(CATALOG, levels, "tiny")


def test_the_shipped_levels_name_only_live_skills() -> None:
    registry = load_registry(REPO_ROOT / "adapters/registry.toml")
    catalog = {skill.name for skill in discover_skills(REPO_ROOT, registry=registry)}
    levels = load_levels(REPO_ROOT)
    assert "minimal" in levels
    for level in levels.values():
        if level.skills is not None:
            assert level.skills <= catalog, level.name

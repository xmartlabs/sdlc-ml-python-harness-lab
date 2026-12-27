"""Lab extension: a harness level as an experiment arm (ADR-0085, ADR-0126).

The template owns levels (:mod:`levels`): the definitions in
``.github/harness-levels.toml`` and the selection in ``harness.toml``. The Lab
adds one thing. It can run a level as an arm of an experiment, by turning it
into the ``skills_disabled`` list that a run already records, so a level needs no
new run field and no new condition-hash input.

The run field, the API and the web keep the name *profile*, which stored
experiments already use. This module is the only place that maps one word to the
other. Like :mod:`projection`, it does not exist in the template.
"""

from __future__ import annotations

from ml_python_base.skills_sync.levels import FULL, Level, LevelError, load_levels

__all__ = ["FULL", "Level", "LevelError", "disabled_for", "load_levels"]


def disabled_for(catalog: list[str], levels: dict[str, Level], name: str) -> list[str]:
    """The ``skills_disabled`` list that turns the full catalog into level ``name``."""
    if name not in levels:
        raise LevelError(
            f"Unknown harness level '{name}'. Defined: {', '.join(sorted(levels))}."
        )
    carried = levels[name].skills
    return [] if carried is None else sorted(set(catalog) - carried)

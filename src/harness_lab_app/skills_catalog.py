"""Read-only view of the governed skill catalog for the web app.

Thin adapter over the skills_sync engine so the API layer never imports
``ml_python_base`` directly. Used to list skills in the run form and to
validate per-run skill selections (ADR: per-run skill ablation).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from harness_lab_app.config import get_settings
from ml_python_base.skills_sync.config import DEFAULT_REGISTRY_PATH, load_registry
from ml_python_base.skills_sync.discovery import discover_skills

if TYPE_CHECKING:
    from ml_python_base.skills_sync.models import Skill


def governed_skills() -> list[Skill]:
    """The live catalog as an agent sees it: registry overlays and policies applied.

    A root without a registry still lists its skills, with no overlay. Scoring reads
    this list, and a missing registry must not cost a finished run its scores.
    """
    root = get_settings().repo_root
    path = root / DEFAULT_REGISTRY_PATH
    registry = load_registry(path) if path.is_file() else None
    skills = discover_skills(root, registry=registry)
    return [skill for skill in skills if not skill.meta.is_legacy]


def list_harness_skills() -> list[dict[str, Any]]:
    """Governed skills available to a run: name, kind, description."""
    return [
        {"name": skill.name, "kind": skill.kind, "description": skill.description}
        for skill in governed_skills()
    ]


def known_skill_names() -> set[str]:
    return {skill.name for skill in governed_skills()}


def skill_profiles() -> dict[str, dict[str, Any]]:
    """The harness levels a run can pick (ADR-0085): profile name -> what it carries.

    ``full`` is built in (every skill). The rest come from
    ``.github/harness-levels.toml``. ``disabled`` is the ``skills_disabled`` list
    that turns the full catalog into that profile — how a run carries it.
    """
    from ml_python_base.skills_sync.profiles import disabled_for, load_levels

    root = get_settings().repo_root
    catalog = sorted(known_skill_names())
    levels = load_levels(root)
    out: dict[str, dict[str, Any]] = {}
    for name, level in levels.items():
        disabled = disabled_for(catalog, levels, name)
        out[name] = {
            "description": level.description,
            "skills": sorted(set(catalog) - set(disabled)),
            "disabled": disabled,
        }
    return out


def profile_disabled(profile: str) -> list[str]:
    """``skills_disabled`` for a named profile; ValueError when it is unknown."""
    profiles = skill_profiles()
    if profile not in profiles:
        raise ValueError(
            f"Unknown skill profile '{profile}'. Defined: {', '.join(sorted(profiles))}."
        )
    return list(profiles[profile]["disabled"])


def skill_footprints() -> dict[str, dict[str, Any]]:
    """What each governed skill costs before anyone opens it, and when they do.

    ``description_chars`` is the always-paid part: every adapter file lists the
    description, so every run carries it in context. ``body_bytes`` is paid
    only when the skill is consulted (an external skill counts every file in
    its directory, since the agent may follow its references).
    """
    footprints: dict[str, dict[str, Any]] = {}
    for skill in governed_skills():
        source = skill.source_path
        files = [source] if source.is_file() else sorted(source.rglob("*"))
        body = sum(path.stat().st_size for path in files if path.is_file())
        footprints[skill.name] = {
            "kind": skill.kind,
            "description_chars": len(skill.description),
            "body_bytes": body,
        }
    return footprints

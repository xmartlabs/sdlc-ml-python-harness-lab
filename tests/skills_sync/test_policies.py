"""The ``git-actions`` policy reaches every surface the Lab projects.

Adapted from the template. Its checks on ``.claude/settings.json``, ``opencode.json``
and ``.vscode/`` are left out: the Lab has not adopted those permission rules, which
would act on every benchmark run (ADR-0126).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from ml_python_base.skills_sync.config import load_registry
from ml_python_base.skills_sync.discovery import discover_skills
from ml_python_base.skills_sync.hashing import file_sha256
from ml_python_base.skills_sync.models import KIND_EXTERNAL
from ml_python_base.skills_sync.overlay import BANNER_TITLE
from ml_python_base.skills_sync.permissions import opencode_bash_permission

REPO_ROOT = Path(__file__).resolve().parents[2]
REGISTRY = load_registry(REPO_ROOT / "adapters/registry.toml")
POLICY = next(p for p in REGISTRY.catalog.policies if p.id == "git-actions")

_GIT_MUTATION = re.compile(
    r"\bgit commit\b|\bgit push\b|\bgit merge\b|\bgit rebase\b|\bgit branch -[dD]\b"
    r"|\bgh pr (?:create|merge)\b|\bgit worktree remove\b"
    r"|\bcommit (?:your work|the change|the design|it)\b|\band commit\b",
    re.IGNORECASE,
)
# Lab-only. It names `gh pr merge` once, in the list of commands it must never run.
_ONLY_FORBIDS_GIT = {"review_pr"}


def test_every_git_mutating_vendored_skill_is_covered_by_the_policy() -> None:
    offenders = []
    for skill in discover_skills(REPO_ROOT, registry=REGISTRY):
        if skill.kind != KIND_EXTERNAL or skill.name in POLICY.applies_to:
            continue
        text = "\n".join(
            path.read_text(encoding="utf-8", errors="replace")
            for path in sorted(skill.source_path.rglob("*.md"))
        )
        if _GIT_MUTATION.search(text):
            offenders.append(skill.name)
    assert set(offenders) <= _ONLY_FORBIDS_GIT


@pytest.mark.parametrize("view", [".claude", ".opencode", ".codex", ".gemini"])
@pytest.mark.parametrize("name", sorted(POLICY.applies_to))
def test_projected_skill_carries_the_banner_and_source_is_untouched(
    name: str, view: str
) -> None:
    projected = REPO_ROOT / view / "skills" / name / "SKILL.md"
    assert projected.is_file() and not projected.is_symlink()
    text = projected.read_text(encoding="utf-8")
    assert BANNER_TITLE in text
    assert POLICY.summary in text

    source = REPO_ROOT / ".github/skills-external" / name / "SKILL.md"
    assert BANNER_TITLE not in source.read_text(encoding="utf-8")
    lock = json.loads((REPO_ROOT / "skills-lock.json").read_text(encoding="utf-8"))
    assert lock["skills"][name]["computedHash"] == file_sha256(source)


def test_every_adapter_states_the_policy() -> None:
    for tool in REGISTRY.tools:
        text = (REPO_ROOT / tool.adapter_file).read_text(encoding="utf-8")
        assert POLICY.summary in text, tool.adapter_file


@pytest.mark.parametrize(
    "agent_file", sorted((REPO_ROOT / ".opencode/agents").glob("*.md"))
)
def test_projected_opencode_agents_carry_the_git_permission(agent_file: Path) -> None:
    text = agent_file.read_text(encoding="utf-8")
    if "\n  bash: deny\n" in text:
        return  # no shell at all: nothing to restrict
    for pattern, decision in opencode_bash_permission().items():
        assert f'    "{pattern}": {decision}' in text, (agent_file.name, pattern)

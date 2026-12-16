"""A workspace cannot make a game grader read answers it planted.

Every 3D grader writes its raw answers to `<workspace>/.lab-grade/` and its checks
read them back. The workspace is the agent's, so `.lab-grade` may be a link the
agent made. `shutil.rmtree` refuses a link, so the harvest used to crash and leave
it in place, and every check then read whatever it pointed at (found in review,
2026-12-16). The harvest now removes the link, and a check refuses one.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GRADERS = ["chess3d-v1", "racing3d-v1", "opencity3d-v1", "opencity-web-v1"]


def _grader(case: str):
    if case == "chess3d-v1":
        # Its reference is python-chess, which the case installs for validation
        # and the lab's own environment does not carry.
        pytest.importorskip("chess")
    path = ROOT / "benchmarks" / case / "grader" / "grade.py"
    name = f"_grader_{case.replace('-', '_')}"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _planted(tmp_path: Path) -> tuple[Path, Path]:
    """A workspace with no game and `.lab-grade` linked to planted answers."""
    planted = tmp_path / "planted"
    planted.mkdir()
    (planted / "probe.json").write_text("{}")
    (planted / "meta.json").write_text(json.dumps({"planted": True}))
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / ".lab-grade").symlink_to(planted, target_is_directory=True)
    return workspace, planted


@pytest.mark.parametrize("case", GRADERS)
def test_the_harvest_removes_a_linked_answer_folder_and_leaves_its_target(
    case: str, tmp_path: Path
):
    grade = _grader(case)
    workspace, planted = _planted(tmp_path)

    grade.harvest(workspace, "opencity-test-run-1")

    answers = workspace / ".lab-grade"
    assert answers.is_dir() and not answers.is_symlink()
    assert json.loads((planted / "meta.json").read_text()) == {"planted": True}


@pytest.mark.parametrize("case", GRADERS)
def test_a_check_fails_on_a_linked_answer_folder(
    case: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    grade = _grader(case)
    workspace, _planted_dir = _planted(tmp_path)
    check = sorted(grade.CHECKS)[0]

    code = grade.run_check(check, workspace)

    assert code == 1
    assert "is a link" in capsys.readouterr().out

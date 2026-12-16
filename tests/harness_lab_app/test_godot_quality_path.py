"""The Godot quality path is tooling for a person, never the graded instrument
(ADR-0118).

``Dockerfile.runner-godot`` writes three wrappers with ``printf``. A quoting
slip there builds a broken image that only fails minutes into a run, so these
tests rebuild each script from the Dockerfile text and hold what matters:

- ``godot-render`` stays on the Compatibility renderer the graders measure with;
- ``godot-render-forward`` selects Forward+ on Vulkan, and the image installs
  the CPU Vulkan driver it needs;
- ``godot-movie`` records frame by frame and encodes with a pinned ffmpeg;
- no grader or case command calls the quality path.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = REPO_ROOT / "Dockerfile.runner-godot"
WRAPPERS = ("godot-render", "godot-render-forward", "godot-movie")
QUALITY_ONLY = ("godot-render-forward", "godot-movie")


def _wrapper_script(name: str) -> str:
    """The shell script the Dockerfile writes to ``/usr/local/bin/<name>``."""
    lines = DOCKERFILE.read_text(encoding="utf-8").splitlines()
    target = f"> /usr/local/bin/{name} \\"
    end = next(i for i, line in enumerate(lines) if line.strip() == target)
    start = max(i for i in range(end) if lines[i].startswith("RUN printf '%s\\n'"))
    script: list[str] = []
    for line in lines[start + 1 : end]:
        quoted = line.strip().removesuffix("\\").strip()
        assert quoted.startswith("'") and quoted.endswith("'"), line
        script.append(quoted[1:-1])
    return "\n".join(script) + "\n"


@pytest.mark.parametrize("name", WRAPPERS)
def test_each_wrapper_is_a_valid_shell_script(name: str) -> None:
    script = _wrapper_script(name)

    assert script.startswith("#!/bin/sh\n")
    # A single quote inside a line would end the printf argument early.
    assert "'" not in script
    assert f"chmod +x /usr/local/bin/{name}" in DOCKERFILE.read_text(encoding="utf-8")
    sh = shutil.which("sh")
    if sh is None:  # pragma: no cover - every supported host has a POSIX shell
        pytest.skip("no POSIX shell to parse the script with")
    parsed = subprocess.run(
        [sh, "-n"], input=script, text=True, capture_output=True, check=False
    )
    assert parsed.returncode == 0, parsed.stderr


def test_the_graded_wrapper_stays_on_the_compatibility_renderer() -> None:
    script = _wrapper_script("godot-render")

    assert "--rendering-driver opengl3" in script
    assert "--rendering-method" not in script
    assert "vulkan" not in script


def test_the_forward_wrapper_selects_forward_plus_on_cpu_vulkan() -> None:
    script = _wrapper_script("godot-render-forward")

    assert "--rendering-method forward_plus --rendering-driver vulkan" in script
    assert "--audio-driver Dummy" in script
    assert "xvfb-run -a" in script
    # lavapipe, the CPU Vulkan driver: without it Forward+ has no device.
    assert "mesa-vulkan-drivers" in DOCKERFILE.read_text(encoding="utf-8")


def test_the_movie_wrapper_records_frame_by_frame_and_encodes_h264() -> None:
    script = _wrapper_script("godot-movie")

    assert '"${GODOT_MOVIE_RENDERER:-godot-render-forward}"' in script
    for flag in ("--write-movie", "--fixed-fps", "--quit-after"):
        assert flag in script
    assert "-c:v libx264" in script
    # yuv420p is what QuickTime and browsers play.
    assert "-pix_fmt yuv420p" in script
    # The frames are scratch data and must not outlive the command.
    assert "mktemp -d" in script
    assert "trap cleanup EXIT" in script


def test_the_encoder_is_pinned_to_an_exact_version() -> None:
    text = DOCKERFILE.read_text(encoding="utf-8")

    assert re.search(r"^ARG IMAGEIO_FFMPEG_VERSION=\d+\.\d+\.\d+$", text, re.M)
    assert '"imageio-ffmpeg==${IMAGEIO_FFMPEG_VERSION}"' in text
    assert "/usr/local/bin/ffmpeg" in text


def test_no_grader_or_case_command_uses_the_quality_path() -> None:
    offenders: list[str] = []
    benchmarks = REPO_ROOT / "benchmarks"
    files = [*benchmarks.glob("*/task.yaml"), *benchmarks.glob("*/grader/**/*")]
    for path in files:
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        offenders.extend(
            f"{path.relative_to(REPO_ROOT)}: {name}"
            for name in QUALITY_ONLY
            if name in text
        )

    assert offenders == []


def test_the_game_graders_still_render_with_the_graded_wrapper() -> None:
    for case in ("chess3d-v1", "racing3d-v1", "opencity3d-v1"):
        grader = REPO_ROOT / "benchmarks" / case / "grader" / "grade.py"

        assert '"godot-render"' in grader.read_text(encoding="utf-8"), case

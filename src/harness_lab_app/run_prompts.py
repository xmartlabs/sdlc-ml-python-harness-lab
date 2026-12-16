"""What a run was told, read back for the run page's Prompt tab.

A run's prompts are already on disk, written by the runner: ``prompt.md`` is
what the agent received at step 1 (the case's prompt, or a continuation's
instruction wrapped in the lab's preamble), and ``steps/step-N-prompt.md`` is
each later step's message. A continuation's instruction, as the operator typed
it, lives on its run config. This module only reads them.

The run directory sits on the tree an agent's container mounts read-write, so a
file here can be a link an agent planted. Links are skipped: the page shows
what the runner wrote, never a file a link leads to.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pathlib import Path

# A prompt is text a person reads on a page. Far larger than any case prompt,
# small enough that a runaway file cannot stall the response.
PROMPT_READ_LIMIT = 256 * 1024

_STEP_PROMPT = re.compile(r"^step-(\d+)-prompt\.md$")


def _read(path: Path) -> tuple[str, bool]:
    """The file's text up to the limit, and whether it was cut there."""
    with path.open("rb") as handle:
        data = handle.read(PROMPT_READ_LIMIT + 1)
    cut = len(data) > PROMPT_READ_LIMIT
    return data[:PROMPT_READ_LIMIT].decode("utf-8", errors="replace"), cut


def _plain_file(path: Path) -> bool:
    return path.is_file() and not path.is_symlink()


def run_prompts(run_dir: Path, continuation_prompt: str = "") -> dict[str, Any]:
    """Every prompt a run was given, in the order the agent received them."""
    first = run_dir / "prompt.md"
    prompt, prompt_cut = _read(first) if _plain_file(first) else ("", False)

    steps: list[dict[str, Any]] = []
    steps_dir = run_dir / "steps"
    if steps_dir.is_dir() and not steps_dir.is_symlink():
        for path in steps_dir.iterdir():
            match = _STEP_PROMPT.match(path.name)
            if match is None or not _plain_file(path):
                continue
            text, cut = _read(path)
            steps.append(
                {"step": int(match.group(1)), "prompt": text, "truncated": cut}
            )
    # step-10 after step-9, not after step-1.
    steps.sort(key=lambda item: item["step"])

    return {
        "continuation_prompt": continuation_prompt,
        "prompt": prompt,
        "prompt_truncated": prompt_cut,
        "steps": steps,
    }

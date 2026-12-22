"""The page that films a browser game for the Share page (ADR-0124).

The web sandbox serves a copy of a run's workspace to the operator's browser
(ADR-0117). For a case with a film route, that copy also gets a second page: the
game's own page with two scripts in front of it, the recorder
(``share_capture.js``) and the case's ``route.js``. It runs under the same policy
as the game, with no origin and no network, and sends pictures to the page that
embeds it.

The copy holds files a model wrote, links included, and this code runs in the
worker. So nothing here follows a link: the game's page is read only when it is a
real file inside the copy, and what is written replaces whatever has that name.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

SHARE_PAGE = "harness-lab-share.html"
SHARE_SCRIPT = "harness-lab-share.js"
_RECORDER = Path(__file__).with_name("share_capture.js")
_MAX_PAGE_BYTES = 5_000_000
_HEAD_RE = re.compile(r"<head(?:\s[^>]*)?>", re.IGNORECASE)
_DOCTYPE_RE = re.compile(r"\s*(?:<!doctype[^>]*>)?\s*(?:<html(?:\s[^>]*)?>)?", re.I)


class ShareCaptureError(ValueError):
    """The game's page cannot be filmed."""


def with_recorder(page: str) -> str:
    """The game's page, loading the recorder before anything of its own."""
    tag = f'<script src="{SHARE_SCRIPT}"></script>'
    match = _HEAD_RE.search(page) or _DOCTYPE_RE.match(page)
    at = match.end() if match else 0
    return page[:at] + tag + page[at:]


def _write_new(path: Path, text: str) -> None:
    """Write a regular file at ``path``, whatever a model left under that name."""
    if path.is_symlink() or path.is_file():
        path.unlink()
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    with os.fdopen(os.open(path, flags, 0o644), "w", encoding="utf-8") as handle:
        handle.write(text)


def install_share_page(root: Path, play_web: str, route: Path) -> None:
    """Put the film page beside ``play_web`` in the sandbox's copy ``root``."""
    game = root / play_web
    if game.is_symlink() or not game.is_file():
        raise ShareCaptureError(f"No page to film at {play_web}.")
    # A folder on the way may be a link too.
    folder = game.parent.resolve()
    if not folder.is_relative_to(root.resolve()):
        raise ShareCaptureError(f"{play_web} leads outside the workspace.")
    if game.stat().st_size > _MAX_PAGE_BYTES:
        raise ShareCaptureError(f"{play_web} is too large to film.")
    page = with_recorder(game.read_text(encoding="utf-8", errors="replace"))
    scripts = [path.read_text(encoding="utf-8") for path in (_RECORDER, route)]
    _write_new(folder / SHARE_SCRIPT, "\n".join(scripts))
    _write_new(folder / SHARE_PAGE, page)

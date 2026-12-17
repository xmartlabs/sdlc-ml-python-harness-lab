#!/usr/bin/env python3
"""Static server for a web game a run built: one policy for play and for grading.

A web case's game is JavaScript a model wrote. A person plays it in their own
browser (the ``web`` sandbox kind), so the page must not be able to reach
anything the browser can: not the lab's API, not its cookies, not the network.
The grader loads the same page through the same server, so what is graded is
what is played.

The isolation is in the response headers, not in the page that embeds it:

* ``Content-Security-Policy: sandbox allow-scripts allow-pointer-lock`` gives
  the document an opaque origin wherever it is opened — in the lab's iframe or
  in a tab of its own. An opaque origin has no cookies and no storage, and
  every request it makes is cross-site.
* The fetch directives allow this server, ``data:`` and ``blob:`` only, so the
  page cannot call any other origin at all.
* ``Access-Control-Allow-Origin: *`` is what lets an opaque-origin document
  load its own ES modules, JSON, textures and models from here. This server
  holds nothing but a copy of one workspace and takes no credentials, so
  there is nothing for another origin to steal through it.

Standard library only: the sandbox image, the validation container and an
agent's workspace all run this same file.
"""

from __future__ import annotations

import argparse
import mimetypes
import os
import sys
from functools import partial
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

# One line, so a test and a reader can compare it with what a browser reports.
# `unsafe-inline` and `unsafe-eval` are the page's own business: the page is
# the untrusted party, and these do not widen what it can *reach*.
CONTENT_SECURITY_POLICY = "; ".join(
    (
        "sandbox allow-scripts allow-pointer-lock",
        "default-src 'self' data: blob:",
        "script-src 'self' 'unsafe-inline' 'unsafe-eval' 'wasm-unsafe-eval' blob:",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data: blob:",
        "media-src 'self' data: blob:",
        "font-src 'self' data:",
        "connect-src 'self' data: blob:",
        "worker-src 'self' blob:",
        "frame-src 'none'",
        "object-src 'none'",
        "base-uri 'none'",
        "form-action 'none'",
    )
)

SECURITY_HEADERS: tuple[tuple[str, str], ...] = (
    ("Content-Security-Policy", CONTENT_SECURITY_POLICY),
    ("Access-Control-Allow-Origin", "*"),
    ("Cross-Origin-Resource-Policy", "cross-origin"),
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "no-referrer"),
    # A run's workspace copy is replaced when the sandbox restarts; a cached
    # module from the previous copy would be a different game.
    ("Cache-Control", "no-store"),
)

# `mimetypes` depends on the host's tables; a module served as text/plain does
# not load at all, so the types a 3D page needs are stated here.
CONTENT_TYPES = {
    ".js": "text/javascript",
    ".mjs": "text/javascript",
    ".json": "application/json",
    ".wasm": "application/wasm",
    ".glb": "model/gltf-binary",
    ".gltf": "model/gltf+json",
    ".bin": "application/octet-stream",
    ".hdr": "application/octet-stream",
    ".exr": "application/octet-stream",
    ".ktx2": "image/ktx2",
    ".glsl": "text/plain",
    ".svg": "image/svg+xml",
    ".webp": "image/webp",
}


class PlayRequestHandler(SimpleHTTPRequestHandler):
    """Read-only files under one root, every response under the policy above."""

    server_version = "HarnessLabWebPlay/1"
    extensions_map = {  # noqa: RUF012 - the base class declares it this way
        **SimpleHTTPRequestHandler.extensions_map,
        **CONTENT_TYPES,
    }

    def end_headers(self) -> None:
        for name, value in SECURITY_HEADERS:
            self.send_header(name, value)
        super().end_headers()

    def translate_path(self, path: str) -> str:
        """Refuse anything that resolves outside the root, symlinks included,
        and anything under a hidden name (`.git/`, `.lab-grade/`, a tool's
        cache): a page never needs them, and they are not the game."""
        translated = Path(super().translate_path(path))
        root = Path(self.directory).resolve()
        try:
            resolved = translated.resolve()
            inside = resolved.relative_to(root)
        except (OSError, ValueError):
            # A path that cannot exist: the caller answers 404.
            return str(root / "\0outside-root")
        # Hidden as asked for (the URL's own segments) or as reached (where a
        # link inside the root leads).
        asked = unquote(urlsplit(path).path).split("/")
        if any(part.startswith(".") for part in (*asked, *inside.parts) if part):
            return str(root / "\0hidden")
        return str(resolved)

    def list_directory(self, path: str):  # type: ignore[override]  # noqa: ARG002
        """No directory listings: a folder without an index page is not found."""
        self.send_error(HTTPStatus.NOT_FOUND, "File not found")
        return None

    def send_head(self):
        """Serve one regular file, or 404.

        A folder is never served, not even through its `index.html`: the base
        class opens that file without passing it through `translate_path`, so
        a linked `index.html` would lead out of the root. Every caller names
        the page it wants (`play_web`, the harvester), so nothing needs it.
        """
        path = self.translate_path(self.path)
        if "\0" in path or not Path(path).is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "File not found")
            return None
        return super().send_head()

    def do_OPTIONS(self) -> None:
        """Answer a preflight; the page may only ever GET."""
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Access-Control-Allow-Methods", "GET, HEAD")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.end_headers()

    def _refuse(self) -> None:
        self.send_error(HTTPStatus.METHOD_NOT_ALLOWED, "Read-only server")

    do_POST = do_PUT = do_DELETE = do_PATCH = _refuse

    def log_message(self, format: str, *args: object) -> None:
        if os.environ.get("WEB_PLAY_QUIET") == "1":
            return
        super().log_message(format, *args)


def make_server(root: Path, host: str, port: int) -> ThreadingHTTPServer:
    """A server for ``root`` on ``host:port`` (port 0 picks a free one)."""
    if not root.is_dir():
        raise NotADirectoryError(f"{root} is not a directory")
    mimetypes.init()
    handler = partial(PlayRequestHandler, directory=str(root.resolve()))
    server = ThreadingHTTPServer((host, port), handler)
    server.daemon_threads = True
    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default=".", help="directory to serve")
    parser.add_argument("--host", default="127.0.0.1", help="address to bind")
    parser.add_argument("--port", type=int, default=8080, help="0 picks a free port")
    args = parser.parse_args(argv)
    try:
        server = make_server(Path(args.root), args.host, args.port)
    except (NotADirectoryError, OSError) as exc:
        print(f"web_play_server: {exc}", file=sys.stderr)
        return 2
    bound_host, bound_port = server.server_address[:2]
    address = bound_host.decode() if isinstance(bound_host, bytes) else str(bound_host)
    # The first line is machine-read by callers that asked for port 0.
    print(
        f"serving {Path(args.root).resolve()} at http://{address}:{bound_port}/",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Open a terminal on the operator's computer at a library export (ADR-0114).

The lab's API runs in Docker and cannot start a program on the host, so this
helper runs on the host itself, beside the stack. ``make app-up`` starts it and
``make app-down`` stops it. It does one thing: open the default terminal in a
folder under ``data/exports/``, where the library's *Export* copies a kept run
(ADR-0112). It never runs a command in that terminal.

- It listens on loopback only. The browser calls it directly, so it opens a
  terminal on the computer where the lab's page is open and never on another one.
- Every request carries a token. The helper writes it with its address to
  ``terminal-helper.json`` in the lab's credential store (``HARNESS_LAB_AUTH_DIR``,
  default ``~/.harness-lab/auth``). That store is outside the repository, which
  every run's container mounts, and the API mounts it read-only. The API hands
  the token to the lab's page. A web page from elsewhere cannot read the lab's
  API, so it has no token, and the helper refuses it.
- It opens only an existing folder directly under ``data/exports/``.

It uses the standard library only and runs as a plain script
(``python src/harness_lab_app/terminal_helper.py``), outside the lab's package
imports.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import logging
import os
import platform
import secrets
import shlex
import shutil
import signal
import subprocess  # nosec B404 - list form, fixed program per platform
import sys
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

logger = logging.getLogger("terminal-helper")

DEFAULT_PORT = 8019
PORT_ENV = "HARNESS_LAB_TERMINAL_HELPER_PORT"
# The operator's choice of terminal, when the platform default is not it: an
# application name on macOS (``iTerm``, ``Ghostty``), a command elsewhere.
TERMINAL_ENV = "HARNESS_LAB_TERMINAL"
INFO_NAME = "terminal-helper.json"
# The same store and default as native_auth.auth_root(), which this script,
# run outside the lab's package, does not import.
AUTH_DIR_ENV = "HARNESS_LAB_AUTH_DIR"
DEFAULT_AUTH_DIR = Path("~/.harness-lab/auth")
EXPORTS_RELATIVE = Path("data") / "exports"
MAX_BODY = 4096
# Terminals tried in order on Linux and other Unix desktops. The first two are
# the distribution's own choice of default terminal (the freedesktop
# ``xdg-terminal-exec`` and Debian/Ubuntu's ``x-terminal-emulator``).
LINUX_TERMINALS = (
    "xdg-terminal-exec",
    "x-terminal-emulator",
    "gnome-terminal",
    "ptyxis",
    "konsole",
    "xfce4-terminal",
    "kitty",
    "alacritty",
    "wezterm",
    "foot",
    "xterm",
)
MAC_FALLBACK_TERMINAL = "com.apple.Terminal"
# macOS has no "default terminal" setting. The closest is the application that
# opens shell scripts, which is what iTerm2's "Make iTerm2 Default Term" sets.
MAC_DEFAULT_TERMINAL_JXA = (
    'ObjC.import("CoreServices");'
    "const r = $.LSCopyDefaultRoleHandlerForContentType("
    '$("com.apple.terminal.shell-script"), 0xFFFFFFFF);'
    'r ? ObjC.castRefToObject(r).js : ""'
)


class TerminalError(RuntimeError):
    """No terminal could be opened."""


# ---- the helper's address, shared with the API ------------------------------


def default_auth_dir() -> Path:
    configured = os.environ.get(AUTH_DIR_ENV, "").strip()
    return Path(configured or DEFAULT_AUTH_DIR).expanduser()


def info_path(auth_dir: Path) -> Path:
    return auth_dir / INFO_NAME


def read_info(path: Path) -> dict[str, Any] | None:
    """The running helper's ``url``, ``token`` and ``pid``, or None."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    url, token = data.get("url"), data.get("token")
    if not isinstance(url, str) or not isinstance(token, str) or not token:
        return None
    return data


def write_info(path: Path, info: dict[str, Any]) -> None:
    """Write the file readable by its owner only, replacing it atomically."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(info, handle)
    os.replace(temporary, path)


# ---- which folder, which terminal --------------------------------------------


def export_folder(exports: Path, name: object) -> Path:
    """The export folder ``name`` names, refusing anything outside ``exports``.

    Raises ValueError for a name that is not a single folder name and
    LookupError for one that is not an existing export.
    """
    if (
        not isinstance(name, str)
        or name in {"", ".", ".."}
        or any(char in name for char in "/\\\0")
    ):
        raise ValueError("Not an export folder name.")
    folder = exports / name
    if folder.is_symlink() or not folder.is_dir():
        raise LookupError(f"No export named '{name}'.")
    if folder.resolve().parent != exports.resolve():
        raise ValueError("Not an export folder name.")
    return folder


def terminal_command(
    folder: Path,
    system: str,
    env: Mapping[str, str],
    which: Callable[[str], str | None],
    mac_default: Callable[[], str],
) -> list[str]:
    """The command that opens a terminal in ``folder`` on ``system``.

    It is started with ``folder`` as its working directory, which is where every
    terminal below opens its shell unless the command names another directory.
    """
    override = env.get(TERMINAL_ENV, "").strip()
    if system == "Darwin":
        if override:
            return ["open", "-a", override, str(folder)]
        return ["open", "-b", mac_default() or MAC_FALLBACK_TERMINAL, str(folder)]
    if system == "Windows":
        if override:
            return shlex.split(override)
        if which("wt"):
            return ["wt", "-d", str(folder)]
        return ["cmd", "/c", "start", "cmd"]
    if not env.get("DISPLAY") and not env.get("WAYLAND_DISPLAY"):
        raise TerminalError(
            "The terminal helper runs outside a desktop session, so it cannot "
            "open a window. Start it from a terminal on your desktop."
        )
    if override:
        return shlex.split(override)
    for name in LINUX_TERMINALS:
        found = which(name)
        if found:
            return [found]
    raise TerminalError(
        f"No terminal found. Set {TERMINAL_ENV} to the command that opens yours."
    )


def mac_default_terminal() -> str:
    """The bundle id of the app that opens shell scripts, or ``""``."""
    try:
        result = subprocess.run(  # nosec B603 B607 - fixed program and script
            ["osascript", "-l", "JavaScript", "-e", MAC_DEFAULT_TERMINAL_JXA],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def open_terminal(folder: Path) -> None:
    """Open the platform's terminal in ``folder``; raise TerminalError if not."""
    command = terminal_command(
        folder, platform.system(), os.environ, shutil.which, mac_default_terminal
    )
    try:
        process = subprocess.Popen(  # nosec B603 - list form, no shell
            command,
            cwd=folder,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as exc:
        raise TerminalError(f"Could not start {command[0]}: {exc}") from exc
    # A launcher (`open`, gnome-terminal's client) exits as soon as the window
    # is up, and a failure shows as its exit code. A terminal that stays in the
    # foreground (xterm, kitty) is still running here, which is success.
    try:
        code = process.wait(timeout=1.5)
    except subprocess.TimeoutExpired:
        return
    if code != 0:
        raise TerminalError(f"{command[0]} exited with code {code}.")


# ---- the HTTP server ----------------------------------------------------------


class HelperServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(
        self,
        address: tuple[str, int],
        token: str,
        exports: Path,
        launch: Callable[[Path], None],
    ) -> None:
        super().__init__(address, HelperHandler)
        self.token = token
        self.exports = exports
        self.launch = launch


class HelperHandler(BaseHTTPRequestHandler):
    server: HelperServer

    def log_message(self, format: str, *args: Any) -> None:
        logger.info("%s %s", self.address_string(), format % args)

    def _reply(self, status: int, body: dict[str, Any] | None = None) -> None:
        payload = json.dumps(body).encode() if body is not None else b""
        self.send_response(status)
        origin = self.headers.get("Origin")
        if origin:
            # Any page may ask; only one holding the token gets anything done.
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        if body is not None:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_OPTIONS(self) -> None:
        # The CORS preflight, including Chrome's for a request into loopback.
        self.send_response(204)
        origin = self.headers.get("Origin")
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Private-Network", "true")
        self.send_header("Access-Control-Max-Age", "600")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        if self.path == "/health":
            self._reply(200, {"ok": True, "pid": os.getpid()})
        else:
            self._reply(404, {"detail": "Not found"})

    def do_POST(self) -> None:
        if self.path != "/open":
            self._reply(404, {"detail": "Not found"})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0 or length > MAX_BODY:
            self._reply(413, {"detail": "Request too large."})
            return
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            body = None
        if not isinstance(body, dict):
            self._reply(400, {"detail": "Expected a JSON object."})
            return
        token = body.get("token")
        if not isinstance(token, str) or not secrets.compare_digest(
            token.encode(), self.server.token.encode()
        ):
            self._reply(403, {"detail": "Wrong or missing token."})
            return
        try:
            folder = export_folder(self.server.exports, body.get("folder"))
        except LookupError as exc:
            self._reply(404, {"detail": str(exc)})
            return
        except ValueError as exc:
            self._reply(400, {"detail": str(exc)})
            return
        try:
            self.server.launch(folder)
        except TerminalError as exc:
            self._reply(500, {"detail": str(exc)})
            return
        self._reply(200, {"ok": True, "path": str(folder)})


# ---- running and stopping -----------------------------------------------------


def _health(url: str) -> dict[str, Any] | None:
    # No proxy: an http_proxy without a no_proxy for loopback would send this
    # to the proxy and report a running helper as gone.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"{url}/health", timeout=2) as response:  # nosec B310 - loopback URL the helper wrote
            data = json.loads(response.read())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _running(info: dict[str, Any] | None) -> bool:
    """True when the helper ``info`` describes answers as that same process."""
    if info is None:
        return False
    health = _health(str(info["url"]))
    return health is not None and health.get("pid") == info.get("pid")


def status(path: Path) -> int:
    info = read_info(path)
    if _running(info) and info is not None:
        logger.info(
            "The terminal helper runs at %s (pid %s).", info["url"], info["pid"]
        )
        return 0
    logger.info("The terminal helper is not running.")
    return 1


def stop(path: Path) -> int:
    info = read_info(path)
    # Only a pid the helper itself confirms is signalled, never a stale one
    # the system may have handed to another program since.
    if _running(info) and info is not None:
        os.kill(int(info["pid"]), signal.SIGTERM)
        logger.info("Stopped the terminal helper (pid %s).", info["pid"])
    path.unlink(missing_ok=True)
    return 0


def serve(path: Path, exports: Path, port: int, detach: bool = False) -> int:
    if detach and hasattr(os, "setsid"):
        # Out of the launching shell's process group, so a Ctrl-C in the
        # terminal that ran `make app-up` does not reach it.
        with contextlib.suppress(OSError):
            os.setsid()
    existing = read_info(path)
    if _running(existing) and existing is not None:
        logger.info("The terminal helper already runs at %s.", existing["url"])
        return 0
    token = secrets.token_urlsafe(32)
    try:
        server = HelperServer(("127.0.0.1", port), token, exports, open_terminal)
    except OSError as exc:
        logger.error("Cannot listen on 127.0.0.1:%s: %s", port, exc)
        return 1
    url = f"http://127.0.0.1:{server.server_port}"
    write_info(path, {"url": url, "token": token, "pid": os.getpid()})

    def _exit(_signum: int, _frame: object) -> None:
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, _exit)
    logger.info("Terminal helper at %s for %s", url, exports)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        current = read_info(path)
        if current is not None and current.get("pid") == os.getpid():
            path.unlink(missing_ok=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[2],
        help="the lab's repository root (default: this file's checkout)",
    )
    parser.add_argument(
        "--auth-dir",
        type=Path,
        default=None,
        help=f"the lab's credential store (default: ${AUTH_DIR_ENV} or "
        f"{DEFAULT_AUTH_DIR})",
    )
    parser.add_argument(
        "--port", type=int, default=int(os.environ.get(PORT_ENV) or DEFAULT_PORT)
    )
    parser.add_argument(
        "--detach", action="store_true", help="leave the launching process group"
    )
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--stop", action="store_true", help="stop a running helper")
    action.add_argument(
        "--status", action="store_true", help="exit 0 when a helper is running"
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    path = info_path((args.auth_dir or default_auth_dir()).expanduser())
    if args.stop:
        return stop(path)
    if args.status:
        return status(path)
    exports = args.root.resolve() / EXPORTS_RELATIVE
    return serve(path, exports, args.port, detach=args.detach)


if __name__ == "__main__":
    sys.exit(main())

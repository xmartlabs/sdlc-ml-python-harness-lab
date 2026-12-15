"""The host's terminal helper opens a library export, and nothing else (ADR-0114)."""

from __future__ import annotations

import json
import os
import stat
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from harness_lab_app import library_api, native_auth, terminal_helper
from harness_lab_app.terminal_helper import (
    HelperServer,
    TerminalError,
    export_folder,
    terminal_command,
)

TOKEN = "s3cret-token"


@pytest.fixture
def exports(tmp_path: Path) -> Path:
    folder = tmp_path / "data" / "exports"
    (folder / "chess-K-001").mkdir(parents=True)
    return folder


# ---- which folder ---------------------------------------------------------------


def test_an_export_folder_is_opened_by_its_name(exports):
    assert export_folder(exports, "chess-K-001") == exports / "chess-K-001"


@pytest.mark.parametrize("name", ["", ".", "..", "../app", "a/b", "a\\b", None, 7])
def test_a_name_that_could_leave_the_exports_is_refused(exports, name):
    with pytest.raises(ValueError):
        export_folder(exports, name)


def test_a_missing_export_or_a_link_out_of_the_exports_is_not_found(exports, tmp_path):
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (exports / "sneaky").symlink_to(outside)
    (exports / "a-file").write_text("not a folder")
    for name in ("gone", "sneaky", "a-file"):
        with pytest.raises(LookupError):
            export_folder(exports, name)


# ---- which terminal -------------------------------------------------------------


def _which(*present: str):
    return lambda name: f"/usr/bin/{name}" if name in present else None


def test_macos_opens_the_app_that_opens_shell_scripts(tmp_path):
    command = terminal_command(
        tmp_path, "Darwin", {}, _which(), lambda: "com.googlecode.iterm2"
    )
    assert command == ["open", "-b", "com.googlecode.iterm2", str(tmp_path)]


def test_macos_falls_back_to_terminal_app_and_honours_an_override(tmp_path):
    assert terminal_command(tmp_path, "Darwin", {}, _which(), lambda: "")[2] == (
        "com.apple.Terminal"
    )
    override = {"HARNESS_LAB_TERMINAL": "Ghostty"}
    assert terminal_command(tmp_path, "Darwin", override, _which(), lambda: "") == [
        "open",
        "-a",
        "Ghostty",
        str(tmp_path),
    ]


def test_linux_prefers_the_distributions_default_terminal(tmp_path):
    desktop = {"DISPLAY": ":0"}
    command = terminal_command(
        tmp_path, "Linux", desktop, _which("xterm", "x-terminal-emulator"), str
    )
    assert command == ["/usr/bin/x-terminal-emulator"]
    override = {**desktop, "HARNESS_LAB_TERMINAL": "kitty --single-instance"}
    assert terminal_command(tmp_path, "Linux", override, _which(), str) == [
        "kitty",
        "--single-instance",
    ]


def test_linux_without_a_desktop_or_a_terminal_says_why(tmp_path):
    with pytest.raises(TerminalError, match="desktop session"):
        terminal_command(tmp_path, "Linux", {}, _which("xterm"), str)
    with pytest.raises(TerminalError, match="HARNESS_LAB_TERMINAL"):
        terminal_command(tmp_path, "Linux", {"WAYLAND_DISPLAY": "w-0"}, _which(), str)


def test_windows_opens_windows_terminal_in_the_folder(tmp_path):
    assert terminal_command(tmp_path, "Windows", {}, _which("wt"), str) == [
        "wt",
        "-d",
        str(tmp_path),
    ]


# ---- the server -----------------------------------------------------------------


@pytest.fixture
def helper(exports):
    opened: list[Path] = []
    failure: list[str] = []

    def launch(folder: Path) -> None:
        if failure:
            raise TerminalError(failure[0])
        opened.append(folder)

    server = HelperServer(("127.0.0.1", 0), TOKEN, exports, launch)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield {
            "url": f"http://127.0.0.1:{server.server_port}",
            "opened": opened,
            "failure": failure,
            "exports": exports,
        }
    finally:
        server.shutdown()
        server.server_close()


def _post(url: str, body: dict) -> tuple[int, dict]:
    status, payload, _origin = _post_from_page(url, body)
    return status, payload


def _post_from_page(url: str, body: dict) -> tuple[int, dict, str | None]:
    """POST as the lab's page would: from its origin, and say what CORS allows."""
    request = urllib.request.Request(
        f"{url}/open",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "Origin": "http://localhost:5173"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as response:  # nosec B310 - loopback test server
            origin = response.headers["Access-Control-Allow-Origin"]
            return response.status, json.loads(response.read()), origin
    except urllib.error.HTTPError as error:
        origin = error.headers["Access-Control-Allow-Origin"]
        return error.code, json.loads(error.read()), origin


def test_the_helper_opens_an_export_for_the_token_holder_only(helper):
    status, _ = _post(helper["url"], {"folder": "chess-K-001", "token": "guess"})
    assert status == 403
    status, _ = _post(helper["url"], {"folder": "chess-K-001"})
    assert status == 403
    assert helper["opened"] == []

    status, body, origin = _post_from_page(
        helper["url"], {"folder": "chess-K-001", "token": TOKEN}
    )

    assert status == 200
    # Without it the browser drops the answer, and the page reports a failure.
    assert origin == "http://localhost:5173"
    assert helper["opened"] == [helper["exports"] / "chess-K-001"]
    assert body["path"].endswith("chess-K-001")


def test_the_helper_refuses_folders_outside_the_exports(helper):
    assert _post(helper["url"], {"folder": "../app", "token": TOKEN})[0] == 400
    assert _post(helper["url"], {"folder": "gone", "token": TOKEN})[0] == 404
    assert helper["opened"] == []


def test_a_terminal_that_fails_to_open_reaches_the_page(helper):
    helper["failure"].append("No terminal found.")
    status, body = _post(helper["url"], {"folder": "chess-K-001", "token": TOKEN})
    assert (status, body["detail"]) == (500, "No terminal found.")


def test_the_preflight_lets_the_lab_page_call_into_loopback(helper):
    request = urllib.request.Request(
        f"{helper['url']}/open",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Private-Network": "true",
        },
        method="OPTIONS",
    )
    with urllib.request.urlopen(request, timeout=5) as response:  # nosec B310 - loopback test server
        assert response.status == 204
        assert response.headers["Access-Control-Allow-Origin"] == (
            "http://localhost:5173"
        )
        assert response.headers["Access-Control-Allow-Private-Network"] == "true"
        assert "Content-Type" in response.headers["Access-Control-Allow-Headers"]


# ---- the address it shares with the API ----------------------------------------


def test_the_address_file_is_private_and_a_broken_one_reads_as_absent(tmp_path):
    path = terminal_helper.info_path(tmp_path)
    assert terminal_helper.read_info(path) is None

    terminal_helper.write_info(path, {"url": "http://127.0.0.1:1", "token": "t"})

    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert terminal_helper.read_info(path) == {
        "url": "http://127.0.0.1:1",
        "token": "t",
    }
    path.write_text("{not json")
    assert terminal_helper.read_info(path) is None
    path.write_text(json.dumps({"url": "http://127.0.0.1:1", "token": ""}))
    assert terminal_helper.read_info(path) is None


def test_stop_never_signals_a_pid_the_helper_does_not_confirm(tmp_path, monkeypatch):
    # A stale file: the helper died, and its pid may belong to anything now.
    path = terminal_helper.info_path(tmp_path)
    terminal_helper.write_info(
        path, {"url": "http://127.0.0.1:9", "token": "t", "pid": os.getpid()}
    )
    signalled: list[int] = []
    monkeypatch.setattr(os, "kill", lambda pid, _sig: signalled.append(pid))

    assert terminal_helper.stop(path) == 0

    assert signalled == []
    assert not path.exists()


def test_stop_signals_the_helper_that_confirms_its_pid(helper, tmp_path, monkeypatch):
    # The helper fixture serves from this process, so /health reports our pid.
    path = terminal_helper.info_path(tmp_path)
    terminal_helper.write_info(
        path, {"url": helper["url"], "token": TOKEN, "pid": os.getpid()}
    )
    signalled: list[int] = []
    monkeypatch.setattr(os, "kill", lambda pid, _sig: signalled.append(pid))

    assert terminal_helper.status(path) == 0
    assert terminal_helper.stop(path) == 0

    assert signalled == [os.getpid()]


def test_the_helper_and_the_api_agree_on_the_credential_store(tmp_path, monkeypatch):
    # The token stays out of the repository, which every run's container
    # mounts. The helper cannot import native_auth, so it repeats its rule.
    monkeypatch.delenv("HARNESS_LAB_AUTH_DIR", raising=False)
    assert terminal_helper.default_auth_dir() == native_auth.auth_root()
    monkeypatch.setenv("HARNESS_LAB_AUTH_DIR", str(tmp_path))
    assert terminal_helper.default_auth_dir() == native_auth.auth_root() == tmp_path


def test_the_api_hands_the_page_the_helpers_address(tmp_path, monkeypatch):
    monkeypatch.setenv("HARNESS_LAB_AUTH_DIR", str(tmp_path))
    app = FastAPI()
    app.include_router(library_api.library_router)
    client = TestClient(app)

    missing = client.get("/api/terminal-helper")
    assert missing.status_code == 404
    assert "terminal-helper-start" in missing.json()["detail"]

    terminal_helper.write_info(
        terminal_helper.info_path(tmp_path),
        {"url": "http://127.0.0.1:8019", "token": "t", "pid": 1},
    )
    found = client.get("/api/terminal-helper")
    assert found.json() == {"url": "http://127.0.0.1:8019", "token": "t"}

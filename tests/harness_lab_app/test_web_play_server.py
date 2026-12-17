"""The static server a web game is played and graded through (ADR-0117)."""

from __future__ import annotations

import sys
import threading
from collections.abc import Iterator
from http.client import HTTPConnection, HTTPResponse
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
_SCRIPTS = REPO_ROOT / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import web_play_server  # noqa: E402


@pytest.fixture
def site(tmp_path: Path) -> Path:
    root = tmp_path / "site"
    (root / "src").mkdir(parents=True)
    (root / "assets").mkdir()
    (root / "index.html").write_text("<!doctype html><title>game</title>")
    (root / "src" / "main.js").write_text("export const ready = true;\n")
    (root / "assets" / "car.glb").write_bytes(b"glTF\x02\x00\x00\x00")
    (root / "assets" / "physics.wasm").write_bytes(b"\x00asm\x01\x00\x00\x00")
    (root / "assets" / "map.json").write_text("{}")
    outside = tmp_path / "outside.txt"
    outside.write_text("not part of the workspace")
    (root / "escape.txt").symlink_to(outside)
    (root / "inside.js").symlink_to(root / "src" / "main.js")
    # A folder whose index page is a link out of the root: the base class
    # opens a folder's index.html without checking where it leads.
    (root / "sub").mkdir()
    (root / "sub" / "index.html").symlink_to(outside)
    # What a workspace holds that is not the game.
    (root / ".git").mkdir()
    (root / ".git" / "config").write_text("[core]\n")
    (root / ".lab-grade").mkdir()
    (root / ".lab-grade" / "logic.json").write_text("{}")
    (root / ".env").write_text("SECRET=1\n")
    return root


@pytest.fixture
def server(site: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[str, int]]:
    monkeypatch.setenv("WEB_PLAY_QUIET", "1")
    httpd = web_play_server.make_server(site, "127.0.0.1", 0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    host, port = httpd.server_address[:2]
    try:
        yield str(host), int(port)
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def _request(
    server: tuple[str, int], method: str, path: str
) -> tuple[HTTPResponse, bytes]:
    connection = HTTPConnection(*server, timeout=5)
    try:
        connection.request(method, path)
        response = connection.getresponse()
        return response, response.read()
    finally:
        connection.close()


def test_a_served_file_carries_the_isolation_headers(server: tuple[str, int]) -> None:
    response, body = _request(server, "GET", "/index.html")
    assert response.status == 200
    assert body.startswith(b"<!doctype html>")
    policy = response.getheader("Content-Security-Policy")
    assert policy == web_play_server.CONTENT_SECURITY_POLICY
    assert response.getheader("Access-Control-Allow-Origin") == "*"
    assert response.getheader("Cross-Origin-Resource-Policy") == "cross-origin"
    assert response.getheader("X-Content-Type-Options") == "nosniff"
    assert response.getheader("Referrer-Policy") == "no-referrer"
    assert response.getheader("Cache-Control") == "no-store"


def test_the_policy_gives_the_page_an_opaque_origin_and_no_other_host() -> None:
    """Held here so a change to the policy is a decision, not an edit (ADR-0117)."""
    directives = [
        part.strip() for part in web_play_server.CONTENT_SECURITY_POLICY.split(";")
    ]
    # No allow-same-origin: the page never gets this server's origin, so it has
    # no cookies and no storage, in the lab's iframe or in a tab of its own.
    assert directives[0] == "sandbox allow-scripts allow-pointer-lock"
    assert "default-src 'self' data: blob:" in directives
    assert "connect-src 'self' data: blob:" in directives
    assert "frame-src 'none'" in directives
    assert "form-action 'none'" in directives
    assert "base-uri 'none'" in directives
    for directive in directives[1:]:
        for source in directive.split()[1:]:
            assert source.startswith("'") or source in ("data:", "blob:"), directive


def test_an_error_response_is_under_the_policy_too(server: tuple[str, int]) -> None:
    response, _body = _request(server, "GET", "/missing.html")
    assert response.status == 404
    assert (
        response.getheader("Content-Security-Policy")
        == web_play_server.CONTENT_SECURITY_POLICY
    )


@pytest.mark.parametrize("path", ["/", "/src/", "/src", "/assets/"])
def test_a_folder_is_never_served(server: tuple[str, int], path: str) -> None:
    """Not as a listing and not through its index page: callers name the file."""
    response, body = _request(server, "GET", path)
    assert response.status == 404
    assert b"main.js" not in body
    assert b"<title>game</title>" not in body


def test_a_folder_index_that_links_out_of_the_root_is_not_served(
    server: tuple[str, int],
) -> None:
    for path in ("/sub/", "/sub"):
        response, body = _request(server, "GET", path)
        assert response.status == 404
        assert b"not part of the workspace" not in body


@pytest.mark.parametrize(
    "path",
    [
        "/.git/config",
        "/.lab-grade/logic.json",
        "/.env",
        "/src/../.env",
        "/%2egit/config",
    ],
)
def test_a_hidden_path_is_never_served(server: tuple[str, int], path: str) -> None:
    response, body = _request(server, "GET", path)
    assert response.status == 404
    assert b"SECRET" not in body
    assert b"[core]" not in body


def test_a_link_that_leaves_the_root_is_not_found(server: tuple[str, int]) -> None:
    response, body = _request(server, "GET", "/escape.txt")
    assert response.status == 404
    assert b"not part of the workspace" not in body


def test_a_link_that_stays_inside_the_root_is_served(server: tuple[str, int]) -> None:
    response, body = _request(server, "GET", "/inside.js")
    assert response.status == 200
    assert body == b"export const ready = true;\n"


@pytest.mark.parametrize(
    "path", ["/../outside.txt", "/src/../../outside.txt", "/%2e%2e/outside.txt"]
)
def test_a_path_cannot_climb_out_of_the_root(
    server: tuple[str, int], path: str
) -> None:
    response, body = _request(server, "GET", path)
    assert response.status == 404
    assert b"not part of the workspace" not in body


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE", "PATCH"])
def test_the_server_is_read_only(server: tuple[str, int], method: str) -> None:
    response, _body = _request(server, method, "/index.html")
    assert response.status == 405


@pytest.mark.parametrize(
    ("path", "content_type"),
    [
        ("/src/main.js", "text/javascript"),
        ("/assets/car.glb", "model/gltf-binary"),
        ("/assets/physics.wasm", "application/wasm"),
        ("/assets/map.json", "application/json"),
        ("/index.html", "text/html"),
    ],
)
def test_the_types_a_3d_page_needs_are_stated(
    server: tuple[str, int], path: str, content_type: str
) -> None:
    """A module served as text/plain does not load under nosniff."""
    response, _body = _request(server, "GET", path)
    assert response.status == 200
    assert response.getheader("Content-Type") == content_type


def test_a_root_that_is_not_a_directory_is_refused(tmp_path: Path) -> None:
    with pytest.raises(NotADirectoryError):
        web_play_server.make_server(tmp_path / "missing", "127.0.0.1", 0)
    assert web_play_server.main(["--root", str(tmp_path / "missing")]) == 2


def test_the_starter_ships_the_same_server_byte_for_byte() -> None:
    """One policy for play, for grading and for the agent's own tests (ADR-0117)."""
    source = REPO_ROOT / "scripts" / "web_play_server.py"
    starter = REPO_ROOT / "benchmarks" / "opencity-web-v1" / "starter/tools/serve.py"
    assert starter.read_bytes() == source.read_bytes()

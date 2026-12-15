# ADR-0114: A host helper opens a library export in a terminal

## Status

Accepted, 2026-12-15. Extends [ADR-0112](0112-runs-worth-keeping-live-in-a-library.md).

## Context

The library's *Export* copies a kept run to `data/exports/<folder>/` (ADR-0112)
and prints the path. To clone, run or version that folder, the operator had to
copy the path into a terminal themselves. They asked for an *Open in terminal*
button that opens their default terminal there, on macOS, Ubuntu or any other
desktop.

The lab's API runs in Docker. A container cannot start a program on the host,
so the API cannot open a terminal by itself. Without a process on the host,
nothing can:

- A `.command` or `.desktop` file served for download arrives quarantined and
  without its executable bit.
- No URL scheme opens "the terminal at this folder" on every platform.
- The API calling a host service through `host.docker.internal` reaches the
  host's loopback on Docker Desktop only. On Linux the service would have to
  listen on the Docker bridge, where every run's container can reach it too.

## Decision

- **A small helper runs on the host.** `src/harness_lab_app/terminal_helper.py`
  uses the standard library only and runs as a plain script, on the lab's
  virtualenv Python or the system `python3`.
  - `make app-up` and `make app-up-prod` start it in the background.
  - `make app-down` and `make app-down-prod` stop it.
  - `make terminal-helper-start`, `-stop` and `-status` manage it alone, and
    its log goes to `data/app/terminal-helper.log`.
- **It does one thing.** `POST /open {folder, token}` opens a terminal whose
  working directory is `data/exports/<folder>`.
  - It runs no command in that terminal.
  - It accepts only a single folder name for an existing directory directly
    under `data/exports/`. A path, `..` or a symlink is refused.
- **The browser calls it, on loopback.** The helper listens on
  `127.0.0.1:8019` (`HARNESS_LAB_TERMINAL_HELPER_PORT`).
  - The page calls the helper directly, so the terminal opens on the computer
    where the page is open.
  - The button shows only when the page is served from `localhost` or
    `127.0.0.1`, where that computer is also the lab's.
  - The helper answers the CORS preflight, including Chrome's
    `Access-Control-Allow-Private-Network`.
- **A token, handed out by the API.** At startup the helper writes its URL,
  a random token and its pid to `terminal-helper.json` in the lab's credential
  store (`HARNESS_LAB_AUTH_DIR`, default `~/.harness-lab/auth`, ADR-0094), mode
  0600.
  - The file is not in the repository on purpose. Every run's container mounts
    the whole repository read-write at `/app`, so a file there is readable by
    any agent. The API mounts the store read-only. A run gets only its own
    provider's subdirectory.
  - `GET /api/terminal-helper` reads that file and returns the URL and token to
    the page. It sits behind the lab's own authentication when a password is set.
  - A page from another site cannot read the lab's API, so it has no token, and
    the helper refuses it.
- **The default terminal of each platform.**
  - macOS has no default-terminal setting. The helper opens the app registered
    to open shell scripts, which is what iTerm2's *Make iTerm2 Default Term*
    sets, and falls back to Terminal.app. It runs `open -b <bundle id> <folder>`.
  - On Linux it tries `xdg-terminal-exec`, then `x-terminal-emulator` (the
    Debian/Ubuntu alternative), then common terminals, started in the folder.
    Without `DISPLAY` or `WAYLAND_DISPLAY` it says it has no desktop session.
  - On Windows it tries `wt -d <folder>`, then `cmd`.
  - `HARNESS_LAB_TERMINAL` overrides the choice: an app name on macOS, a
    command elsewhere.
- **Stopping is safe against stale pids.** `--stop` signals the pid in the file
  only when the helper answering on that URL reports that same pid.

## Consequences

- *Open in terminal* works where the lab and the browser share a computer, which
  is the usual case. From another computer, or on a headless server, the button
  is hidden or explains why it failed, and the printed path stays.
- The lab now has one process outside Docker. It does not restart with the host
  the way the containers do. After a reboot, `make terminal-helper-start` (or
  `make app-up`) starts it again. Until then the button says it is not running.
- On Docker Desktop, a run's container can reach the host's loopback, and with
  it the helper and the API's published port.
  - With an admin password set (`make set-password`), a run has no way to the
    token: the file is outside its mounts and the API asks for a session.
  - Without one, the API answers anyone who reaches it, a run included, as it
    already does for every other endpoint. A run could then get the token and
    open a terminal at an export.
  - That matters because a run can also write into `data/exports/` through its
    repository mount. Opening a terminal there runs the operator's shell
    start-up, and a git-aware prompt runs `git status`, which honours a planted
    `.git/config` (`core.fsmonitor`).
  - Closing this fully means a password on the lab, or the repository mount
    made narrower for runs. Both are outside this decision.
- Opening a terminal in a folder is the same as `cd` into it. Shell hooks that
  read files on `cd` (direnv, mise) still ask before trusting a folder the
  operator has not trusted.

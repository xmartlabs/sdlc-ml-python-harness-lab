# ADR-0117: A browser game is played in a page with no origin

- **Status:** Accepted
- **Date:** 2026-12-16
- **Deciders:** Marcos Soto
- **Related:** [ADR-0002](0002-celery-docker-per-run-execution.md),
  [ADR-0067](0067-a-frontend-case-is-graded-in-a-real-browser.md),
  [ADR-0078](0078-a-case-can-name-its-own-machine.md),
  [ADR-0111](0111-active-now-reconciles-sandboxes-with-docker.md)

## Context

The Play tab (ADR-0078) opens a noVNC desktop and starts the case's game there. That
suits a native engine. It does not suit a game built for the browser: the game would
run in a Chromium inside a container, on a CPU renderer, behind a video stream, when
the operator already has a browser and a GPU.

Playing it in the operator's own browser raises a different question. The game is
JavaScript a model wrote. A page served on `localhost` next to the lab could, by
default, call the lab's API, read what the browser stores for it, and reach the
network. Two facts about the lab matter here:

- The session cookie is `HttpOnly` and `SameSite=Lax` (`api.py`, the login route).
- The API sends no CORS headers. The session middleware refuses a mutating request
  whose `Origin` is not the lab's host, but only when a password is set. In open
  mode it checks nothing (`session_middleware.py`).

So the cookie alone is not the boundary, and in open mode there is no cookie at all.
The page itself has to be unable to make the request.

## Decision

1. **A fourth sandbox kind, `web`.** A case opts in with `play_web: index.html` in
   `task.yaml`. The worker copies the run's workspace, as for the other kinds, and
   starts the case's sandbox image (the shared one by default) with `MODE=web`. The
   entrypoint serves `/work` on port 8080 with `scripts/web_play_server.py`. The URL
   is `http://localhost:<host_port>/<play_web>`. No new image.
2. **`play_web` is a plain path.** Letters, digits, `.`, `_`, `-` and `/`, each
   segment starting with a letter, digit, `_` or `-`, ending in `.html`, at most 200
   characters. That excludes `..`, a leading `/`, a backslash, a query, a fragment
   and a scheme. A bad value fails at seed time with the reason. A case declares
   `play_command` or `play_web`, not both: one Play tab, one way to start the game.
3. **The isolation is in the response headers, not in the page that embeds it.** The
   server sends, on every response:
   - `Content-Security-Policy: sandbox allow-scripts allow-pointer-lock`, which gives
     the document an opaque origin wherever it is opened, in the lab's iframe or in
     a tab of its own;
   - fetch directives that allow this server, `data:` and `blob:` only, plus
     `frame-src 'none'`, `object-src 'none'`, `base-uri 'none'` and
     `form-action 'none'`;
   - `Access-Control-Allow-Origin: *`, which is what lets an opaque-origin document
     load its own modules, JSON, textures and models. The server holds one workspace
     copy and takes no credentials, so there is nothing to steal through it.
   The lab's iframe carries `sandbox="allow-scripts allow-pointer-lock"` as well,
   never `allow-same-origin`, and delegates only `fullscreen`, `gamepad` and
   `autoplay`.
4. **The container gets nothing it does not need.** It serves files and does nothing
   else: the workspace copy is mounted read-only, the root filesystem is read-only,
   every capability is dropped, `no-new-privileges` is set, memory is capped at
   256 MB and processes at 128, and the port is published on `127.0.0.1` only. The
   other kinds keep their options.
5. **A link in the workspace is not followed into the web copy.** The other kinds
   copy what a symbolic link points at, as they always have. For `web` a link stays
   a link, and the server answers 404 for one that resolves outside its root. A
   model can therefore not plant a link to a file of the worker's and have a page
   read the copy. The server serves regular files only: never a folder, not even
   through its `index.html`, because the standard handler opens that file without
   checking where it leads. Every caller names the page it wants. It also refuses
   any path with a hidden segment (`.git/`, `.lab-grade/`, `.env`): a page never
   needs them. Both gaps were found in review and are covered by tests; before the
   fix, a linked `index.html` let a page read any file of the validation container.
6. **One server, three users.** `scripts/web_play_server.py` uses the standard
   library only. The sandbox image copies it, the grader runs it, and the web case's
   starter ships a byte-identical copy held by a test. What is graded is what is
   played, under the same policy.

## Evidence

Probed on 2026-12-16 in headless Chromium inside the runner image, with no network.

Under this policy:

- the page reports its origin as `"null"`;
- `localStorage` and `document.cookie` throw `SecurityError`;
- a `fetch` to another origin is refused by CSP, and zero requests reach that origin;
- a `blob:` Worker runs;
- Three.js r187 renders WebGL2 with ES modules through an import map.

What the page can still do, measured the same day against a second server standing
in for the lab, with a `SameSite=Lax` cookie set on it:

| Attempt | In the lab's iframe | In a tab of its own |
|---|---|---|
| Submit a form to the lab | blocked | blocked |
| `window.open`, or a link with `target="_blank"` | blocked | blocked |
| Navigate the top window | blocked | (it is the top window) |
| Navigate **itself** to the lab with a GET | reaches it, **without** the cookie | reaches it, **with** the cookie |

The sandbox container was started with the options in Decision 4 and the edited
entrypoint: it served the probe page with the headers above, `/work` and `/` were
read-only, the effective capability set was empty, and the port was bound to
`127.0.0.1`. It needed no writable `/tmp`.

## Consequences

- A person plays a browser game at native speed, on their own GPU, in the run page
  or in a tab of its own, and the game cannot read the lab's data or call its API
  from script.
- The game has no `localStorage`, no cookies and no IndexedDB. The case's prompt has
  to say so, or a model will write a save system that throws.
- **One gap remains, and it is a rule for the API.** No CSP directive stops a
  document from navigating itself. The page can send one GET to any URL and cannot
  read the answer. From a tab of its own that GET carries the lab's session cookie,
  because `SameSite=Lax` allows top-level navigations. A lab GET route must
  therefore never change state. The same navigation can carry data out in a URL, but
  the page can only read its own workspace copy, which is why Decision 5 matters.
- The web sandbox publishes on loopback only. A lab reached from another machine
  cannot show the game until the port is forwarded; the other kinds already assume
  `localhost` in their URLs.
- Play and grading share one server file. A change to its policy is a change to
  this decision, and the tests hold the policy line.

## Alternatives considered

- **Play it in Chromium on the noVNC desktop.** Rejected: it works today through
  `play_command`, but it is a CPU renderer behind a video stream, and the point of a
  web game is that the operator's browser can run it.
- **Serve the workspace from the lab's API.** Rejected: the game would share the
  lab's origin, and only the iframe attribute would stand between a model's script
  and the API. Opening the same URL in a tab would remove even that.
- **Rely on the iframe's `sandbox` attribute alone.** Rejected: it protects the
  embedded view only. The header protects every way the URL can be opened.
- **A separate hostname per run instead of an opaque origin.** Rejected for now: it
  needs DNS or a proxy on the operator's machine, and it would still leave storage
  and cookies to reason about.
- **Remove "Open in a new tab".** Considered because of the cookie on a
  self-navigation. Kept: the request is a GET whose answer the page cannot read, and
  a larger view is what a game needs.

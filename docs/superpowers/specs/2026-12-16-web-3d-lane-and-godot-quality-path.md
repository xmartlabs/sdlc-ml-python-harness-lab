# Spec: a web 3D lane (`opencity-web-v1`) and a Godot quality path

**Date:** 2026-12-16. **Background:**
[analysis](../../plans/2026-12-16-realistic-3d-and-compute-lanes.md).
**Authorised by the operator:** build option A and option B; the remote compute
layer stays analysis only. Nothing is committed by the agents doing this work.

## Why

The Godot 3D cases look plain and play slowly for two separate reasons: a CPU
renderer, and case rules that forbid meshes and textures. This work removes both for
new cases, without touching the existing instruments.

## Part A — Godot quality path (tooling only)

The three Godot cases, their graders and their prompts do **not** change (ADR-0073).

- `Dockerfile.runner-godot` already gained `mesa-vulkan-drivers` and
  `godot-render-forward` in the working tree. Keep them.
- Verify, inside the image and under the validation lane's options, that Godot 4.7.2
  writes a frame-by-frame movie (`--write-movie`, `--fixed-fps`) on both
  `godot-render` and `godot-render-forward`. Record seconds per frame.
- Add a way to turn the result into an mp4 only if its disk cost is small; measure
  the layer first and say what it costs.
- Document the path in `docs/guide-3d-game-cases.md`: what it is for (stills and a
  flyover in a continuation run), what it costs, and that graders never use it.

## Part B — the web lane

### The case: `benchmarks/opencity-web-v1/`

The same game as `opencity3d-v1`, built for the browser with Three.js: a city from
OpenStreetMap data, on foot and by car, traffic, a minimap. Same five phases.

- **Image:** the shared runner. No `runner_image`. Node 20 and Playwright Chromium
  are already there; headless Chromium has WebGL 1 and 2 on SwiftShader and no
  WebGPU (measured 2026-12-16), so the game must run on `THREE.WebGLRenderer`.
- **Entry point:** `{workspace}/index.html`, served over HTTP from the workspace
  root. Relative URLs only. No network at any time.
- **Starter** (copied into the workspace, ADR-0068):
  - `data/ciudad-vieja.json`, the same map as the Godot case;
  - `vendor/three/`, Three.js 0.187.0 (the version `frontend/` pins) with the addons
    a game needs and its licence, loaded through an import map;
  - `assets/kit/`, a small kit of CC0 assets (see below);
  - `tools/serve.py`, the static server the lab also uses, so the agent tests under
    the same headers.
- **Rules:** the agent's own code only, plus the vendored library and the kit. The
  grader identifies kit and vendor files by hash. No other binary models, nothing
  downloaded, no CDN.
- **Contract:** a global `window.City` with the same members as the Godot `City`
  autoload, in camelCase, plus what the browser needs:
  - a manual stepping mode, so the grader advances exactly N fixed 1/60 s ticks and
    wall-clock time under software rendering never decides a check;
  - scene conventions that replace Godot groups and metadata (how buildings, the
    player, traffic and vehicles are found in the Three.js scene; the minimap and
    the attribution as DOM elements with fixed ids);
  - `?map=<url>` in place of `--map=`;
  - real keyboard events for the input checks.
  Every name the grader uses is in the prompt.
- **Grader:** a port of `opencity3d-v1/grader/grade.py`. The run-seeded held-out map
  and probes, and the geometry checks, carry over. `harvest.gd` becomes a Playwright
  harvester that writes the same answer files, so a check changes only where the
  engine forced it. Each changed check is listed in the case README with the reason.
  One command per check; exit 124 when the lab could not measure.
- **Realism is asked for, and not scored in the pass rate.** The prompt asks for
  physically based materials, shadows, sky and atmosphere, post-processing, facades,
  street detail and the kit's models. The harvest also saves stills from seeded
  cameras to `.lab-grade/captures/` for a later judgement score. Frame time stays an
  observation.
- **Calibration (ADR-0057):** an empty workspace, a plausible weaker build and a
  reference solution, kept in `data/reference/opencity-web-v1/` (git-ignored). The
  reference is written from the prompt alone.

### The asset kit

Same materials for every model, so the case measures what each does with them.

- CC0 only, each source and licence listed in `assets/kit/LICENSES.md`, verified at
  the source when fetched.
- Target: a few car models (glTF binary), a handful of PBR texture sets at 1k
  (asphalt, pavement, facade materials), one small HDR sky. **10 MB at most** in
  total.
- If a CC0 source cannot be fetched and verified, ship without that part and say so
  in the README. Never include an asset whose licence was not read.

### Play in the browser

- **A fourth sandbox kind, `web`.** The worker copies the workspace as it does for
  the other kinds and starts the shared sandbox image with `MODE=web`, which serves
  `/work` on one port with `scripts/web_play_server.py`. No new image.
- **A case opts in** with `play_web: index.html` in `task.yaml`. The run page then
  shows the Play tab with the game in an iframe, the play guide next to it, and a
  link to open it in its own tab.
- **Isolation.** The game is code a model wrote, running in the operator's browser.
  The server sends `Content-Security-Policy: sandbox allow-scripts
  allow-pointer-lock; default-src 'self' data: blob:` (with what Three.js needs for
  workers and WebAssembly) and `Access-Control-Allow-Origin: *`. The document
  therefore has an opaque origin wherever it is opened: no cookies, no storage, and
  no request to any other origin, the lab API included. The iframe carries the same
  sandbox attribute. The prompt tells the agent there is no `localStorage`.
- **One server, three users.** `scripts/web_play_server.py` (standard library only)
  is the single source. The sandbox image copies it, the grader runs it from `/app`,
  and the case starter ships a byte-identical copy held by a test.

### Out of scope

- A judge for the captures.
- Any change to the Godot cases, their graders or their images beyond part A.
- The remote compute layer.

## Disk

- `.dockerignore` now excludes the working data that `COPY . .` copied into the
  runner and API images.
- No new image. Vendored Three.js and the kit are the only new weight in the repo.
- Images are rebuilt once, at the end, and dangling layers pruned.

## Deliverables

- The case, calibrated, with the three calibration results recorded.
- The sandbox kind, the Play tab, and tests for both.
- ADRs for the web lane and the `web` sandbox kind; a guide; `docs/README.md` links.
- `make check` green.

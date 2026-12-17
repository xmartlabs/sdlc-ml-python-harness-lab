# ADR-0116: A 3D game case can be built for the browser

- **Status:** Accepted
- **Date:** 2026-12-16
- **Deciders:** Marcos Soto
- **Related:** [ADR-0057](0057-a-case-is-validated-before-it-can-measure-anything.md),
  [ADR-0067](0067-a-frontend-case-is-graded-in-a-real-browser.md),
  [ADR-0068](0068-a-case-can-start-from-its-own-files.md),
  [ADR-0073](0073-a-measurement-names-its-real-instrument-and-its-reach.md),
  [ADR-0078](0078-a-case-can-name-its-own-machine.md),
  [ADR-0079](0079-a-hard-case-is-paced-in-phases-and-cannot-read-its-grade.md),
  [ADR-0117](0117-a-browser-game-is-played-in-a-page-with-no-origin.md),
  [ADR-0118](0118-godot-is-graded-on-compatibility-and-forward-plus-is-for-stills-and-movies.md)
- **Analysis:** [realistic 3D cases and compute per lane](../plans/2026-12-16-realistic-3d-and-compute-lanes.md)

## Context

The Godot 3D cases (ADR-0078) produce games that look like a retro console and play
slowly. There are two separate causes:

1. **Speed.** Every pixel is drawn on the CPU (Mesa llvmpipe), in the grader and in
   the Play tab. Docker Desktop on Apple Silicon gives a container no GPU.
2. **Look.** The case imposes it. `check_renderer` requires the Compatibility
   renderer and `own_code` allows only text, PNG and SVG, so a model builds the whole
   city from generated boxes.

A GPU fixes only the first. The Godot cases are also fixed instruments: changing
their rules would break every comparison already made on them (ADR-0073).

Measured on 2026-12-16, headless Chromium in the shared runner image renders WebGL 1
and 2 on SwiftShader inside the hardened validation lane, with no network. It has no
WebGPU. Three.js r187 runs there as ES modules.

## Decision

1. **A second 3D lane, in the browser.** `opencity-web-v1` asks for the same game as
   `opencity3d-v1` (a city from OpenStreetMap data, on foot and by car, traffic, a
   minimap) built with Three.js. It uses the shared runner image; no image of its
   own. Category `game-web-3d`, so the Godot rules for `game-3d` do not apply to it.
2. **The same measurement, ported.** The grader keeps the Godot grader's 44 checks,
   their order, their thresholds, its run-seeded held-out map and its probes. For a
   given run id both graders build the same map. A check changes only where the
   engine forces it; the case README lists each change and why. A Playwright
   harvester replaces `harvest.gd` and writes the same answers.
3. **The materials are shared, not forbidden.** The starter ships Three.js r187 with
   its WebGL addons, and a kit of CC0 assets under 10 MB (cars, a person, trees,
   street furniture, five PBR texture sets, an HDR sky), each licence read at the
   source. Every model gets the same kit, so the case measures what each does with
   it, and there is no question of where an asset came from. `own_code` requires
   `vendor/`, `assets/kit/`, `tools/` and `data/` to be byte-identical to the starter.
4. **Looks are asked for and never scored in the pass rate.** The prompt asks for the
   look of a modern game. The harvest saves stills at full quality from run-seeded
   street points to `.lab-grade/captures/`, for a later judgement score (ADR-0078
   deferred it). Correctness comes first: `?quality=low` must stay correct and draw
   a frame in under 250 ms on the CPU renderer.
5. **Time is a fixed tick the grader drives.** `City.setManualStepping(true)` hands
   the ticks to `City.step`. Wall-clock time under software rendering never decides
   a check.
6. **A frame is a frame the game drew.** The harvester counts a frame only when
   the page has made a WebGL draw call since the last one, not when an
   animation-frame callback runs. A game may skip drawing on a slow frame to keep
   its API responsive; the stills then wait for a real frame, and `frame_time`
   cannot be passed by not drawing. The count comes from an init script the lab
   installs before the page runs, in a closure the page cannot reach; the
   renderer's own `info` counter belongs to the page, which could fake it.
8. **The answers are the run's own.** The harvest removes a `.lab-grade` link
   instead of following it, and every check rebuilds the run's held-out map and
   probes from its run id and refuses answers made for another. Planted answers
   fail; they are never "could not measure".
7. **The person plays it in their own browser,** on their GPU, through the `web`
   sandbox kind (ADR-0117).

## Consequences

- A person sees a browser game at full speed, on any machine with a browser. The
  Godot lane keeps its history and its use for worlds that are simulated rather than
  watched (ADR-0118).
- Calibration (ADR-0057), 2026-12-16: the starter alone scores 0/44; a weaker build
  with four planted defects scores 37/44 and fails exactly the seven checks those
  defects touch; the reference scores 44/44 on five run ids. The reference was
  written from the prompt and is kept in `data/reference/opencity-web-v1/`.
- A review found two ways to cheat, both fixed before any model ran: a
  `.lab-grade` link to planted answers, which the harvest crashed on and the checks
  then read (Decision 8), and a page-controlled frame counter (Decision 6). The
  three Godot graders had the first pattern too and got the same fix: the harvest
  removes a link, and a check fails on one. What they measure in an honest game
  does not change (`tests/harness_lab_app/test_grader_answer_folder.py`).
- The calibration found two problems, both fixed before any model ran: the
  harvester's frame counting (Decision 6), and an opening view the prompt did not
  mention, so a game could face away from the city and fail `city_visible` on some
  held-out maps. The prompt now says the opening view is measured.
- The repository carries 14 MB more: Three.js (4 MB) and the kit (9.9 MB). No image
  grows.
- Frame time is measured on SwiftShader. It is an observation, comparable between
  runs, and says nothing about a GPU (ADR-0073).
- The tamper guard covers the grader and the starter, so it passes only once both are
  committed, as for every case that ships its grader (ADR-0071).

## Alternatives considered

- **Lift the Godot rules instead.** Rejected: it changes a fixed instrument, and the
  Play tab would still render on the CPU.
- **WebGPU.** Rejected for now: the grader's Chromium has none, so a game that needs
  it could not be graded.
- **Let models download assets.** Rejected: the agent lane has network, and an asset
  of unknown origin cannot be credited to the model. A shared kit removes the
  question.
- **Grade looks with a vision model now.** Deferred: the stills are saved so a
  judgement score can be added later, outside the pass rate.

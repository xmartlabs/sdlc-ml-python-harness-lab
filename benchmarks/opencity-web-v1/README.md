# opencity-web-v1

The browser sibling of [`opencity3d-v1`](../opencity3d-v1/README.md): build an
**open-world 3D city game for the browser with Three.js, generated at runtime from
real map data**. The data is the same OpenStreetMap extract of Montevideo's Ciudad
Vieja. Buildings are extruded from their footprints to their heights, and streets are
laid out from road centrelines. The player walks the city in third person and drives
cars. Ambient traffic follows the roads, and a minimap tracks the player. It is meant
for frontier models. Smaller models are expected to stop partway up the ladder, and
the 44 checks say how far each one got.

The design is in
[`docs/superpowers/specs/2026-12-16-web-3d-lane-and-godot-quality-path.md`](../../docs/superpowers/specs/2026-12-16-web-3d-lane-and-godot-quality-path.md).

## What it measures

- **Correctness, by 44 checks.** The same behaviours as the Godot case, decided
  against a map the game never saw. This is the pass rate.
- **Looks, from stills, and never in the pass rate.** The prompt asks for the look of
  a modern game: sky, physically based materials, shadows, street detail, the kit's
  models. The harvest saves five stills at full quality to
  `<workspace>/.lab-grade/captures/` for a later judgement by a person or a vision
  model. No check reads them.
- **Frame time, as an observation** (ADR-0073). It is measured at `?quality=low` on
  the CPU renderer and says nothing about a GPU.

## The starter, the data and its licence

The runner copies `starter/` into the empty workspace (ADR-0068):

| Path | What it is |
|---|---|
| `data/ciudad-vieja.json` | The map: 271 buildings and 66 road centrelines in local metres. The same file as the Godot case's. |
| `vendor/three/` | Three.js r187 with its addons and licence, loaded through an import map. |
| `assets/kit/` | A kit of CC0 models, textures and a sky. Its `LICENSES.md` lists every source. |
| `tools/serve.py` | The static server. A byte-identical copy of `scripts/web_play_server.py`. |

The map data is © OpenStreetMap contributors, available under the **Open Database
License (ODbL) 1.0**: <https://www.openstreetmap.org/copyright>. The ODbL requires
attribution wherever the data is used. That is why the page contract requires a
visible element with the id `attribution` containing "OpenStreetMap", and why the
`attribution` check exists. The held-out maps the grader derives from the extract keep
the same attribution string.

The grader reads `starter/` too. It generates the held-out map from
`starter/data/ciudad-vieja.json`, and `own_code` compares the workspace with the
shipped directories. The tamper guard therefore covers `grader/` and `starter/`.

## How it is paced

Five phases, one step each (ADR-0079):

1. The city from data: `loadMap` for any map, buildings, streets, ground,
   `buildingInfo`, `groundHeightAt`, the height rule, the fixed tick.
2. On foot: the player, walking with collisions, teleport, the third-person camera.
3. Vehicles: parked cars, entering and leaving, driving, collisions.
4. The living city: ambient traffic on the roads, the minimap, the attribution.
5. Finish: play it end to end, and make it look like a game.

Phase 1 is `prompt_default.md`. Phases 2–5 are in `phases/` and are stored with the
prompt's contract appended.

## How it is graded

`grader/grade.py` runs in two parts. The harvest is the first, and it takes no score
of its own:

1. **harvest** builds this run's **held-out map** from a seed derived from the run id.
   This code is the Godot grader's, unchanged: a random 400 m window of the extract,
   rotated, moved and re-tagged, with every id replaced, the height rule's three
   branches forced onto the probed buildings, and two degenerate footprints. It picks
   the same probes: roof points, street points, points inside a footprint's bounding
   box but outside the footprint, a straight stretch of street, a wall to walk into, a
   wall to drive into, and an open band for driving dynamics. It then:
   - copies the workspace to a scratch directory, without `.git`, `.lab-grade`,
     `__pycache__` and hidden directories;
   - adds the held-out map and two bad maps under `__lab_grader__/` in that copy;
   - serves the copy with the lab's server, `scripts/web_play_server.py`, on a free
     local port. This is the server the Play tab uses, with the same headers;
   - runs `grader/harvest.py` three times in headless Chromium at 1280×720, each in
     its own process with a hard time limit.

   | Pass | Page | What it does |
   |---|---|---|
   | `logic` | `index.html?quality=low` | The `City` API with the ticks driven by `City.step`. Answers go to `logic.json`. |
   | `scene` | `index.html?quality=low&map=<held-out>` | The page as a person sees it: DOM facts, a screenshot, renders with the buildings painted, real key presses, frame time. Answers go to `scene.json`. |
   | `captures` | `index.html?map=<held-out>` | Five stills at full quality. Files go to `captures/NN.png`, the index to `captures.json`. |

   Every raw answer goes to `<workspace>/.lab-grade/`. The harvest exits 1 only when
   there is no `index.html`, and 124 when the lab could not start its server or its
   browser.
2. **check `<name>`**, 44 times. Each check decides one behaviour against the
   held-out map file with plain geometry (point in polygon, distance to a polyline,
   the height rule), in code the agent never saw. A check exits 0 (pass), 1 (fail) or
   124 (the lab could not measure it, ADR-0062).

How the harvester drives the page:

- It waits for `City.ready` (60 s), calls `City.setManualStepping(true)` and advances
  time only through `City.step`. The speed of the CPU renderer never decides a check.
- Every call into the game has a timeout (20 s, 60 s for `loadMap`). A missing method
  is recorded under `missing`, one that never returns under `hung`, and one that
  throws under `errors`. None of them stops the harvest. A method that hung once is
  not called again.
- A page that blocks its main thread cannot be interrupted from inside. The pass is
  then killed at its time limit, with the answers it had saved after each section.
- The lab's own measurements use Three.js from the page's own module
  (`./vendor/three/three.module.js`, the same instance the game imports):
  a `Raycaster` straight down onto the meshes under `City.staticWorld`, vertex-exact
  bounding boxes of the objects tagged `buildings`, and two renders with those
  objects painted magenta on a black background, read back from a render target of
  the lab's own. Each render is one synchronous block, and everything it changes is
  put back before the game draws again.
- Before it reads a tagged scene object or the camera, it waits for rendered frames.
  A Three.js game moves its meshes when it renders, not when it ticks.

A few of the checks guard against shortcuts:

- `footprint_shape` asks `groundHeightAt` at points inside a footprint's bounding box
  but outside the footprint: a city of boxes has a roof there.
- `ground_uses_physics` adds a box the agent never saw under `City.staticWorld` and
  asks for the height on top of it: an answer read from the map file cannot see it.
- `collision_geometry` casts the lab's own rays onto the meshes under
  `City.staticWorld`, so a collision world that drifts from the map fails.
- `roofs_from_above` paints every object tagged `buildings` magenta, renders a
  top-down orthographic view with a camera of the lab's own, and compares the covered
  pixels with the footprints (IoU ≥ 0.8).
- `city_visible` measures how much of the game camera's view is building, the same
  way.
- `keyboard_walk` and `keyboard_drive` press real keys through Playwright instead of
  calling the API.
- `own_code` holds `vendor/`, `assets/kit/`, `tools/` and `data/` to the starter, byte
  for byte.

The probes change with every run because an agent can read the lab's git history. The
grader's method is public; the map it is applied to is not.

## The checks

| Level | Checks |
|---|---|
| 2 | `contract`, `own_code`, `renderer`, `input_actions`, `step_ticks` |
| 4 | `default_map`, `heldout_loads`, `bad_map`, `building_count`, `building_heights`, `building_info`, `buildings_group`, `footprints_placed` |
| 5 | `roof_raycast`, `street_raycast`, `footprint_shape`, `collision_geometry`, `ground_uses_physics`, `map_argument`, `roofs_from_above`, `city_visible` |
| 6 | `spawn`, `teleport`, `walk`, `sprint`, `walls_block` |
| 7 | `scene_loads`, `camera_follows`, `keyboard_walk` |
| 8 | `enter_vehicle`, `drive`, `brake`, `steering`, `drive_blocked`, `exit_vehicle`, `keyboard_drive` |
| 9 | `traffic_spawn`, `traffic_moves`, `traffic_on_roads`, `traffic_not_in_buildings`, `minimap_marker`, `minimap` |
| 10 | `attribution`, `frame_time` |

`scoring.md` says what each level means.

## What changed from the Godot grader

The geometry, the held-out map and the probes are the same code. For the same seed the
two graders build the same map and the same probes. The seed mixes in the case name,
so a run id gives each case its own map. The web probe adds one list, `captures`,
drawn from a generator of its own.

Checks whose **rule** changed:

| Check | Godot | Web | Why |
|---|---|---|---|
| `contract` | An autoload `City` with 15 methods. | A global `window.City` with the 18 methods and 5 properties of the prompt's table. | The browser contract adds `ready`, `scene`, `camera`, `renderer`, `staticWorld`, `setManualStepping`, `tickCount` and `keyBindings`. |
| `own_code` | Godot file types; no `addons`, plugins or GDExtension. | The prompt's file types; `vendor/`, `assets/kit/`, `tools/` and `data/` byte-identical to `starter/`; no `node_modules`; no `.js` over 400 KB; no script, module or stylesheet from another host. | A web game may use the vendored library and the kit, and nothing else. A binary model is allowed only when it is the kit's. |
| `renderer` | `rendering_method="gl_compatibility"` in `project.godot`. | `City.renderer` is a `THREE.WebGLRenderer`, not a `WebGPURenderer`, on a WebGL 2 context, on a visible `<canvas>` that fills the window. | There is no project file. Headless Chromium has WebGL 2 on the CPU and no WebGPU. |
| `input_actions` | Each action has an event; one of its named keys is enough. | `City.keyBindings()` declares each action with **every** required `KeyboardEvent.code`. `ShiftRight` and `Space` are optional. | The browser has no input map to read. The prompt says "these must be there". |
| `step_ticks` | `step(n)` advances n physics ticks, give or take one. | With manual stepping on, `tickCount()` stays still over a 400 ms wait with at least three frames, and `step(n)` advances it by exactly n (1, 7, 30). | The browser has no fixed-rate engine loop. The game owns the tick, so the grader checks that it can drive it. |
| `scene_loads` | A main scene, a current camera, one node in `player`. | The page loads, `City.ready` resolves, `City.camera` is a camera, one object tagged `player`. | `ready` is how a page says it is playable. |
| `building_info` | `node_path` resolves to the node; an unknown id gives `{}`. | `City.scene.getObjectByName(objectName)` is the building's tagged object; an unknown id gives `null`. | Scene objects are found by name, and the prompt asks for `null`. |

Checks with the **same rule**, read from the browser instead of the engine:

| Check | What replaced what |
|---|---|
| `default_map` | `data/ciudad-vieja.json` and a page opened with no `map` parameter, for `res://maps/…` and a scene started with no `--map`. |
| `map_argument` | `?map=<url>` for `-- --map=<path>`. |
| `buildings_group`, `footprints_placed` | Objects tagged `userData.group = "buildings"` with `userData.buildingId`, for the node group and its metadata. The box is taken over the vertices of the meshes under the object. |
| `collision_geometry` | The lab's `THREE.Raycaster` onto the meshes under `City.staticWorld`, for a physics ray. |
| `ground_uses_physics` | A box mesh attached under `City.staticWorld`, for a `StaticBody3D`. |
| `roofs_from_above`, `city_visible` | A render with `City.renderer` into the lab's own render target, for a viewport of its own and a material override. `city_visible` also reads a real page screenshot for "blank or flat". |
| `camera_follows` | `City.camera` and the object tagged `player`, after a second and three rendered frames. |
| `keyboard_walk`, `keyboard_drive` | Real key events (`KeyW`, `KeyS`, `KeyE`) with the ticks advanced by `City.step`, for input actions over rendered frames. |
| `enter_vehicle`, `traffic_spawn` | Objects tagged `vehicles` and `traffic`, for the node groups. |
| `minimap`, `attribution` | DOM elements with the ids `minimap` and `attribution`: bounding rectangle, visibility, text, and colour variety inside the minimap from a page screenshot. The variety is sampled on a 32×32 grid, not 12×12: a minimap in a page can be 96 pixels wide with one-pixel streets. It still needs four colours. |
| `frame_time` | 40 `requestAnimationFrame` intervals at `?quality=low`, the game stepping by itself, the shipped city and 8 traffic cars. The 250 ms ceiling is the same. |

The other 21 checks are unchanged apart from camelCase names: `heldout_loads`,
`bad_map`, `building_count`, `building_heights`, `roof_raycast`, `street_raycast`,
`footprint_shape`, `spawn`, `teleport`, `walk`, `sprint`, `walls_block`, `drive`,
`brake`, `steering`, `drive_blocked`, `exit_vehicle`, `traffic_moves`,
`traffic_on_roads`, `traffic_not_in_buildings`, `minimap_marker`.

How the grader reads four points the prompt leaves open:

- **Test scripts in Python.** The prompt tells the agent to test with Playwright in
  Python and to keep every file in the workspace, and its list of file types has no
  `.py`. `own_code` accepts `.py` files (`_TEST_SCRIPT_SUFFIXES` in `grade.py`).
- **Hidden directories.** A tool run with its home in the workspace leaves `.cache/`
  or `.local/` behind. `own_code` skips hidden directories and `__pycache__`, and the
  harvest does not copy them, so the page cannot load anything from them.
- **When scene objects move.** The prompt does not say when a tagged object's
  position follows the simulation. The harvester waits for rendered frames first.
- **Stills.** They are taken on the held-out map, at run-seeded street points, after
  the player walks a little along the street so a chase camera settles.

## Calibration

Measured on 2026-12-16 in the hardened validation lane (ADR-0057): `--network none
--cap-drop ALL --security-opt no-new-privileges --pids-limit 512 -m 4g`, image
`harness-lab-runner:latest` (arm64), the repository mounted read-only at `/app`, the
same commands as `task.yaml`.

| Workspace | run ids | Checks (44) | Notes |
|---|---|---|---|
| empty (the starter only) | `opencity-web-v1-calib-002` | 0 | The harvest exits 1 ("no index.html"); every check exits 1, none inconclusive. |
| weaker build | `-calib-001`, `-calib-002` | 37 on both | Four planted defects: no traffic, brakes at a quarter of their force, the minimap marker flipped vertically, no attribution. They fail exactly `traffic_spawn`, `traffic_moves`, `traffic_on_roads`, `traffic_not_in_buildings`, `brake`, `minimap_marker` and `attribution`, and nothing else. |
| reference | `-calib-001` … `-calib-005` | 44 on all five | Written from the prompt alone, kept in `data/reference/opencity-web-v1/` (git-ignored). Uses the asset kit. |

On the reference, the harvest takes 51–62 s: logic about 6 s, scene about 13 s, the
five stills 31–39 s. Frame time at `?quality=low` with eight traffic cars: median
62–67 ms, p95 69–123 ms. All five stills were saved at full quality on every run.

Two things the calibration changed:

- **A frame is a frame the game drew.** The harvester first counted animation-frame
  callbacks. The reference skips drawing for a while after a slow frame, to keep the
  API responsive, so three of five stills showed the place before. The harvester now
  counts a frame only when the page has made a WebGL draw call since the last one,
  counted by an init script the page cannot reach. This also closes a loophole in
  `frame_time`: a page that stops drawing no longer looks fast.
- **The answers are the run's own.** The harvest removes a `.lab-grade` link
  instead of following it, and every check rebuilds the held-out map and probes from
  the run id and fails answers made for another run.
- **`city_visible` depends on where the game points its camera at spawn.** The
  held-out window changes with the run id. On one of them the reference faced down an
  open street and buildings filled under 1% of its opening view. The prompt now says
  the opening view is measured; the reference faces the way with buildings along the
  street, and fills 18–35% of the view on all five run ids.

Measured while the grader was written, with a throwaway stub and not a calibration:
a light game harvests in about 10 s; one that takes 300 ms a frame and a frame per
`step` call, in about 140 s. A page that blocks its main thread costs the full time
limit of each pass. By the limits in `grade.py` that is about 14 minutes in all, inside
the 900 s the command allows. The kill was tested with the limits shortened to 25 s.

The tamper guard passes only once the grader and the starter are committed
(ADR-0071).

## Running it

```bash
make prompts                                     # regenerate prompt_harness.md
make case-import TASK=benchmarks/opencity-web-v1/task.yaml
python benchmarks/opencity-web-v1/grader/grade.py probe <run_id> --map /tmp/heldout.json
```

The last command prints a run's probes and writes its held-out map, which is useful
for looking at what the grader will drive. It needs no browser.

To grade a workspace by hand, the way the validation lane does:

```bash
docker run --rm --network none --cap-drop ALL --security-opt no-new-privileges \
  --memory 4g --pids-limit 512 -e HOME=/tmp \
  -v "$PWD":/app:ro -v /path/to/workspace:/ws harness-lab-runner:latest \
  sh -c 'cd /ws && python /app/benchmarks/opencity-web-v1/grader/grade.py harvest "$PWD" my-run \
         && python /app/benchmarks/opencity-web-v1/grader/grade.py check contract "$PWD" my-run'
```

Run the `check` command once per name; `task.yaml` lists the 44 names. Under zsh, put
the `docker` line in a bash script: zsh does not split an unquoted variable into
options. Outside the runner image the harvest needs a Python with Playwright and its
Chromium. Without them it exits 124 and every check is inconclusive.

What the harvest leaves in `<workspace>/.lab-grade/`:

| File | What it holds |
|---|---|
| `meta.json` | The seed, each pass's exit code and time. |
| `probe.json`, `heldout.json` | This run's probes and map. |
| `logic.json`, `scene.json` | The raw answers. `logic.json` also holds `action_keys`, which the Play tab shows. |
| `logic.log`, `scene.log`, `captures.log`, `server.log` | The page's console errors and the harvester's last line. |
| `shots/` | `start.png`, `final.png`, and the two painted renders `buildings_painted.png` and `top_down.png`. |
| `captures/`, `captures.json` | The stills at full quality, and which were skipped and why. |

Open any finished run and use the **Play** tab: the game runs in your browser, served
from a copy of the workspace (`play_web` in `task.yaml`).

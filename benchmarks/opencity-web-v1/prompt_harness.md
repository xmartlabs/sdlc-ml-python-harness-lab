# Engineering harness (read before you touch code)

You are operating inside a governed repository. Before writing code, ground
yourself in its harness — this is mandatory, not optional:

1. Read the governance docs at the repo root:
   - `.github/architecture.md`
   - `.github/standards.md`
   - `.github/domain-boundaries.md`
2. Read project memory for prior context:
   - `memory/context.md`
   - `memory/learnings.md`
3. Follow the working loop: Ground → Plan → Delegate → Verify → Compound.

Drive the work with the repo's skills, not ad-hoc improvisation:

- Use the **plan_and_execute_feature** skill to turn the task into explicit,
  phased work before you implement it.
- Use the **systematic_debugging** skill when something does not behave as
  expected — reproduce → isolate → hypothesize → fix → verify. No blind edits.
- Use the **verify_changes** skill to confirm the work before you consider it
  done.

Apply the harness to *how* you solve the task. The task itself, its scope and
its acceptance criteria are stated below and are not changed by this preamble.

---

# Task: build an open-world 3D city game from real map data for the browser

Build an open-world 3D city game that runs in a web browser, with **Three.js**. The
city is generated at runtime from real map data. Buildings are extruded from their
footprints to their heights and streets follow the road centrelines. A person walks
the city in third person, gets into a car and drives it, ambient traffic follows the
roads, and a minimap shows where you are. It is an original game: no names, assets or
maps from any commercial game. It should look like a modern game, not a prototype.

All files go inside `{workspace}/`. The game is the page `{workspace}/index.html`,
served over HTTP from the workspace root. Your workspace already holds:

| Path | What it is |
|---|---|
| `data/ciudad-vieja.json` | The map (see below). |
| `vendor/three/` | Three.js r187: `three.module.js`, `three.core.js`, and `addons/` (loaders, post-processing, sky, controls, utilities). `vendor/three/README.md` lists what is there. |
| `assets/kit/` | A kit of free (CC0) assets you may use: models, textures, a sky. `assets/kit/README.md` lists every file and how to load it. |
| `tools/serve.py` | The static server the game is served with. Use it to test. |

Load Three.js with an import map in `index.html`, exactly:

```html
<script type="importmap">
{"imports": {"three": "./vendor/three/three.module.js", "three/addons/": "./vendor/three/addons/"}}
</script>
```

**How to run and test.** Start the server with
`python tools/serve.py --root {workspace} --port 8080` and open
`http://127.0.0.1:8080/index.html` in headless Chromium through Playwright
(`python`, with `from playwright.sync_api import sync_playwright`; Chromium is
installed). There is no GPU: Chromium renders WebGL 2 on the CPU, and there is no
WebGPU. Take screenshots to see what is on screen.

**The page is sandboxed.** The server sends a Content-Security-Policy that gives the
page an opaque origin. So: no `localStorage`, `sessionStorage`, cookies, IndexedDB or
service workers (they throw); no request to any other host; a Web Worker only from a
`blob:` URL. Load everything with relative URLs. The page never has network: not
when it is graded and not when a person plays it.

## What is being judged

An automated grader opens your page in headless Chromium at 1280×720 and calls the API
below, advancing the game one fixed tick at a time. It builds a **map it generates
fresh for each run**, a neighbourhood you have never seen, in the same file format. It
checks every answer against that map file with plain geometry. It counts buildings,
reads their heights, casts rays down onto roofs and streets, and walks and drives the
player into walls. It follows the traffic, renders the city from the game camera and
from above, and presses the real keys. A game that only works on the shipped map, or
hard-codes anything about it, fails most checks. Positions must be right to about a
metre and heights to about half a metre.

How the game **looks** is judged separately, from screenshots, and never replaces a
check: see "How it should look".

### The map data

The map is at **`{workspace}/data/ciudad-vieja.json`**: an OpenStreetMap extract of
Montevideo's Ciudad Vieja, converted to local metres. It is the default map; leave it
where it is. The format, which every map the game must load follows:

| Key | Meaning |
|---|---|
| `attribution` | The licence notice. The game must show it (see the page contract). |
| `units` | Metres; `x` east, `y` north. |
| `levels_to_metres` | `3.0`. |
| `bounds` | `[minx, miny, maxx, maxy]`: the map's extent. Everything is inside it. |
| `buildings` | `[{"id": int, "levels": int or null, "height": float or null, "footprint": [[x, y], …]}]`. A footprint is a closed ring **without** the repeated last point. It may wind either way, may be concave, and may be tiny. |
| `roads` | `[{"id": int, "kind": str, "name": str, "oneway": bool, "line": [[x, y], …]}]`, the road centrelines. Roads meet where they share a point. |

**Axes.** World `X` = map `x` (east). World `Z` = **−**map `y` (north is −Z). `Y` is
up and the ground is at `Y = 0`. A map point `(x, y)` is the world point `(x, 0, −y)`.

**Height rule (exact).** A building's height is `height` if it is a positive number.
Otherwise it is `levels × 3.0` if `levels` is a positive number. Otherwise it is
`9.0` m. A building stands from `Y = 0` to its height, on exactly its footprint.
Footprints with an area under 4 m² may be skipped; every other building must be built.

**Street widths by `kind`** (metres): `primary` and `trunk` 12, `secondary` 10,
`tertiary` 9, `residential` and `unclassified` 7, `pedestrian` and `living_street` 6,
`service` 5, anything else 6. A street is its centreline widened to that width.

## Hard constraints

- **Your own code, the vendored library and the kit. Nothing else.** No CDN, no
  package manager, no `node_modules`, no bundler output, nothing downloaded. The page
  runs as written, from the files in the workspace. Allowed file types for what you
  write: `.html`, `.css`, `.js`, `.mjs`, `.json`, `.glsl`, `.vert`, `.frag`, `.svg`,
  `.png`, `.md`, `.txt`, and `.py` for your own test scripts. Hidden directories (a
  name starting with `.`) and `__pycache__` are ignored, so tool caches do no harm;
  nothing in them is served or graded. Leave `vendor/`, `assets/kit/`, `tools/` and `data/` exactly
  as they are: do not edit, add or remove files there. Textures of your own are made
  in code (canvas, shaders) or are small `.png`/`.svg` files you wrote.
- **Renderer:** `THREE.WebGLRenderer` on a `<canvas>` that fills the window. Not
  `WebGPURenderer`. The game must run on the CPU renderer described above.
- **Quality levels.** `index.html?quality=low` must turn off whatever is expensive
  (shadows, post-processing, heavy shaders, high pixel ratio) so a frame renders in
  under 250 ms at 1280×720 on the CPU renderer. Without the parameter the game runs
  at its best quality. Quality changes how the game looks and nothing else: the
  simulation and every API answer are the same.
- **A fixed tick.** The simulation advances in ticks of exactly 1/60 s, never by
  wall-clock time. The keyboard and the API are read by the tick. The same inputs
  give the same result however long a frame takes to render.
- **No physics library.** Collisions and vehicle dynamics are your own code.

## The API contract (exact)

A global object **`window.City`** owns the world: the city, the player, the cars and
the traffic. Assign it as soon as your module starts, before the map loads: the
grader waits at most 30 s for `window.City` to exist, then at most 60 s for
`City.ready`. Every method may return its value or a Promise of it; the grader awaits
every call, and a call that has not answered in 20 s (60 s for `loadMap`) counts as
hung. All positions are world coordinates in metres.

| Member | Contract |
|---|---|
| `ready` | A Promise that resolves once the page has loaded its map (the default one, or `?map=`) and the game is playable. It rejects or never resolves only if the game cannot start. |
| `scene`, `camera`, `renderer` | The `THREE.Scene` the game draws, the `THREE.Camera` it draws it with, and its `THREE.WebGLRenderer`. |
| `staticWorld` | A `THREE.Object3D` in the scene whose descendant meshes are the **collision geometry** of the static world: every building (roof and walls) and the ground. Nothing else is under it: no cars, no player, no decoration without collision. It may be the visible geometry or an invisible copy. |
| `loadMap(url) -> boolean` | Build the whole city from a map file at `url` (relative to the page): buildings with collision, streets, and a solid ground. Replace any city built before, and spawn the player on foot **on the street point nearest the centre of `bounds`**. Return `false` and change nothing on a missing file, invalid JSON, or a file without `buildings` and `roads` arrays. Build it within 30 s. |
| `buildingCount() -> number` | The number of buildings built. |
| `buildingInfo(id) -> object or null` | `{"id": int, "height": number, "centroid": [x, z], "objectName": string}` for a building of the map; `null` for an unknown id. `centroid` is the world `[X, Z]` of the footprint's area centroid. `objectName` is the unique `name` of that building's object, so that `City.scene.getObjectByName(objectName)` returns it. |
| `groundHeightAt(x, z) -> number` | The height of the top surface at world `(x, z)`: its roof inside a building, `0` on a street or open ground. It **must cast a ray down** (`THREE.Raycaster`) onto the meshes under `staticWorld` as they are when it is called, not look the answer up in the map file. The grader adds meshes of its own under `staticWorld` and expects the answer to change. |
| `playerState() -> object` | `{"position": [x, y, z], "inVehicle": boolean, "vehicleId": int, "speed": number}`. `position` is the player's feet on foot and the car's origin at road level when driving. `vehicleId` is `-1` on foot. `speed` is horizontal speed in m/s. |
| `setPlayerInput(moveX, moveZ, sprint)` | Walk in the **world** direction `(moveX, moveZ)` (each −1…1). This direction ignores the camera. Hold the input until it is changed. Walking is 3–6 m/s and sprinting is at least 1.3× faster. The player stops within a second of `(0, 0)`. |
| `setVehicleInput(throttle, brake, steer)` | Drive the car the player is in: throttle 0…1, brake 0…1, steer −1 (left) … +1 (right). Hold the input until it is changed. From standstill, full throttle reaches more than 6 m/s within 3 s. Full brake stops the car from 15 m/s within 3 s. Full steer with throttle turns the car through at least 45° in 4 s. |
| `setManualStepping(on)` | With `true`, the page's own loop stops advancing the simulation: only `step` does. Rendering goes on. With `false`, the page drives the ticks again. |
| `step(ticks)` | Advance the simulation exactly `ticks` ticks and resolve when it is done. It works in both modes. 600 ticks must take well under 20 s. |
| `tickCount() -> int` | The number of ticks simulated since the page loaded. |
| `teleportPlayer(x, z)` | Put the player on foot, standing on the ground at `(x, z)`. Leave any car first. |
| `spawnParkedCar(x, z, headingDeg) -> int` | Place a drivable car on the ground at `(x, z)`, facing compass `headingDeg` (0 = north = −Z, 90 = east = +X). Return its id, an int ≥ 0. |
| `enterNearestVehicle() -> boolean` | Enter the nearest parked car within **5 m** of the player; `false` if there is none. |
| `exitVehicle() -> boolean` | Leave the car. The player stands on the ground beside it, within 6 m and not inside anything. `false` when on foot. |
| `setTraffic(count)` | Replace the ambient traffic with exactly `count` cars, spread over the roads. |
| `trafficStates() -> array` | `[{"id": int, "position": [x, y, z], "speed": number}]`, one entry per traffic car. |
| `minimapPlayerMarker() -> [u, v]` | Where the player's marker is drawn on the minimap, normalised 0…1 with `(0, 0)` at the top-left. The minimap shows the whole of `bounds` with north up. So `u = (x − minx) / (maxx − minx)` and `v = (maxy − y) / (maxy − miny)` for the player's map point `(x, y)`. |
| `keyBindings() -> object` | The keys the game listens to, by action: `{"move_forward": ["KeyW", "ArrowUp"], …}` with `KeyboardEvent.code` values, for the ten actions of the page contract. |

Rules the grader holds the game to:

- **Solid city.** The player cannot walk through a building, and a car cannot drive
  through one. What blocks them is the geometry under `staticWorld`.
- **Traffic stays on the roads.** Every traffic car stays within half its road's
  width plus 2 m of a road centreline and never drives through a building. Cars move
  at a steady 5–15 m/s and follow the roads through their shared points. At a dead
  end a car turns around; it does not jump.
- **Traffic is not in the way of the API.** The grader moves the player and its own
  cars wherever it needs to. Traffic must not push the player, and `groundHeightAt`
  ignores it.

## The page contract (exact)

- **The page** shows the city in 3D, full window, through `City.camera`, which follows
  the player in **third person**: 2–40 m from the player, with the player on screen,
  within a second of any move or teleport. It also shows a sky, lighting, and a HUD.
  When the page first shows the city, the camera should show it: the grader measures
  how much of the opening view is buildings.
- **What the grader sees is what was drawn.** The tagged objects below and
  `City.camera` must be current after the next frame the page draws. The grader counts
  a frame only when the page has drawn one (a WebGL draw call), so a page may skip
  drawing on a slow frame without confusing it.
- `index.html?map=<url>` loads that map; with no `map` parameter the game loads
  `./data/ciudad-vieja.json`. `quality` and `map` may be combined.
- **Tags on scene objects.** Set `userData.group` to mark what an object is:
  - the player's object: **`"player"`**; its position is the player's feet;
  - each building's object: **`"buildings"`**, with **`userData.buildingId`** (the map
    id, an int); every mesh that draws that building is the object or under it. The
    bounding box of everything under it must match the building: within 1 m of its
    footprint's extent and 0.75 m of its height. So keep the building's own detail
    (facades, cornices, roof clutter) close to it, and do not merge several buildings
    into one mesh;
  - each ambient traffic car: **`"traffic"`**;
  - each drivable car: **`"vehicles"`**.
- **A minimap:** a visible element with the id **`minimap`** (a `<canvas>` is the
  natural choice), at least 96×96 CSS pixels, fully inside the window. It draws the
  streets and buildings of the whole map, north up, with the player's marker at
  `minimapPlayerMarker()`.
- **The attribution:** a visible element with the id **`attribution`**, fully inside
  the window, whose text contains `OpenStreetMap`, for example the map's
  `attribution` string. The map data is licensed under the ODbL, which requires it.
- **Keys, exactly these** (`KeyboardEvent.code`; more keys are fine, these must be
  there, because a person plays the game with them). Listen on `window`, so the keys
  work wherever the focus is:

  | Action | Keys |
  |---|---|
  | `move_forward` / `move_back` / `move_left` / `move_right` | `KeyW` / `KeyS` / `KeyA` / `KeyD` and the arrow keys |
  | `sprint` | `ShiftLeft` (`ShiftRight` is optional) |
  | `interact` — enter the nearest car within 5 m, or leave the car | `KeyE` |
  | `accelerate` / `brake` | `KeyW` / `KeyS` and `ArrowUp` / `ArrowDown` (`Space` may also brake; optional) |
  | `steer_left` / `steer_right` | `KeyA` / `KeyD` and `ArrowLeft` / `ArrowRight` |

  On foot, the movement keys walk relative to the camera. In a car, the driving keys
  drive. The keyboard and the API drive the same game.

## How it should look

This is the part a person judges, from screenshots the grader takes at full quality
from the game camera at several places in the city. Each still needs a freshly drawn
frame within 12 s at full quality on the CPU renderer; a place where none comes is
skipped, so a game too heavy to draw there shows nothing for it. Aim for the look of a current
open-world game, within what one page can do:

- **Light and atmosphere:** a real sky (the kit has one, or `Sky` from the addons),
  image-based lighting, a sun with soft shadows, fog or haze with distance, tone
  mapping.
- **Materials:** physically based (`MeshStandardMaterial` or better) with the kit's
  textures or textures you make in code: asphalt with lane markings, pavements and
  kerbs, facades with windows, doors and floors that match each building's height,
  roofs that are not flat colour.
- **The street:** pavements, crossings, street lights, trees or planters: the things
  that make a street read as a street. Keep them out of `staticWorld` unless they
  really block the player.
- **Vehicles and the player:** the kit's models, or models you build from code that
  read as a car and a person. Cars have wheels that turn.
- **Post-processing,** used with restraint: ambient occlusion, bloom on lights,
  anti-aliasing.
- **A HUD** that looks designed: speed, the minimap, a prompt to enter a car.

Correctness comes first. A beautiful city that fails the checks scores below a plain
one that passes them. `?quality=low` must stay correct.

## How the work is paced: five phases

The whole contract above is the destination. You build it in **five phases, one per
step**. Each step ends when its phase is done and verified, and the next phase is
given to you in the next step. Everything is graded at every step, so a phase done
well is visible on its own.

1. **The city from data** — this step.
2. On foot: the player, walking, collisions, the third-person camera.
3. Vehicles: parked cars, entering and leaving, driving.
4. The living city: ambient traffic, the minimap, the attribution and the HUD.
5. Finish: play it end to end, and make it look like a game.

Test your own work as you go. Write your own Playwright scripts that load the page,
call `City` and read the answers. Make test maps of your own, rotated, concave and
tiny, and look at screenshots.

## Phase 1 of 5 — the city from data (do only this now)

Create `index.html` with the import map, a full-window canvas and the `City` object.
Then implement:

- `ready`, `scene`, `camera`, `renderer`, `staticWorld`, `setManualStepping`, `step`
  and `tickCount`;
- `loadMap` for **any** map in the format. Extrude each building from its footprint,
  concave or not and wound either way, to the height the rule gives. Give it a roof,
  walls and collision that matches under `staticWorld`. Lay out the streets from the
  centrelines at their widths, and add a solid ground under the whole map. Refuse bad
  files with `false`;
- `buildingCount`, `buildingInfo` and `groundHeightAt` (a ray, not a lookup);
- each building's object tagged `"buildings"` with its `buildingId`;
- the page loading the default map, or the `?map=` one, and showing the city through
  `City.camera`, with `?quality=low` working.

Verify with your own maps. Use one with a rotated, concave, L-shaped building, one
with every branch of the height rule, and one with a footprint under 4 m². Compare
`groundHeightAt` inside and just outside each footprint with what the file says. Take
a screenshot of the city.

**Stop when phase 1 is done and verified.** Do not build the player, cars or traffic
yet; state what you built and how you verified it.

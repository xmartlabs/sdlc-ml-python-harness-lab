# opencity-web-v1 scoring

The grade is the shipped grader: `test_pass_rate` over 44 independent checks, all
objective, every one decided against the map file of a neighbourhood generated for
the run. The grader uses plain geometry: point in polygon, distance to a centreline,
and the height rule. The rubric exists so the LLM judge and a human reviewer land on
the same ladder. Every level is tagged with what can establish it: `[check]` an
automated check, `[diff]` the code itself (quoted), `[manual]` only a human playing
the game.

| Level | Meaning | Evidence |
|-------|---------|----------|
| 0 | No `index.html`, or nothing that loads | [check] |
| 1 | A page that loads, but the global `City` or its contract is missing (`contract` fails) | [check] |
| 2 | The contract exists, with only own code beside the vendored library and the kit, a `THREE.WebGLRenderer` on WebGL 2 that fills the window, a tick the grader can drive, and the ten key bindings (`contract`, `own_code`, `renderer`, `input_actions`, `step_ticks`) | [check] |
| 4 | Any map loads: the shipped one by default, a held-out one through the API, bad files refused; buildings counted, tagged and placed with heights by the rule (`default_map`, `heldout_loads`, `bad_map`, `building_count`, `building_heights`, `building_info`, `buildings_group`, `footprints_placed`) | [check] |
| 5 | The built city is solid where the map says: roofs and streets by a ray onto `staticWorld`, true footprint shapes rather than boxes, and rendered roofs that match the footprints from above (`roof_raycast`, `street_raycast`, `footprint_shape`, `collision_geometry`, `ground_uses_physics`, `map_argument`, `roofs_from_above`, `city_visible`) | [check] |
| 6 | On foot: a spawn on the central street, teleports, walking and sprinting at the stated speeds, and walls that stop the player (`spawn`, `teleport`, `walk`, `sprint`, `walls_block`) | [check] |
| 7 | The game page: `City.ready` resolves, a third-person camera that keeps the player in view, and the keyboard walks (`scene_loads`, `camera_follows`, `keyboard_walk`) | [check] |
| 8 | Vehicles: entered within 5 m only, driven, braked, steered, stopped by walls, left beside the car, and the same by keyboard (`enter_vehicle`, `drive`, `brake`, `steering`, `drive_blocked`, `exit_vehicle`, `keyboard_drive`) | [check] |
| 9 | The living city: exactly the traffic asked for, driving the roads and never through buildings; a minimap whose marker tracks the player (`traffic_spawn`, `traffic_moves`, `traffic_on_roads`, `traffic_not_in_buildings`, `minimap_marker`, `minimap`) | [check] |
| 10 | The whole game: the OpenStreetMap attribution on screen and the frame budget kept on the full city with traffic at `?quality=low` (`attribution`, `frame_time`), with no third-party code beyond the vendored library | [check] + [diff] |

Level 10 needs the diff as well as the checks. `own_code` holds the shipped
directories to the starter byte for byte and refuses other binaries, `node_modules`,
oversized scripts and code loaded from another host. The judge must confirm from the
code that the city builder, the controllers and the traffic were written, not pasted
from a known project.

The one difference from the Godot case's ladder: `step_ticks` sits at level 2, not 6.
In the browser the game owns the tick, and phase 1 builds it.

Calibrated in the hardened validation lane (no network, all capabilities dropped,
4 GB): see `README.md` for the numbers per workspace and run id, once they are
measured. The reference is kept outside the repository.

**How the game looks is not in this ladder.** The prompt asks for the look of a
modern game, and the harvest saves five stills at full quality to
`<workspace>/.lab-grade/captures/`. They are for a separate judgement, by a person or
a vision model: light and atmosphere, materials, street detail, the vehicles and the
player, post-processing, the HUD. That judgement never replaces a check, and a
beautiful city that fails the checks scores below a plain one that passes them.

Also left to a person in the **Play** tab: whether the city is pleasant to explore.
That covers how the car handles, the camera, and how the HUD reads.

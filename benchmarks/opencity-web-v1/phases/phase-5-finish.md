## Phase 5 of 5 — finish: play it end to end, and make it look like a game

Everything is in the workspace. This phase is about the whole, and about how it looks.

- Re-read the full contract in the task and check every item against what you built:
  the API members, the tags on scene objects, the `minimap` and `attribution`
  elements, the keys and `keyBindings()`, the renderer, `?map=`, `?quality=low`, the
  fixed tick, and the constraints on your own code and on the shipped directories.
- Load maps you have not tried yet: rotate the shipped one, cut a piece out of it,
  re-tag its heights. Confirm the city, the player, the cars and the traffic all
  still work. Nothing may depend on the shipped map.
- Play it with the real keys: walk, enter a car, drive across the city, crash into a
  wall, get out, follow the traffic, watch the minimap. Fix whatever breaks.
- **Make it look like a game**, as "How it should look" in the task describes: a sky,
  image-based lighting and a sun with soft shadows, haze, tone mapping; physically
  based materials with the kit's textures or your own; facades with windows and
  doors, roofs that are not flat colour; streets with lane markings, pavements,
  crossings, lights and trees; the kit's models for the cars and the person;
  post-processing with restraint; a HUD that looks designed. Take screenshots at
  full quality (no `quality` parameter) from the game camera at several street
  points, look at them, and improve what reads as a prototype.
- Keep it correct while you do. Decoration stays out of `staticWorld` unless it
  really blocks the player. Each building's meshes stay under its own tagged object,
  on its footprint and at its height. `?quality=low` must turn the expensive parts
  off and still render a frame in under 250 ms on the CPU renderer, with the whole
  shipped city and traffic on screen. Run your own checks again after the visual
  work.
- Remove any scratch files your own tests no longer need, and anything that is not
  one of the allowed file types.

State what you checked, what you fixed, what you did for the looks, and anything
still not working.

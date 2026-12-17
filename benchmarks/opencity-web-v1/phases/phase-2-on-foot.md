## Phase 2 of 5 — on foot

The city from phase 1 is in the workspace. Read it before you change it, and keep its
behaviour: any map still loads exactly as the contract states.

Add a person who walks the city, exactly as the contract in the task states:

- the player, a scene object tagged `userData.group = "player"`, spawned on foot by
  `loadMap` **on the street point nearest the centre of the map's `bounds`**;
- `playerState`, `setPlayerInput` (a world direction; walking 3–6 m/s, sprinting at
  least 1.3× faster, stopping within a second of `(0, 0)`) and `teleportPlayer`, all
  advanced by the fixed tick: `step(ticks)` moves the player exactly that many ticks;
- collisions: the player stands on the ground and on nothing else, and **cannot walk
  through a building**, whatever its shape. What blocks them is the geometry under
  `staticWorld`;
- on the page, `City.camera` follows the player in third person, 2–40 m from them,
  with the player on screen, also right after a teleport;
- the movement keys (`move_forward`, `move_back`, `move_left`, `move_right`, `sprint`,
  with the `KeyboardEvent.code` values of the contract) walk the player relative to
  the camera. Listen on `window`, read the keys in the tick, and declare them in
  `keyBindings()`.

Verify with Playwright at `?quality=low`, with `setManualStepping(true)` and `step`.
Walk along a street and measure the distance. Walk straight at a wall of a concave
building and confirm the player never ends inside its footprint. Teleport to several
places and check `playerState`. Then hold the real keys (`page.keyboard.down`), step,
and look at a screenshot of the camera.

**Stop when phase 2 is done and verified.** Do not build cars or traffic yet.

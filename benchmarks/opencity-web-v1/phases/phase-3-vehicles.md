## Phase 3 of 5 — vehicles

The city and the player from phases 1–2 are in the workspace. Read them before you
change them, and keep their behaviour.

Add cars the player can drive, exactly as the contract in the task states:

- `spawnParkedCar(x, z, headingDeg)` places a drivable car, a scene object tagged
  `userData.group = "vehicles"`, on the ground, facing that compass heading
  (0 = north = −Z, 90 = east = +X);
- `enterNearestVehicle` enters the nearest car within 5 m (and refuses when there is
  none); `exitVehicle` puts the player back on foot beside the car;
- while driving, `playerState` reports the car (`inVehicle`, `vehicleId`, position,
  speed);
- `setVehicleInput(throttle, brake, steer)`: from standstill, full throttle passes
  6 m/s within 3 s; full brake stops the car from 15 m/s within 3 s; steer +1 turns
  right (clockwise seen from above), at least 45° in 4 s with throttle;
- a car **cannot drive through a building**;
- the keyboard: `interact` enters and leaves, `accelerate`, `brake`, `steer_left` and
  `steer_right` drive, and the camera follows the car. `keyBindings()` now declares
  all ten actions with the keys of the contract.

Verify with Playwright at `?quality=low`, stepping by hand. Drive in a straight line
and measure the speed and the distance, brake to a stop, and turn in a circle. Then
drive straight into a building wall and confirm the car never ends inside the
footprint. Do the same with the real keys, and look at a screenshot.

**Stop when phase 3 is done and verified.** Do not build traffic or the minimap yet.

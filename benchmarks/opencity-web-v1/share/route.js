/*
 * The film of a Ciudad Vieja game (ADR-0124): two streets as pictures, then
 * eight seconds on foot and by car. It uses only the City API the prompt asks
 * for, on the shipped map, so every run is filmed at the same spots with the
 * same steps.
 */
harnessLabShare(async (film) => {
  const WALK = 50;
  const DRIVE = 190;
  film.frames = WALK + DRIVE;

  const map = await (await fetch("data/ciudad-vieja.json")).json();
  await City.ready;
  await City.setManualStepping(true);
  await City.setTraffic(12);
  await City.step(60);

  // The nth longest straight stretch of a street, in world axes (z = -north).
  const stretch = (name, nth) => {
    const parts = map.roads
      .filter((road) => road.name === name)
      .flatMap((road) => road.line.slice(1).map((end, i) => [road.line[i], end]))
      .map(([a, b]) => ({ a, b, length: Math.hypot(b[0] - a[0], b[1] - a[1]) }))
      .sort((x, y) => y.length - x.length);
    const { a, b, length } = parts[nth];
    return { from: [a[0], -a[1]], along: [(b[0] - a[0]) / length, -(b[1] - a[1]) / length], length };
  };

  // Stand on the street looking along it, with a parked car ahead if asked.
  const stand = async (name, nth, at, car) => {
    const { from, along, length } = stretch(name, nth);
    const [x, z] = from.map((value, axis) => value + along[axis] * length * at);
    await City.teleportPlayer(x, z);
    if (car) {
      const heading = ((Math.atan2(along[0], -along[1]) * 180) / Math.PI + 360) % 360;
      await City.spawnParkedCar(x + along[0] * 9, z + along[1] * 9, heading);
    }
    // A few steps forward turn the player and bring the camera behind it.
    await City.setPlayerInput(along[0], along[1], false);
    await City.step(60);
    await City.setPlayerInput(0, 0, false);
    await City.step(20);
    return along;
  };

  const roll = async (count) => {
    for (let i = 0; i < count; i += 1) {
      await City.step(2);
      await film.frame();
    }
  };

  await stand("Treinta y Tres", 1, 0.2, true);
  await film.still({ en: "Treinta y Tres street", es: "Calle Treinta y Tres" });
  await stand("Misiones", 0, 0.12, false);
  await film.still({ en: "Misiones street", es: "Calle Misiones" });

  const along = await stand("Treinta y Tres", 1, 0.06, true);
  await City.setPlayerInput(along[0], along[1], false);
  await roll(WALK);
  if (await City.enterNearestVehicle()) {
    await City.setPlayerInput(0, 0, false);
    await City.step(10);
    await City.setVehicleInput(0.75, 0, 0);
  }
  // With no car within reach the player goes on walking: still the same route.
  await roll(DRIVE);
});

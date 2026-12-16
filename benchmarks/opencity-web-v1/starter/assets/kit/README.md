# Asset kit

Free (CC0, public domain) models, textures and a sky for the city. Every file here
loads with the vendored Three.js and nothing else: no Draco, meshopt or KTX2, no
network. Sources and licences are in `LICENSES.md`; `kit.json` lists every file with
its size and SHA-256.

**Use the files as they are.** Do not edit, re-encode, rename, add or remove anything
in `assets/kit/`. Scale, rotate, recolour and clone the loaded objects in your code.

Paths below are relative to the page (`index.html` at the workspace root).

## Models (`assets/kit/models/`)

All models are glTF binary (`.glb`), self-contained, **Y up**, right-handed.

### Cars and street furniture (KayKit City Builder Bits)

These fifteen share one small scale: **multiply by 4.5 to get metres**
(`object.scale.setScalar(4.5)`). The "at ×4.5" column is the size in metres after that
scale, as width (X) × height (Y) × length (Z). Each uses one `MeshStandardMaterial`
with a shared 1024×1024 colour atlas embedded in the file (roughness 0.4, metalness 0).

| File | What it is | Native size X × Y × Z | At ×4.5 (m) |
|---|---|---|---|
| `car-sedan.glb` | Sedan (blue) | 0.419 × 0.369 × 0.938 | 1.88 × 1.66 × 4.22 |
| `car-hatchback.glb` | Hatchback (red) | 0.419 × 0.369 × 0.806 | 1.88 × 1.66 × 3.63 |
| `car-stationwagon.glb` | Station wagon (green) | 0.419 × 0.369 × 0.938 | 1.88 × 1.66 × 4.22 |
| `car-taxi.glb` | Taxi (yellow) with roof sign | 0.419 × 0.434 × 0.938 | 1.88 × 1.95 × 4.22 |
| `car-police.glb` | Police car (black and white) with light bar | 0.419 × 0.413 × 0.938 | 1.88 × 1.86 × 4.22 |
| `streetlight.glb` | Street light, one arm | 0.269 × 0.960 × 0.069 | 1.21 × 4.32 × 0.31 |
| `traffic-light-a.glb` | Traffic light, short post | 0.174 × 0.729 × 0.151 | 0.78 × 3.28 × 0.68 |
| `traffic-light-b.glb` | Street light with a traffic light on its post | 0.279 × 0.960 × 0.151 | 1.26 × 4.32 × 0.68 |
| `traffic-light-c.glb` | Traffic light on a long arm over the road | 0.798 × 0.969 × 0.272 | 3.59 × 4.36 × 1.22 |
| `bench.glb` | Bench | 0.400 × 0.100 × 0.150 | 1.80 × 0.45 × 0.68 |
| `fire-hydrant.glb` | Fire hydrant | 0.135 × 0.225 × 0.131 | 0.61 × 1.01 × 0.59 |
| `dumpster.glb` | Dumpster | 0.566 × 0.317 × 0.353 | 2.55 × 1.43 × 1.59 |
| `trash-a.glb` | Small pile of rubbish on the ground | 0.127 × 0.052 × 0.133 | 0.57 × 0.23 × 0.60 |
| `trash-b.glb` | Smaller piece of rubbish on the ground | 0.068 × 0.040 × 0.071 | 0.31 × 0.18 × 0.32 |
| `bush.glb` | Planter: a cone-shaped shrub in a terracotta pot | 0.189 × 0.381 × 0.199 | 0.85 × 1.71 × 0.90 |

**Cars.**

- **Front is +Z.** Left is +X, right is −X. To face compass heading `h` degrees
  (0 = north = −Z, 90 = east = +X): `car.rotation.y = Math.PI - h * Math.PI / 180`.
- **Origin:** centred in X and Z between the axles, **0.061 native units above the
  ground** (the tyres reach down to `y = −0.061`). At scale 4.5 put the car at
  `y = 0.275` for the tyres to touch `y = 0`, or wrap it in a `THREE.Group` and offset
  the model inside it.
- **Scene graph:** `gltf.scene` → one root mesh named after the car (`car_sedan`,
  `car_hatchback`, `car_stationwagon`, `car_taxi`, `car_police`: the body) with four
  child meshes, the wheels:
  `<root>_wheel_front_left`, `<root>_wheel_front_right`, `<root>_wheel_rear_left`,
  `<root>_wheel_rear_right` (for example `car_sedan_wheel_front_left`).
- **Wheels:** each wheel's origin is its own centre, so it spins in place. Native
  diameter 0.145 (0.65 m at ×4.5), width 0.061. Axle height `y = 0.011`, track
  `x = ±0.176`, front axle `z = +0.245`, rear axle `z = −0.256` (native units, relative
  to the car). **Roll:** `wheel.rotation.x += distance / radius` (radius 0.326 m at
  ×4.5); a positive angle rolls the car forward. **Steer:** set
  `wheel.rotation.order = 'YXZ'` and turn `wheel.rotation.y` on the two front wheels;
  a positive angle points the wheel to the car's left.
- The body colour comes from the atlas. To recolour a car, clone the material and set
  `material.color` (it multiplies the atlas), per car.

**Street furniture.** Origins are at ground level (`y = 0` is the base), on the post
or the centre of the object. The street light's arm and the traffic lights' arms
reach towards **−X** from the post; the traffic-light lamps face **+Z**. The lamp
heads are plain geometry: add your own `PointLight`/`SpotLight` or emissive material
if you want them to glow.

### Person (`person.glb`)

A low-poly man in a T-shirt and jeans, rigged and animated (Quaternius). **Already in
metres: scale 1.** 1.82 m tall, about 0.6 m wide. **Origin at the feet**, centred.
**Faces +Z** (same convention as the cars: `person.rotation.y = Math.PI - h * Math.PI / 180`
for compass heading `h`).

- Ten skinned meshes on one skeleton (62 bones), flat-colour `MeshStandardMaterial`s
  named `LightBrown` (the shirt, grey-beige), `LightBlue` (the jeans, dark blue-grey),
  `Red_Dark` and `White` (shoes and soles), `Skin`, `Skin_Darker`, `Hair`, `Eyebrows`,
  `Eye`. No textures. 5,776 triangles. To dress people differently, clone a material
  and change its `color`.
- The materials come with metalness 0.4 and roughness 0.42, which looks glossy under
  a bright sky. Set `material.metalness = 0` and a roughness near 0.8 in code for
  cloth and skin. The same holds for the trees.
- An inner node (`CharacterArmature`) carries a scale of 100 and a −90° rotation.
  Leave the inner nodes alone: move, rotate and scale `gltf.scene` (or a parent group).
- **Animations** (`gltf.animations`, 24 clips). `Idle`, `Walk` and `Run` play in
  place: they do not move the root, your code moves the person. The ones a city needs: `CharacterArmature|Idle` (1.67 s), `CharacterArmature|Walk`
  (1.33 s), `CharacterArmature|Run` (0.79 s), `CharacterArmature|Interact` (1.25 s),
  `CharacterArmature|Wave` (1.67 s). The others: `Death`, `Gun_Shoot`, `HitRecieve`,
  `HitRecieve_2`, `Idle_Gun`, `Idle_Gun_Pointing`, `Idle_Gun_Shoot`, `Idle_Neutral`,
  `Idle_Sword`, `Kick_Left`, `Kick_Right`, `Punch_Left`, `Punch_Right`, `Roll`,
  `Run_Back`, `Run_Left`, `Run_Right`, `Run_Shoot`, `Sword_Slash` (same
  `CharacterArmature|` prefix).
- At `timeScale = 1` the feet match the ground at roughly 1.3 m/s for `Walk` and
  2.5 m/s for `Run` (measured from the foot tracks; approximate). Set
  `action.timeScale = speed / 1.3` so the feet do not slide.
- With no animation playing the model holds its rest pose; play `Idle` when standing.
- A plain `clone()` does not copy a skinned model correctly. For more than one person
  use `SkeletonUtils.clone` from `three/addons/utils/SkeletonUtils.js`, and one
  `AnimationMixer` per person.

### Trees (`tree-a.glb`, `tree-b.glb`)

Low-poly trees (Quaternius), flat colours, no textures, **in metres, origin at the base
of the trunk** (the foot of `tree-a` dips 4 cm below `y = 0`). Two materials each: the trunk (`Wood` / `Brown`) and the leaves (`Green`).
As with the person, an inner node carries a scale of 100 and a −90° rotation: scale
and place `gltf.scene`.

| File | What it is | Size X × Y × Z (m) at scale 1 | Triangles |
|---|---|---|---|
| `tree-a.glb` | Small tree with a flat, spreading crown | 1.89 × 2.48 × 2.77 | 2,888 |
| `tree-b.glb` | Taller tree with a rounded crown on a curved trunk | 3.73 × 5.57 × 2.26 | 1,810 |

`tree-a` is small as it is: scale it 1.5–2.5 for a street tree. Rotate clones about Y
and vary the scale a little so a row of trees does not look copied.

## Textures (`assets/kit/textures/<name>/`)

Five seamless PBR sets from Poly Haven, 1024×1024 JPEG, three maps each:

- `color.jpg`: base colour, **sRGB** (set `colorSpace = THREE.SRGBColorSpace`);
- `normal.jpg`: tangent-space normal map, OpenGL convention (+Y up), which is what
  Three.js expects. Linear data: leave `colorSpace` at its default;
- `roughness.jpg`: roughness, greyscale. Linear data. Use it as `roughnessMap` with
  `roughness: 1` and `metalness: 0`.

| Directory | What it is | One tile covers | Meant for |
|---|---|---|---|
| `textures/asphalt/` | Rough, worn asphalt, light brown-grey (sun-bleached) | 3.0 m × 3.0 m | Road surface |
| `textures/pavement/` | Rectangular concrete paving tiles with dark joints | 1.825 m × 1.825 m | Pavements (sidewalks), squares |
| `textures/brick/` | Red baked brick wall, light mortar | 2.5 m × 2.5 m | Facades |
| `textures/plaster/` | Smooth beige painted plaster | 3.0 m × 3.0 m | Facades (tint with `material.color` for variety) |
| `textures/concrete/` | Weathered cast concrete, grey-beige, faint formwork lines and bolt holes | 2.71 m × 2.71 m | Facades, roofs, kerbs, walls |

"One tile covers" is the real-world size of the photographed surface: repeat the
texture once per that many metres (`repeat = metres / tileSize`) and the grain has
the right scale. Average colours (sRGB): asphalt `rgb(151, 141, 128)`, pavement
`rgb(102, 97, 91)`, brick `rgb(97, 58, 29)`, plaster `rgb(158, 140, 120)`, concrete
`rgb(140, 133, 111)`. `material.color` multiplies the colour map, so tint in code:
for example `0x777777` on the asphalt gives a darker, fresher road, and a few tints
of the plaster give a street of differently painted houses.

The textures have no lane markings, windows or doors: draw those yourself (canvas
textures, decals, shaders, geometry).

## Sky (`assets/kit/sky/`)

| File | What it is |
|---|---|
| `sky/kloofendal-48d-partly-cloudy-puresky-1k.hdr` | Radiance HDR (RGBE), equirectangular, 1024×512. A midday sky, blue with scattered clouds and a high, strong sun. "Pure sky": there is no ground or landscape in it, the sky continues below the horizon. Use it for image-based lighting and as the background. |

**Where the sun is.** With the file used as `scene.background` or `scene.environment`
and no rotation, the sun is in the world direction **`(0.553, 0.743, 0.377)`** (unit
vector, from the scene towards the sun): 48° above the horizon, to the south-east
(compass bearing 124°, with north = −Z). Put the `DirectionalLight` that casts your
shadows along it so the shadows agree with the sky:
`sun.position.copy(target).addScaledVector(new THREE.Vector3(0.553, 0.743, 0.377), 200)`.
If you rotate the sky (`scene.backgroundRotation`, `scene.environmentRotation`), rotate
that vector the same way.

## Loading

```js
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { HDRLoader } from 'three/addons/loaders/HDRLoader.js';

// --- A model -------------------------------------------------------------
const gltfLoader = new GLTFLoader();           // no DRACOLoader / KTX2Loader needed
const gltf = await gltfLoader.loadAsync('./assets/kit/models/car-sedan.glb');
const car = gltf.scene;                         // clone with car.clone() for more cars
car.scale.setScalar(4.5);                       // kit units -> metres
car.position.y = 0.061 * 4.5;                   // tyres on the ground
car.traverse((o) => { if (o.isMesh) { o.castShadow = true; o.receiveShadow = true; } });
scene.add(car);
const frontLeft = car.getObjectByName('car_sedan_wheel_front_left');

// --- The person, animated ----------------------------------------------------
const personGltf = await gltfLoader.loadAsync('./assets/kit/models/person.glb');
const person = personGltf.scene;                // metres already, feet at the origin
scene.add(person);
const mixer = new THREE.AnimationMixer(person);
const clip = (name) => THREE.AnimationClip.findByName(personGltf.animations, `CharacterArmature|${name}`);
const walk = mixer.clipAction(clip('Walk'));
walk.play();                                    // then, every frame: mixer.update(dt)

// --- The sky: background + image-based lighting -----------------------------
const hdr = await new HDRLoader().loadAsync(
  './assets/kit/sky/kloofendal-48d-partly-cloudy-puresky-1k.hdr');
hdr.mapping = THREE.EquirectangularReflectionMapping;
const pmrem = new THREE.PMREMGenerator(renderer);
scene.environment = pmrem.fromEquirectangular(hdr).texture;  // lights every PBR material
scene.background = hdr;                                      // or keep your own sky
pmrem.dispose();
renderer.toneMapping = THREE.ACESFilmicToneMapping;          // the HDR is very bright
renderer.toneMappingExposure = 0.6;                          // tune to taste

// --- A PBR texture set ---------------------------------------------------
const texLoader = new THREE.TextureLoader();
async function loadSet(name, repeatX, repeatY) {
  const [map, normalMap, roughnessMap] = await Promise.all(
    ['color', 'normal', 'roughness'].map(
      (m) => texLoader.loadAsync(`./assets/kit/textures/${name}/${m}.jpg`)));
  map.colorSpace = THREE.SRGBColorSpace;        // colour only; the other two stay linear
  for (const t of [map, normalMap, roughnessMap]) {
    t.wrapS = t.wrapT = THREE.RepeatWrapping;
    t.repeat.set(repeatX, repeatY);
    t.anisotropy = renderer.capabilities.getMaxAnisotropy();
  }
  return new THREE.MeshStandardMaterial({ map, normalMap, roughnessMap, roughness: 1, metalness: 0 });
}
// A 30 m x 30 m piece of road: the asphalt tile is 3 m, so repeat 10 x 10.
const asphalt = await loadSet('asphalt', 30 / 3.0, 30 / 3.0);
```

`RGBELoader` (`three/addons/loaders/RGBELoader.js`) is also vendored and loads the
same file; in r187 it is the deprecated name of `HDRLoader`.

Notes:

- `texture.repeat` is per texture, and a `Texture` object shared by two materials
  shares its repeat. For surfaces of different sizes either scale the UVs of the
  geometry in metres and keep `repeat` at `1 / tileSize`, or `clone()` the textures.
- Cloning a model (`object.clone()`) shares geometry and materials, which is what you
  want for many cars. Clone the material too before recolouring one of them.
- Under `?quality=low` you can skip the normal and roughness maps, use the HDR only
  for `scene.environment`, and turn shadows off.

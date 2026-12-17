# Licences of the asset kit

Every asset in this kit is dedicated to the public domain under
**CC0 1.0 Universal** (<https://creativecommons.org/publicdomain/zero/1.0/>).
No attribution is required; the authors are credited here anyway.

All files were fetched on **2026-12-16** over HTTPS with `curl`, and the licence of
each was read at its source that day. "Where the licence was read" says exactly where.

## Models

### KayKit: City Builder Bits 1.0

| | |
|---|---|
| Author | Kay Lousberg (<https://www.kaylousberg.com>) |
| Licence | CC0 1.0 |
| Source | <https://github.com/KayKit-Game-Assets/KayKit-City-Builder-Bits-1.0>, commit `63976910ca04d16f0fc531b9c614244be8128713`, directory `addons/kaykit_city_builder_bits/Assets/gltf/` |
| Where the licence was read | `LICENSE.txt` at the root of that commit ("License: (Creative Commons Zero, CC0)"), the identical `addons/kaykit_city_builder_bits/Assets/LICENSE.txt`, and the repository `README.md` ("Licensed under CC0 1.0 Universal") |
| Fetched | 2026-12-16, from `https://raw.githubusercontent.com/KayKit-Game-Assets/KayKit-City-Builder-Bits-1.0/<commit>/addons/kaykit_city_builder_bits/Assets/gltf/<name>.{gltf,bin}` and `citybits_texture.png` |

| Kit file | Source files |
|---|---|
| `models/car-sedan.glb` | `car_sedan.gltf`, `car_sedan.bin` |
| `models/car-hatchback.glb` | `car_hatchback.gltf`, `car_hatchback.bin` |
| `models/car-stationwagon.glb` | `car_stationwagon.gltf`, `car_stationwagon.bin` |
| `models/car-taxi.glb` | `car_taxi.gltf`, `car_taxi.bin` |
| `models/car-police.glb` | `car_police.gltf`, `car_police.bin` |
| `models/streetlight.glb` | `streetlight.gltf`, `streetlight.bin` |
| `models/traffic-light-a.glb` | `trafficlight_A.gltf`, `trafficlight_A.bin` |
| `models/traffic-light-b.glb` | `trafficlight_B.gltf`, `trafficlight_B.bin` |
| `models/traffic-light-c.glb` | `trafficlight_C.gltf`, `trafficlight_C.bin` |
| `models/bench.glb` | `bench.gltf`, `bench.bin` |
| `models/fire-hydrant.glb` | `firehydrant.gltf`, `firehydrant.bin` |
| `models/dumpster.glb` | `dumpster.gltf`, `dumpster.bin` |
| `models/trash-a.glb` | `trash_A.gltf`, `trash_A.bin` |
| `models/trash-b.glb` | `trash_B.gltf`, `trash_B.bin` |
| `models/bush.glb` | `bush.gltf`, `bush.bin` |

**Change made:** each model was repacked from `.gltf` + `.bin` + the shared
`citybits_texture.png` into one self-contained `.glb`, and renamed. The geometry
buffer and the PNG are copied byte for byte into the binary chunk; in the JSON only
the buffer `uri` was dropped and the image now points at a buffer view. Nothing was
re-encoded, simplified or compressed. Node and material names are the originals.

### Quaternius, through Poly Pizza

| Kit file | Title, page | File fetched (unchanged) | Author | Licence | Where the licence was read |
|---|---|---|---|---|---|
| `models/person.glb` | "Casual Character", <https://poly.pizza/m/kZ3DmIoGip> | <https://static.poly.pizza/90a9e2d4-053f-42f1-99a2-8f5e1180ea7f.glb> | Quaternius (<https://quaternius.com>) | CC0 1.0 | The model's own page: "Public Domain (CC0)", linking to the CC0 1.0 deed; page data `"Licence": "CC0 1.0"` |
| `models/tree-a.glb` | "Tree", <https://poly.pizza/m/2paAm1ja4w> | <https://static.poly.pizza/18bfa206-01b3-4368-a391-513f21078bb1.glb> | Quaternius | CC0 1.0 | The model's own page: "Public Domain (CC0)"; page data `"Licence": "CC0 1.0"` |
| `models/tree-b.glb` | "Tree", <https://poly.pizza/m/9nvGuZlbpE> | <https://static.poly.pizza/36ada9ac-2071-49f7-9e09-cda4add8589b.glb> | Quaternius | CC0 1.0 | The model's own page: "Public Domain (CC0)"; page data `"Licence": "CC0 1.0"` |

These three files are byte-identical to the downloads (only renamed). Poly Pizza
states the licence per model, and not every model by the same author there is CC0, so
each page was read on its own.

## Textures and sky: Poly Haven

| | |
|---|---|
| Licence | CC0 1.0 |
| Where the licence was read | <https://polyhaven.com/license>: "Our assets are all licensed as CC0, which is effectively Public Domain", covering "All assets (HDRIs, textures and 3D models) on this site". Also stated in <https://polyhaven.com/llms.txt> ("a free library of HDRIs, textures and 3D models, all CC0"). The API gives no per-asset licence field: the site-wide statement is the licence of every asset |
| How fetched | 2026-12-16, URLs taken from the public API (`https://api.polyhaven.com/files/<asset>`), 1k JPEG maps `Diffuse`, `nor_gl`, `Rough`, and the 1k `.hdr`. Each download's MD5 was checked against the API's value. Files are unchanged, only renamed |

| Kit files | Asset, page | Authors | Files fetched from `https://dl.polyhaven.org/file/ph-assets/` |
|---|---|---|---|
| `textures/asphalt/{color,normal,roughness}.jpg` | Asphalt 06, <https://polyhaven.com/a/asphalt_06> | Jan Martens | `Textures/jpg/1k/asphalt_06/asphalt_06_{diff,nor_gl,rough}_1k.jpg` |
| `textures/pavement/{color,normal,roughness}.jpg` | Concrete Tiles 02, <https://polyhaven.com/a/concrete_tiles_02> | Charlotte Baglioni | `Textures/jpg/1k/concrete_tiles_02/concrete_tiles_02_{diff,nor_gl,rough}_1k.jpg` |
| `textures/brick/{color,normal,roughness}.jpg` | Red Bricks 04, <https://polyhaven.com/a/red_bricks_04> | Rob Tuytel | `Textures/jpg/1k/red_bricks_04/red_bricks_04_{diff,nor_gl,rough}_1k.jpg` |
| `textures/plaster/{color,normal,roughness}.jpg` | Beige Wall 001, <https://polyhaven.com/a/beige_wall_001> | Dimitrios Savva, Rico Cilliers | `Textures/jpg/1k/beige_wall_001/beige_wall_001_{diff,nor_gl,rough}_1k.jpg` |
| `textures/concrete/{color,normal,roughness}.jpg` | Concrete Wall 008, <https://polyhaven.com/a/concrete_wall_008> | Dario Barresi, Charlotte Baglioni | `Textures/jpg/1k/concrete_wall_008/concrete_wall_008_{diff,nor_gl,rough}_1k.jpg` |
| `sky/kloofendal-48d-partly-cloudy-puresky-1k.hdr` | Kloofendal 48d Partly Cloudy (Pure Sky), <https://polyhaven.com/a/kloofendal_48d_partly_cloudy_puresky> | Greg Zaal, Jarod Guest | `HDRIs/hdr/1k/kloofendal_48d_partly_cloudy_puresky_1k.hdr` |

## Considered and left out

- **Kenney (kenney.nl) asset packs** (Car Kit and others, CC0). Not fetched from
  kenney.nl: its `robots.txt` disallows automated AI agents, and its downloads are
  served through a per-session link rather than a plain URL. The KayKit cars fill
  that place.
- **OpenGameArt mirrors:** its `robots.txt` disallows automated AI agents. Not fetched.
- **A roof material and further facade sets:** left out to stay under the 10 MB
  limit. The concrete set serves for roofs.

The kit holds no file whose licence was not read. `kit.json` lists the SHA-256 of
every file.

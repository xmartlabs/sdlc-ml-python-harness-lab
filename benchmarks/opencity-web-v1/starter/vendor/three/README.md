# Vendored Three.js

**Three.js 0.187.0 (r187)**, MIT licence (`LICENSE` in this directory), copied from
the `three` npm package. Nothing here is modified. Do not edit, add or remove files.

## What is here

| Path | What it is |
|---|---|
| `three.module.js` | The library entry point (ES module). It imports `three.core.js`. |
| `three.core.js` | The core the entry point is built on. Keep both files side by side. |
| `addons/` | A WebGL-only selection of the package's `examples/jsm/` directory (below). |
| `LICENSE` | The MIT licence of Three.js. |

## The import map

Put this in `index.html`, before any module script, exactly:

```html
<script type="importmap">
{"imports": {"three": "./vendor/three/three.module.js", "three/addons/": "./vendor/three/addons/"}}
</script>
```

Then import by bare specifier:

```js
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
```

The addons import `three` themselves, so they only work through this import map.

## Addons present

| Directory | Files |
|---|---|
| `addons/controls/` | `ArcballControls`, `DragControls`, `FirstPersonControls`, `FlyControls`, `MapControls`, `OrbitControls`, `PointerLockControls`, `TrackballControls`, `TransformControls` |
| `addons/csm/` | `CSM` (cascaded shadow maps), `CSMFrustum`, `CSMHelper`, `CSMShader` |
| `addons/curves/` | `CurveExtras`, `NURBSCurve`, `NURBSSurface`, `NURBSUtils`, `NURBSVolume` |
| `addons/effects/` | `AnaglyphEffect`, `AsciiEffect`, `OutlineEffect`, `ParallaxBarrierEffect`, `StereoEffect` |
| `addons/environments/` | `ColorEnvironment`, `DebugEnvironment`, `RoomEnvironment` |
| `addons/geometries/` | `BoxLineGeometry`, `ConvexGeometry`, `DecalGeometry`, `LoftGeometry`, `ParametricFunctions`, `ParametricGeometry`, `RoundedBoxGeometry`, `TeapotGeometry` |
| `addons/helpers/` | `AnimationPathHelper`, `LightProbeGridHelperWebGL`, `LightProbeHelper`, `OctreeHelper`, `PositionalAudioHelper`, `RapierHelper`, `RectAreaLightHelper`, `TextureHelper`, `VertexNormalsHelper`, `VertexTangentsHelper`, `ViewHelper` |
| `addons/lines/` | `Line2`, `LineGeometry`, `LineMaterial`, `LineSegments2`, `LineSegmentsGeometry`, `Wireframe`, `WireframeGeometry2` |
| `addons/loaders/` | `GLTFLoader`, `HDRLoader`, `RGBELoader` (the deprecated name of `HDRLoader`; it logs a warning) |
| `addons/materials/` | `LDrawConditionalLineMaterial` |
| `addons/math/` | `Capsule`, `ColorConverter`, `ColorSpaces`, `ConvexHull`, `ImprovedNoise`, `Lut`, `MeshSurfaceSampler`, `OBB`, `Octree`, `SimplexNoise` |
| `addons/misc/` | `ConvexObjectBreaker`, `GPUComputationRenderer`, `Gyroscope`, `MorphAnimMesh`, `MorphBlendMesh`, `RollerCoaster`, `Sculptor`, `SculptorMesh`, `SculptorTools`, `SculptorUtils` (with `SculptGL.LICENSE.txt`), `TileCreasedNormalsPlugin`, `TubePainter`, `Volume`, `VolumeSlice` |
| `addons/modifiers/` | `CurveModifier`, `EdgeSplitModifier`, `TessellateModifier` |
| `addons/objects/` | `GroundedSkybox`, `Lensflare`, `MarchingCubes`, `Reflector`, `ReflectorForSSRPass`, `Refractor`, `ShadowMesh`, `Sky`, `Water`, `Water2` |
| `addons/postprocessing/` | `EffectComposer`, `Pass`, `RenderPass`, `OutputPass`, `ShaderPass`, `UnrealBloomPass`, `BloomPass`, `GTAOPass`, `SAOPass`, `SSAOPass`, `SSRPass`, `FXAAPass`, `SMAAPass`, `SSAARenderPass`, `TAARenderPass`, `BokehPass`, `OutlinePass`, `FilmPass`, `LUTPass`, `AfterimagePass`, `ClearPass`, `CubeTexturePass`, `DotScreenPass`, `GlitchPass`, `HalftonePass`, `MaskPass`, `RenderPixelatedPass`, `RenderTransitionPass`, `SavePass`, `TexturePass` |
| `addons/shaders/` | 52 shader modules used by the passes and usable with `ShaderPass`, among them `CopyShader`, `OutputShader`, `FXAAShader`, `SMAAShader`, `GTAOShader`, `SAOShader`, `SSAOShader`, `SSRShader`, `PoissonDenoiseShader`, `LuminosityHighPassShader`, `GammaCorrectionShader`, `ACESFilmicToneMappingShader`, `VignetteShader`, `BokehShader`, `HueSaturationShader`, `BrightnessContrastShader`, `ColorCorrectionShader`, `FilmShader`, `RGBShiftShader`, tilt-shift and blur shaders. List the directory for the rest. |
| `addons/textures/` | `FlakesTexture` |
| `addons/utils/` | `BufferGeometryUtils`, `CameraUtils`, `ColorUtils`, `GaussianSplatUtils`, `GeometryCompressionUtils`, `GeometryUtils`, `LDrawUtils`, `SceneOptimizer`, `SceneUtils`, `ShadowMapViewer`, `SkeletonUtils`, `SortUtils`, `UVsDebug`, `WebGLTextureUtils`, `WorkerPool` |

Every file is `<Name>.js` in its directory. `ls vendor/three/addons/<dir>` shows the
exact list.

## What is not here

Only addons that run on `THREE.WebGLRenderer` with this build are included.

- **Nothing for WebGPU or TSL.** No file imports `three/webgpu` or `three/tsl`, and
  there is no `three.webgpu.js`, no `three.tsl.js` and no `addons/tsl/`. The game must
  use `THREE.WebGLRenderer` (headless Chromium here has WebGL 2 on the CPU and no
  WebGPU).
- **No decoder libraries.** There is no `addons/libs/`: no Draco, no KTX2/Basis
  transcoder, no meshopt decoder. So there is no `DRACOLoader`, `KTX2Loader` or
  `MeshoptDecoder` to wire into `GLTFLoader`. The models in `assets/kit/` need none of
  them.
- **No other loaders** (`OBJLoader`, `FBXLoader`, `EXRLoader`, font loaders, and so
  on), no exporters, no physics, no WebXR helpers, no `lil-gui`, no `stats`.
- **No network.** Nothing is fetched from a CDN at any time.

## Notes for r187

- `HDRLoader` replaces `RGBELoader`. Both load a Radiance `.hdr`.
- `THREE.PCFSoftShadowMap` has been removed: asking for it logs a warning and gives
  `PCFShadowMap`. Use `PCFShadowMap` or `VSMShadowMap`, and `light.shadow.radius` for
  softness.
- Colour management is on by default: set `texture.colorSpace = THREE.SRGBColorSpace`
  on colour textures, and leave data textures (normal, roughness) as they are.
- With an `EffectComposer`, finish the chain with `OutputPass` so tone mapping and the
  sRGB conversion are applied.

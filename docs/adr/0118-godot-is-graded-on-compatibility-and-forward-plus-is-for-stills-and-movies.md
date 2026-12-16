# ADR-0118: Godot is graded on Compatibility; Forward+ is for stills and movies

- **Status:** Accepted
- **Date:** 2026-12-16
- **Deciders:** Marcos Soto
- **Related:** [ADR-0057](0057-a-case-is-validated-before-it-can-measure-anything.md),
  [ADR-0071](0071-a-grader-brings-its-own-dependencies-and-never-the-agents-tests.md),
  [ADR-0073](0073-a-measurement-names-its-real-instrument-and-its-reach.md),
  [ADR-0078](0078-a-case-can-name-its-own-machine.md),
  [ADR-0110](0110-a-continuation-may-hand-the-workspace-to-another-model.md)

## Context

The Godot 3D cases look plain. Part of that is the case rules, which this record does
not touch. The other part is the renderer: the cases require Compatibility, the
OpenGL renderer, because it is the one a container with no GPU could run when the
lane was built (ADR-0078). Compatibility has no volumetric fog, no screen-space
reflections, no screen-space indirect lighting and no SDFGI. The engine prints a
warning for each and ignores the setting.

A continuation run (ADR-0110) may ask a model to make a finished game look better.
A person then judges the result. That person needs pictures, and a short flyover,
made with the better renderer.

Two questions had no measured answer:

1. Does Forward+ run in the image at all, with no GPU and inside the hardened lane?
2. Does Godot record a movie frame by frame there, or does it hang?

Both were measured on 2026-12-16 in `harness-lab-runner-godot` with the validation
lane's options (no network, `cap_drop=ALL`, `no-new-privileges`, 4 GB, 512
processes, `HOME=/tmp`). Host: Docker Desktop, arm64, 12 CPUs. Frames are 1280x720.
The scene is a throwaway probe: 100 boxes, a sun with shadows, fog, glow and a
moving camera.

| What | Compatibility (`godot-render`, llvmpipe) | Forward+ (`godot-render-forward`, lavapipe) |
|---|---|---|
| Start-up before the second frame | about 2 s | about 10 s |
| `--write-movie` to `.avi`, per frame | 0.036 s | 0.052 s |
| `--write-movie` to `.ogv`, per frame | 0.037 s | 0.067 s |
| `--write-movie` to `.png`, per frame | 0.112 s | 0.073 s |
| With SSAO, SSR and volumetric fog, `.avi` | 0.036 s; SSR and the fog are ignored | 0.08 s |
| Adding SDFGI, SSIL and MSAA 4x, `.avi` | not measured | 0.29 s, 20 s start-up |
| The `opencity3d-v1` reference, 90 frames | 4 s in all | 17 s in all |
| A `Sky` as the ambient light source | crashed in 1 of 10 starts | 0 of 12 starts |

Every recording finished and none hung. Godot 4.7.2 offers three movie formats
here. For three seconds of the probe: `.avi` (Motion JPEG) 3.6 to 3.9 MB, `.ogv`
(Theora) 1.1 to 1.7 MB, and a `.png` sequence 15 MB, about 170 KB per frame.

None of the three plays in a browser, and a PNG sequence is not a movie. So an
encoder was measured too:

| Encoder | Disk cost on arm64 | Gives |
|---|---|---|
| Debian `ffmpeg` | 181 MB, 113 packages | H.264 mp4 |
| `imageio-ffmpeg` 0.8.2 (latest) | 125 MB | H.264 mp4 |
| `imageio-ffmpeg` 0.7.0 | 51 MB layer (the amd64 wheel unpacks to 76 MB) | H.264 mp4 |
| Playwright's own ffmpeg, already in the image | 0 MB | VP8 WebM only |

## Decision

1. **The graded instrument does not change.** The three Godot cases keep
   `gl_compatibility` in `project.godot`. Their graders keep calling `godot-render`.
   No grader, check or case command may call the quality path. A test holds this.
2. **A Forward+ path exists for offline output only.** `godot-render-forward` runs
   the same project on Forward+ over Mesa lavapipe, the CPU Vulkan driver. It
   overrides the renderer on the command line, so the project file stays as the
   grader expects it.
3. **Movies are recorded frame by frame.** `godot-movie OUT.mp4 FRAMES <godot args>`
   records with `--write-movie` and `--fixed-fps`, so every frame is rendered
   however long it takes. Godot writes lossless PNG frames to a temporary
   directory. ffmpeg encodes them to H.264 and the frames are removed.
4. **The encoder is `imageio-ffmpeg` pinned to 0.7.0.** It is one static binary
   with no dependency, 51 MB on arm64. The pin is deliberate: the latest release
   is 125 MB.
5. **Nothing here is a measurement.** The output is for a person to look at. It
   enters no pass rate and no frame-time observation.

## Consequences

- A continuation run can produce stills and a flyover that show fog, reflections
  and global illumination, on the same machine, with no GPU.
- A ten-second movie (300 frames) with SSAO, SSR and volumetric fog took 62 s
  through `godot-movie`, about 0.2 s per frame including the PNG and H.264 steps.
- The image grows by 51 MB on arm64. `mesa-vulkan-drivers` was already added
  with the wrapper.
- `ffmpeg` is on the PATH of the agent's container in Godot cases. The agent's
  tools grow by one. What the graders call does not change.
- Forward+ on a CPU is not play. At 0.05 to 0.3 s per frame the Play tab would
  show 3 to 20 frames per second, so the Play tab keeps Compatibility.
- The `Sky` crash did not reproduce under Forward+ in 12 starts. It still occurs
  under `godot-render`. A project that is also graded must use the `Sky` for
  ambient light only when it runs on Forward+.
- A project that looks right on Forward+ can look different on Compatibility. The
  graded run and the pictures a person sees are two renders of one project. Say
  which renderer made a picture when showing it.
- The numbers come from one arm64 host and a small probe scene. amd64 was not
  measured.

## Alternatives considered

- **Grade on Forward+.** Rejected: it would be a new instrument (ADR-0073). Every
  earlier comparison on the three cases would stop being comparable, and each
  harvest would pay about 10 s of start-up per rendered pass.
- **Debian's `ffmpeg` package.** Rejected: 181 MB for the same result.
- **The latest `imageio-ffmpeg`.** Rejected: 125 MB. The pinned version does the
  same job in 51 MB.
- **Playwright's bundled ffmpeg.** Rejected: it costs nothing, but it only encodes
  VP8 WebM, and it sits at a private, versioned path that Playwright owns.
- **No encoder; convert on the host.** Rejected: the operator would need ffmpeg on
  the host, and an agent in a continuation run could not hand over a file that
  plays.
- **Record in real time from the virtual display.** Rejected: at 3 to 20 frames
  per second the movie would stutter. `--write-movie` decouples the movie's clock
  from the wall clock.
- **AVI as the intermediate format.** Not chosen: it is about 25 s faster per 300
  frames, but it compresses each frame with JPEG before H.264 compresses it again.

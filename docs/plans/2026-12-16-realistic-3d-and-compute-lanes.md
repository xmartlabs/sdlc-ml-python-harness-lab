# Realistic 3D cases and compute per lane — analysis

**Status:** 2026-12-16. Options A and B were built the same day: the Godot quality
path ([ADR-0118](../adr/0118-godot-is-graded-on-compatibility-and-forward-plus-is-for-stills-and-movies.md)),
the web lane `opencity-web-v1` ([ADR-0116](../adr/0116-a-3d-game-case-can-be-built-for-the-browser.md))
and browser play ([ADR-0117](../adr/0117-a-browser-game-is-played-in-a-page-with-no-origin.md)).
The images no longer carry `data/`. The compute layer below is still analysis only.

One measurement below was wrong: Forward+ on lavapipe records a movie at 0.05–0.08 s
per frame on this host (0.29 s with SDFGI, SSIL and MSAA), not about a second. See
ADR-0118.

A private explainer page with the diagrams (Spanish) goes with this note:
<https://claude.ai/artifact/N8ycS4d352hthxHp7PJNhE>.

## The question

The 3D game cases (ADR-0078) produce games that look like a retro console and play
slowly. Newer models are shown building much better-looking games elsewhere. Two
questions follow:

1. What would let a case produce and show a modern-looking 3D game?
2. How does the lab run a case on a machine with more compute, or a GPU, than the
   laptop it was built on?

## What runs where today

Two base images execute what a run produces, in three boxes:

| Box | Image | Containment |
|---|---|---|
| Agent | `harness-lab-runner` | open network, full `.env`, repo bound rw at `/app`, grader masked, no memory limit, no `cap_drop` |
| Validation | same image, fresh container | no network on `validate`, `cap_drop=ALL`, `no-new-privileges`, 4 GB, 512 pids, no secrets, sees the grader |
| Sandbox | `harness-lab-sandbox` | on demand for a person, a copy of the workspace at `/work`, published port, no limits |

A 3D case swaps both images for their Godot variants through `runner_image`,
`sandbox_image` and `play_command`. `harness-lab-game-runtime` and
`harness-lab-capture` never run model-written code.

Source: `executors.py`, `tasks.py` (`_launch_sandbox`), ADR-0002, ADR-0078.

## Why the Godot games look retro and play slowly

Two separate causes. A GPU fixes only the first.

1. **Speed.** Every pixel is drawn on the CPU (Mesa llvmpipe), in the grader and in
   the Play tab. Docker Desktop on Apple Silicon exposes no GPU to a container.
2. **Look.** The case imposes it, not the engine. `check_renderer` requires
   `gl_compatibility`, and `own_code` allows only text, PNG and SVG files, so a
   model builds everything from generated boxes. No meshes, no real textures.

A web lane with the same asset rule would give boxes at 60 fps.

## Measurements (2026-12-16)

All inside the lab's containers with the validation lane's options (no network,
`cap_drop=ALL`, 4 GB). Host: Docker Desktop, aarch64, 12 CPUs, 14.6 GiB.

| Path | Where | Result |
|---|---|---|
| `godot --headless` | runner-godot | no pixels (`frame_post_draw` never fires) |
| `godot-render` (Compatibility, llvmpipe) | runner-godot, sandbox-godot | about 33 ms per frame on the opencity3d neon run (2026-12-12, not re-measured) |
| `godot-render-forward` (Forward+, lavapipe) | runner-godot, uncommitted | about 1 s per frame, per the Dockerfile comment |
| Headless Chromium WebGL2 (ANGLE on SwiftShader) | shared runner, already installed | WebGL 1 and 2 work, WebGPU does not; 6.2 ms per frame on a full-screen 720p test shader |
| Blender 4.3.2 Cycles, CPU | throwaway image | 5.9 s for 720p, 32 samples, 200 cubes, denoiser off |
| Blender 4.3.2 EEVEE | throwaway image | 18.0 s per frame with no display; hung for more than 7 minutes under `xvfb-run` |

The scenes differ between rows, so the numbers are not comparable with each other.
The Chromium figure is a fill-rate probe, not a Three.js scene with shadows.

Blender on Debian trixie arm64: `apt` candidate 4.3.2, 192 MB download, 753 MB on
disk, plus 21 MB for `python3-numpy`, which the glTF exporter needs and
`--no-install-recommends` leaves out. The Debian build has no OpenImageDenoise.
`pip download bpy` fetched nothing on this platform; the cause was not checked.

## Options for better-looking games

| | What it is | Images touched | Gives | Costs |
|---|---|---|---|---|
| A | Godot keeps Compatibility for play and grading, plus a Forward+ path for stills and a frame-by-frame flyover | runner-godot: `mesa-vulkan-drivers` (in the uncommitted diff), `ffmpeg` (absent from both runners) | better captures, still reproducible | about 1 s per frame; play stays as slow as today |
| B | A web lane: the agent ships a Three.js page, Playwright drives it | none new for the runner; a pinned `three` for the grader; a small static server for Play | real-time play on the viewer's GPU, on any machine | model-written JavaScript runs in the operator's browser; the grader has no WebGPU, so a WebGL2 path is required |
| C | Blender as an asset tool, scripted in Python, exporting glTF | its own image, about +0.77 GB; never the shared runner | authored geometry and materials | the grader rejects `.glb` and `.blend` today; provenance of assets must be settled |
| D | A real GPU for containers | NVIDIA variants on a Linux host | Forward+ in real time | see the compute section; the repo bind does not survive another host |

Notes:

- B is a new game, not a continuation of a Godot run. What carries over from
  `opencity3d-v1` is the case design: the OpenStreetMap starter, the contract, the
  phases, the held-out neighbourhood. The checks are plain geometry in Python and
  should port; the GDScript harvester would be rewritten on Playwright.
- The operator accepts model code running in their browser. Keep it on its own
  origin, in a sandboxed iframe, so it cannot call the lab API with the operator's
  session. Today nothing a model wrote reaches the browser: noVNC shows pixels only.
- For assets, a lab-curated kit of free models in the case starter, the same for
  every model, avoids the provenance question: the case then measures what each
  model does with the same materials. The alternative is "binaries allowed only if
  a committed script regenerates them, and validation regenerates them offline".
- Realism is a judgement. It stays out of the pass rate (ADR-0078 deferred it as a
  separate score): captures from a seeded fixed camera, read by a vision judge or
  by a person comparing pairs.
- A web game needs a fixed simulation step the grader can advance. Wall-clock time
  under software rendering is not reliable.
- Expect a modern stylised look (shadows, fog, reflections, bloom, 60 fps), not the
  realism of a commercial open-world game.

A cheap first experiment, with no lab change: export the neon run from the library
and open it with Godot installed on the Mac, switching the renderer to Forward+.
It shows how much of the gap is the renderer and how much is the content. It runs
model-written code outside any container.

## Does the Godot lane get deprecated?

No, for four reasons:

1. **It is an instrument with history.** Every model comparison on `chess3d-v1`,
   `racing3d-v1` and `opencity3d-v1` reads against earlier ones. A web case is a new
   instrument (ADR-0073), not a newer version of the same one.
2. **Its look is not inherent.** With verification on a GPU host, Forward+ runs in
   real time. The web lane wins on the laptop only because the browser has the GPU.
3. **It is the better fit for worlds that are simulated rather than watched.**
   Fixed-step physics with no renderer suits a model playing a game or an agent
   navigating a generated 3D world. One run could build the world and another
   navigate it, in the same image. Robotics-grade simulation is a different tool
   (Isaac Sim and similar); Godot would test spatial reasoning, not robot dynamics.
4. **Keeping it costs almost nothing.** The images are built on demand and add
   about 230 MB.

What would change: new *build a good-looking game* cases would go to the web lane
if it proves better. Decide with data, by running comparable cases in both lanes.

## What ties a run to this host

Fixed images are not the limit. These are:

1. **The repo bind.** `bench_run.py` (4,916 lines) runs inside the container and
   reads and writes `/app`: skills, prompts, `data/runs`, snapshots. A remote
   daemon resolves a bind mount on its own disk.
2. **The database.** The worker opens SQLite directly (19 sessions in `tasks.py`),
   and SQLite is a file on this host.
3. **The image.** The local runner image contains `.env` (28 assignments, checked
   without reading values) and 3.2 GB of `/app/data`, because `COPY . .` copies
   whatever `.dockerignore` leaves in. It must not be pushed to any registry.
4. **The shared-tree lease** (ADR-0082). Runs share the tree, so there are two
   lanes. More parallelism hits the same wall as remote execution.

## Proposal: compute declared per lane

The three boxes need different things, and the agent is rarely the one that needs
the GPU. The agent needs CPU, the model endpoint, credentials and skills. Validation
needs the GPU, and already runs with no network and no secrets: a snapshot and a
grader go in, checks and captures come out. So the first remote piece is
**validation on the GPU host**, not a whole runner elsewhere.

For the agent not to work blind, it asks for a render or a simulation through a tool
in its workspace, served by the same host. `racing-play-v1` already uses that
pattern with the `race` tool. Agent and grader use the same service, which keeps
ADR-0078's rule that the agent sees the instrument that judges it.

Sketch of the case block. Field names follow Harbor's on purpose, so its providers
could be plugged in later. None of this exists.

```yaml
compute:
  agent:
    cpus: 4
    memory_mb: 8192
    network: model-endpoint      # today: open
  verify:
    cpus: 8
    memory_mb: 16384
    gpus: 1
    gpu_types: [nvidia]
    gpu_use: graphics            # rendering, not only compute
    arch: amd64
    recipe: [godot-4.7.2]        # a layer over the lab base
  play:
    mode: web                    # or novnc
```

A case without the block runs as it does today. A case no target can satisfy is
*blocked* with the reason, as runtime matching does now (ADR-0056). It never falls
back to CPU silently.

The pattern is the common one. SageMaker Processing, MLflow Projects, Inspect,
Harbor and SWE-bench all use a small declarative spec, a backend of about five
verbs (build or start, exec, upload, download, stop), and artifacts that are copied
rather than mounted. SageMaker's local mode maps the same spec onto bind mounts,
which is how to add the layer without breaking the local path. The lab already has
the port: `RunExecutor` with a Docker and a subprocess adapter.

## Suggested order

0. **A clean image.** Take `.env` and `data/` out of the runner. Small, useful even
   if the lab never leaves the laptop, and required by everything below.
1. **Targets and preflight.** Read-only: what each machine has, which cases it can
   run. `case_images_present` and `runner_capabilities` are the starting point.
2. **The `compute` block per lane,** applied locally first.
3. **Remote validation on the GPU host.** First a CPU case, to prove the remote path
   measures the same; then a Godot case with GPU rendering.
4. **Render or simulation on request for the agent,** through a tool. Omniverse
   belongs here.
5. **Remote agent lane, per-case image recipes, other backends** (OpenShell, hosted
   sandboxes), when the local queue is the bottleneck.

For the remote transport, start with Docker over SSH behind the backend interface:
nothing to install on the remote, in exchange for root-equivalent access from the
laptop. That is the same trade as the worker's docker socket (ADR-0002) and fits a
single-user LAN. A dedicated job agent is for machines that are not the operator's.
Build images on the target: it avoids a registry and cross-architecture emulation.

Record the target, the architecture and the image digest on every run, and never
pool runs across them without saying so.

## Disk budget

The lab runs on a laptop with a 460 GB disk and 60 GB free, so every option is
also weighed by what it leaves on that disk. Measured on 2026-12-16:

| What | Size | Note |
|---|---|---|
| Docker images, all projects | 60.6 GB | 33.9 GB reported reclaimable |
| Docker build cache | 30.9 GB | 20.0 GB reported reclaimable |
| `data/runs` | 6.8 GB | the Storage page already purges this |
| `data/geo` | 2.8 GB | LiDAR for one continuation; also copied into the runner image |
| Lab images as reported | runner 12.6 GB, runner-godot 7.15 GB, api/worker 8 GB, sandboxes about 2 GB each | shared layers are counted once on disk |

Images and build cache are about nine times the run data. The Storage page
(`storage_service.py`, ADR-0095) covers run directories only; it does not show or
reclaim images or build cache.

What this means for the options:

- **The clean image is also the biggest disk saving available**: 3.2 GB out of the
  runner, and out of every variant rebuilt on it.
- **A variant costs only its own layer** (Godot about 230 MB, Blender about
  0.77 GB) as long as it is rebuilt when the base changes. A variant left on an old
  base keeps a second copy of the old base layers alive. `make images-3d` builds the
  base only when it is missing, not when it is stale.
- **The web lane adds no runner image.** It is the cheapest option on disk.
- **Compute per lane is also a disk strategy.** Heavy GPU toolchains (an NVIDIA
  simulation image is expected to be tens of GB; not verified) are pulled on the GPU
  host, never on the laptop.
- **Per-case image recipes can sprawl.** SWE-bench's own guidance is about 100 GB
  for environment-level caching and about 2,000 GB at instance level. Keep recipes
  to a small set of toolchain layers shared between cases, not one image per case.

Rules worth adopting with the compute layer: show images and build cache on the
Storage page next to run data; give the lab a stated budget; reclaim build cache
and unreferenced images from a button, never on a schedule, as run purges work now.

## Not now

- MLflow embedded in the web app. The lab's database already is the experiment
  tracker.
- A generic DAG or pipeline editor.
- Terraform, AWS Batch or Kubernetes before a second machine works.
- AMD GPUs: no hardware and no case that asks for one.
- OpenShell as the foundation.
- Updating the agent CLIs automatically before a run. The version is part of the
  instrument; show "installed / available" instead.

System → Active now already lists runs and sandboxes. It needs three more facts per
row: target, stage, and what it is waiting for. Not a new console.

## Research digest (documentation only)

Web search was unavailable; primary documentation and source were read directly.
Most claims rest on one primary source. Nothing was executed.

- **NVIDIA OpenShell.** An agent sandbox runtime: Apache-2.0, v0.1.13, pre-1.0.
  Runs on Docker, Podman, Kubernetes or a microVM. YAML policies for files,
  processes and network; outbound traffic is denied by default and provider
  credentials are injected without the agent seeing them. Python SDK and CLI. It
  does not build images, needs its own gateway daemon, rejects images that run as
  root, and has bind mounts off by default. Its value here is closing the agent's
  open egress, a gap `guide-agent-containment.md` already names.
  <https://github.com/ai-openshell/openshell/tree/main/docs>
- **NVIDIA GPU in Docker.** Linux, through CDI. Rendering needs the `graphics`
  driver capability, not only compute.
  <https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/docker-specialized.html>
- **AMD GPU in Docker.** A CDI toolkit exists, Linux only, documented for ROCm; no
  statement on rendering. <https://github.com/ROCm/container-toolkit>
- **Mac GPU in Linux containers.** No path renders: Docker Desktop does not expose
  it, Podman with libkrun gives Vulkan compute only, and the request is still open
  in Apple's `container`.
  <https://github.com/podman-desktop/podman-desktop/blob/main/website/docs/podman/gpu.mdx>
- **Inspect and Harbor.** The five-verb sandbox interface; Harbor declares `cpus`,
  `memory_mb`, `gpus` and `gpu_types` per task.
  <https://inspect.aisi.org.uk/sandboxing.html> · <https://harborframework.com/docs/tasks>
- **Remote Docker over SSH.** Works through Docker contexts; file copy goes through
  the API; bind mounts are created on the daemon's host.
  <https://docs.docker.com/engine/storage/bind-mounts/>
- **Hosted sandboxes.** Modal and Daytona offer GPUs and are driven by an SDK; E2B
  has no GPU. <https://modal.com/docs/guide/sandbox>

## Not verified

- That the operator's Linux host has an RTX 3090, and its Docker version.
- That Godot 4.7.2 records a frame-by-frame movie on lavapipe without hanging.
- That Godot's web export is a usable shortcut to browser play.
- How a real Three.js scene with shadows performs under SwiftShader.
- How much of `bench_run.py` must change for validation to travel. The grader's
  tamper guard uses `git -C /app`, so a remote lane needs another mechanism, for
  example a hash of the grader.
- Requirements, licences and image sizes for Omniverse Kit and Isaac Sim.

## Open decisions

1. Does the web case ship an asset kit, or stay generated by code only?
2. Is realism judged by a vision model, by a person comparing pairs, or both?
3. Is the first remote piece validation only, as proposed here?
4. Which host is the GPU target, and is Docker over SSH acceptable there?

# 3D game cases: their own machine, a grader that drives the engine, and a Play tab

Some cases ask for more than code that passes tests: a 3D game a person can play.
These cases are aimed at frontier models, and they need a game engine. Installing
that engine in the runner every case uses would slow down every other run, so a 3D
case brings its own image, and every person can play what a run built.

The lane has three cases, each harder in a different way:

| Case | What it asks for | What makes it hard |
|---|---|---|
| [`chess3d-v1`](../benchmarks/chess3d-v1/README.md) | 3D chess with the mouse and an AI | exact rules, a search |
| [`racing3d-v1`](../benchmarks/racing3d-v1/README.md) | a racing game with physics, laps and AI rivals | physics, race rules, AI on a track it never saw |
| [`opencity3d-v1`](../benchmarks/opencity3d-v1/README.md) | an open city built from OpenStreetMap data, on foot and by car, with traffic | geometry from real data, collisions, traffic on a map it never saw |

A fourth case builds the same city for the browser instead of Godot:
[`opencity-web-v1`](../benchmarks/opencity-web-v1/README.md). It is covered in
[The web lane](#the-web-lane) below.

The decisions behind the lane are
[ADR-0078](adr/0078-a-case-can-name-its-own-machine.md) (own machine, Play tab) and
[ADR-0079](adr/0079-a-hard-case-is-paced-in-phases-and-cannot-read-its-grade.md)
(phases, isolation). A test holds every case with `category: game-3d` to both.

## What a case can declare

Three optional keys in `task.yaml`, stored in the case's metadata:

| Key | What it does |
|---|---|
| `runner_image` | The image the agent **and** the grader run in. Only the lab's own images (`harness-lab-<name>[:tag]`) are accepted. |
| `sandbox_image` | The image the Terminal, Desktop and Play tabs open in. |
| `play_command` | What the **Play** tab starts on its desktop, from the workspace copy at `/work`. One line. |
| `play_web` | The page the **Play** tab opens in the person's own browser, for a game built for the browser (`index.html`). A case declares `play_command` or `play_web`, never both ([ADR-0117](adr/0117-a-browser-game-is-played-in-a-page-with-no-origin.md)). |
| `entry_point` | What the prompt names as the entry point (`project.godot`); `main.py` when unset. |
| `phases` | One prompt file per phase after the first; each runs as its own step ([ADR-0079](adr/0079-a-hard-case-is-paced-in-phases-and-cannot-read-its-grade.md)). |
| `agent_hidden` | The case's grader, rubric and notes, masked out of the agent's container; validation still reads them. |

A case without these keys runs exactly as before. The agent and its grader share
one image on purpose: an agent that cannot launch the engine cannot test its own
work, and a grader in another image would judge the code against a toolchain the
agent never saw.

### How the case is told outside the lab

`benchmarks/<case>/share/` is optional and is not part of the case's version
([ADR-0124](adr/0124-a-comparison-is-shared-from-the-browser-that-shows-it.md)):

- `share.json`: `title` (with `{names}` where the models go), `request` (what was asked,
  as it reads after "the same request:") and `credit` (what a licence asks for). Each has
  `en` and `es`; a text missing in one language is not used.
- `route.js`, for a case with `play_web`: `harnessLabShare(async (film) => { … })`. Drive
  the game through the API the prompt asks for, then call `await film.still({en, es})`
  for a picture and `await film.frame()` for each frame of the video, at 30 per second.
  Set `film.frames` for the progress bar. `benchmarks/opencity-web-v1/share/route.js`
  is the example.

## The images

```bash
make images-3d
```

This builds `harness-lab-runner-godot` and `harness-lab-sandbox-godot` on top of the
shared runner and sandbox images. `make app-up` never builds them. Each adds Godot
4.7.2 (pinned) and a software OpenGL stack, about 230 MB.

Godot runs in two modes inside the runner:

- `godot --headless …` runs logic only: rules, physics and input. Under
  `--headless`, `RenderingServer.frame_post_draw` never fires, so nothing that reads
  pixels can run there.
- `godot-render …` runs Godot on a private virtual display (Xvfb) with Mesa
  llvmpipe. That gives a real OpenGL 3.3 context with no GPU, so screenshots and
  pixel checks work. The project must use the **Compatibility** renderer.

Both modes work inside the hardened validation lane: no network, every capability
dropped, 4 GB of memory. A third way to render, for pictures only, is described in
[the quality path](#the-quality-path-stills-and-a-flyover).

`make app-up` builds only the shared runner image. When a 3D case's image is missing,
it says so and names `make images-3d`.

If a case names an image that was not built, the run is refused before it is queued.
The worker reports which `harness-lab-*` images it has (`case_images_present`), and the
run preflight checks the case's `runner_image` against that list. The guided flows show
the refusal on the review screen, and **Create and launch** waits until the image is
built.

Before 2026-11-20, a missing image was caught only when the executor started, so the run
was queued and failed in its first second (chess3d-v1-K-015). That failure is recorded as
the lab's, not the agent's.

## The quality path: stills and a flyover

The cases are graded on the Compatibility renderer, and that does not change. The
runner image also carries a second way to render the same project, for one purpose:
pictures and a short movie that a person looks at. A continuation run that asks a
model to make a finished game look better is the intended use. The decision is
[ADR-0118](adr/0118-godot-is-graded-on-compatibility-and-forward-plus-is-for-stills-and-movies.md).

| Command | What it does |
|---|---|
| `godot-render-forward <godot args>` | Runs the project on Forward+ over Mesa lavapipe, a Vulkan driver that runs on the CPU. |
| `godot-movie OUT.mp4 FRAMES <godot args>` | Records `FRAMES` frames on Forward+, one by one, and encodes them to an H.264 mp4. |

Both override the renderer on the command line. `project.godot` keeps
`gl_compatibility`, so the grader's renderer check still passes.

Run from the project directory:

```bash
mkdir -p captures

# Stills: a lossless PNG per frame, captures/still00000000.png and so on.
# The --write-movie path is relative to the project, not to the shell.
godot-render-forward --path . --write-movie captures/still.png --fixed-fps 30 --quit-after 30

# A ten-second flyover at 30 frames per second.
godot-movie captures/flyover.mp4 300 --path .
```

`GODOT_MOVIE_FPS=60` changes the frame rate. `GODOT_MOVIE_RENDERER=godot-render`
records on Compatibility instead. To record a run you exported from the library,
start the same image on the export's directory:

```bash
docker run --rm --network none -e HOME=/tmp -v "$PWD:/work" -w /work \
    harness-lab-runner-godot:latest timeout 600 godot-movie captures/flyover.mp4 300 --path .
```

Always set a `timeout`. No recording hung in these measurements, but a renderer
that stalls would otherwise run until someone stops it.

The movie records what the game shows. For a flyover the project must move a
camera itself. Put that behind a user argument (`-- --flyover`), so a graded run
never sees it.

**What it costs.** Measured on 2026-12-16 at 1280x720, inside the hardened lane, on
an arm64 host with 12 CPUs. The scene is a probe with 100 boxes, a sun with shadows,
fog and glow.

| | Compatibility | Forward+ |
|---|---|---|
| Start-up | about 2 s | about 10 s |
| Per frame, fog and glow | 0.04 s | 0.05 s |
| Per frame, with SSAO, SSR and volumetric fog | 0.04 s; SSR and the fog are ignored | 0.08 s |
| Per frame, adding SDFGI, SSIL and MSAA 4x | not measured; SDFGI and SSIL are ignored | 0.29 s |
| `godot-movie`, 300 frames with SSAO, SSR and volumetric fog | 22 s without them | 62 s |

`godot-movie` costs about 0.2 s per frame on Forward+, because it also writes each
frame as a PNG and then encodes. Ten seconds of 720p video came to about 2 MB. The
PNG frames take about 170 KB each while the command runs and are removed at the end.
Godot can also write `.avi` (Motion JPEG) and `.ogv` (Theora) directly through
`--write-movie`. Neither plays in a browser.

The encoder is a static ffmpeg from the `imageio-ffmpeg` wheel, pinned. It adds
51 MB to the image on arm64. Debian's `ffmpeg` package would add 181 MB.

Three rules:

- **Graders never use this path.** Every check renders with `godot-render`. A test
  fails if a grader or a case command names `godot-render-forward` or `godot-movie`.
- **It is not play.** At 0.05 to 0.3 s per frame the Play tab would be a slide
  show. The Play tab stays on Compatibility.
- **The sky caveat depends on the renderer.** A `Sky` used for ambient light or
  reflections crashed `godot-render` in 1 of 10 starts of the probe, and never
  crashed Forward+ in 12. The project is still graded under `godot-render`, so
  turn that on only when
  `RenderingServer.get_current_rendering_method() == "forward_plus"`. Do the same
  for SSR, SSIL, SDFGI and volumetric fog: Compatibility ignores them and prints a
  warning for each.

A picture from this path and the graded run are two renders of one project. Say
which renderer made a picture when you show it.

## How a game is graded

The grader runs the agent's game instead of reading its code. In `chess3d-v1` it
works in two parts:

1. **Harvest (one command).** The harvest generates this run's probes from a seed
   derived from the run id. It copies the agent's project to a scratch directory,
   adds the lab's GDScript harvester, and runs it twice: once headless for the
   rules and once rendered for the scene. Every raw answer goes to
   `<workspace>/.lab-grade/`. The harvest judges nothing.
2. **One command per check.** Each check reads those answers and decides one
   behaviour against an independent reference, so `test_pass_rate` and per-step
   reward get one step per behaviour.

Three choices make this honest:

- **Probes are generated, never stored.** A workspace without its own repository is
  a directory of the lab's tree, and the runner needs the lab's `.git` to snapshot
  each step. Anything committed is therefore one `git show` away from the agent,
  however its working-tree copy is hidden. A probe seeded with the run id cannot be
  read from anywhere before the run starts.
- **The scene is driven through the screen.** The grader projects board squares to
  pixels with the scene's own camera, injects mouse events at those pixels, and
  reads the scene graph back. A board that renders correctly but ignores the mouse
  fails, and so does a click handler that hits the wrong square.
- **A failure is attributed to whoever caused it.** A missing project, a missing
  method or a crash inside the agent's code fails the checks that depend on it. A
  harvest that never ran, or a puzzle the lab could not generate, exits 124, which
  the validation lane records as inconclusive (ADR-0062).

Per-step reward points each command at each step's snapshot by rewriting the
workspace path. Because the answers live inside the workspace, every snapshot gets
its own harvest. This costs about a minute per step.

## Pacing: one phase per step

A frontier game is too much for one prompt to measure. A strong model builds it in
one long session and a weak one fails somewhere inside it, and in both cases the
per-step curve has a single point. A phased case gives the agent the whole contract
up front, so it knows the destination, then asks for one milestone per step:

- Phase 1 is the case prompt and ends with *stop when this phase is done*. Each later
  phase is a file under `phases/`.
- Every phase is stored with the contract appended, because each step is a fresh
  agent session. Under the `harness` variant it also carries the governance preamble,
  so the treatment applies to every phase, not only the first.
- The run cannot end itself before the last phase. A step that changes nothing still
  stops it.
- Order the phases like the rubric's ladder. The per-step reward then tells you which
  milestone each model reached and what each phase cost.

## What the agent cannot read

The agent's container never sees:

- `data/reference/`: every case's calibration solution;
- the case's `agent_hidden` paths: its grader, rubric and notes.

The validation lane sees both. Two things this does not cover:

- In a `lab_root` run, `memory/` and `docs/` are the treatment and stay readable, so
  never write how a case is graded there.
- A committed file is readable with `git show HEAD:…`, which is why probes are
  generated per run.

## Playing what a run built

On a run whose case declares a `play_command`, the run page shows a **Play** tab.
It opens a Linux desktop in the browser (noVNC) in the case's sandbox image, with
the game already running. If the game exits, a window shows the last lines of its
log and the command to relaunch it from the terminal underneath. The **Desktop** and
**Terminal** tabs open in the same image, so the engine is there too.

The desktop renders on the CPU. A board game or a light scene plays well; a heavy
scene will be slow. That limit comes from the GPU-less sandbox, not from the game.

**How to play is shown above the desktop.** Two sources sit side by side:

- The case's `play_guide` in `task.yaml`: the goal, the controls the contract asked
  for, and a couple of tips.
- **The keys the game really bound.** The grader reads the game's live `InputMap`
  during its harvest, because an agent may register keys in code rather than in
  `project.godot` (the racing K-001 build did), and the tab lists them. A build that
  bound other keys, or none, is shown as it is.

Click once inside the game window before using the keyboard: noVNC only passes keys
to a focused window.

The controls are part of the contract, not a suggestion. Every keyboard action names
its keys in the prompt, and `input_actions` fails a build that left them unbound:

- racing: W/S or arrows, A/D or arrows, R;
- city: WASD or arrows, Shift, E, Space to brake.

A person must be able to play what the agent built without reading its code.

## The web lane

[`opencity-web-v1`](../benchmarks/opencity-web-v1/README.md) asks for the open city
of `opencity3d-v1`, built for the browser with Three.js
([ADR-0116](adr/0116-a-3d-game-case-can-be-built-for-the-browser.md)). It exists
because the Godot games look plain and play slowly for two reasons: the CPU renderer,
and case rules that allow only generated boxes. The web lane removes both for new
cases and leaves the Godot instruments as they are.

What is different:

- **No image of its own.** The shared runner already has Playwright and Chromium,
  which renders WebGL 2 on the CPU (SwiftShader). There is no WebGPU there, so the
  game must run on `THREE.WebGLRenderer`.
- **A starter with materials.** Three.js r187 with its WebGL addons, and a kit of CC0
  assets under 10 MB: cars, a person, trees, street furniture, five PBR texture sets
  and an HDR sky. Every model gets the same kit. `own_code` requires the starter's
  files to be byte-identical in the workspace.
- **The same measurement.** 44 checks with the Godot case's names, thresholds and
  held-out map, ported to a Playwright harvester. The case README lists every check
  that had to change and why.
- **Looks are asked for, not scored.** The harvest saves five stills at full quality
  to `.lab-grade/captures/` for a person, or later a judge, to read. A
  `?quality=low` mode keeps the grader's own frames under 250 ms.
- **Played in your browser.** The Play tab serves a copy of the workspace from a
  hardened container and shows it in a sandboxed iframe, with a link to open it in
  its own tab. The page runs at the speed of your GPU. It has no origin of its own,
  so it cannot read the lab's cookies or storage, or call the lab's API
  ([ADR-0117](adr/0117-a-browser-game-is-played-in-a-page-with-no-origin.md)). Click
  the game once so it gets the keyboard.

Calibration on 2026-12-16: the starter alone scores 0/44, a weaker build with four
planted defects 37/44, and the reference 44/44 on five run ids. A harvest of the
reference takes about a minute.

To write another web case, the reusable pieces are `scripts/web_play_server.py` (the
one server for play, grading and the agent's own tests; the starter carries a
byte-identical copy as `tools/serve.py`), the `play_web` key, and two harvester
rules: a frame counts only when the page made a WebGL draw call, counted from an
init script the page cannot reach; and every check rebuilds the run's probes from
its run id, so answers planted in `.lab-grade` fail.

## Comparing models on a case

When a new model ships, open **Evaluate → Compare models**:

1. Pick the case.
2. Pick two to four models, each with the harness that runs it: `claude` for Claude
   models, `opencode` for local and gateway models.
3. Keep the shared settings: the prompt variant, the repetitions, and the steps
   (one per phase, from the case).

The page creates one experiment with an arm per model, every other setting shared,
and files it in the family `models-<case>`. That family's list holds every earlier
comparison on the case, so the new model is read next to the last one.

The experiment page shows, per model and per run, the checks passed after each
phase, the final grade, the cost and the time. That is the useful reading here:
almost no run passes all 40 checks, so a pass rate would read 0% for every model.

By default runs execute one at a time, and a phased game run can take an hour or
more, so three models take an afternoon. **Two at a time** puts one model on each of
two lanes. A Claude model then finishes, and can be played from its Play tab, while a
local model on opencode is still running. The trade-offs:

- your token quota is used twice as fast;
- two game containers need 8 GB together, and they share the CPU;
- two runs on the same local model take turns on its GPU.

The option is greyed out when the second lane's worker is not running. A local model
reports no cost; the table says so instead of showing US$0.00. [ADR-0082](adr/0082-models-are-compared-on-one-case-by-checks-not-pass-rate.md).

## When a run is cut before it finishes

A phased run takes an hour or more, so it is sometimes cut by something that
is not the model: a worker restart, a gateway that stops answering. A failed or
cancelled run offers two retries on its page (ADR-0083):

- **Continue from step N** keeps the phases that finished, with their time, cost
  and grade. It restores the workspace from the last finished phase's snapshot
  and runs only the phases after it. The tooltip says which phase it would
  restore, or why it cannot: no phase finished, every phase was used, or the
  case works on a cloned repository.
- **Retry from scratch** discards the attempt and runs every phase again under
  the same id.

Continue a run that was cut by infrastructure. Retry from scratch, or leave it
as it is, when the run stopped on its own terms: cut by its time budget, or
finished with checks failing. Those are the result.

## Writing the next case

Every case in the lane follows the same pattern:

1. **State a contract the grader can drive.** Use autoload singletons for state,
   node groups and metadata for what is on screen, and a world-to-screen function so
   the grader can click. Put every name the grader uses in the prompt.
2. **Generate held-out content from the run id:** tracks, positions, map tiles. For
   a real-world map, ship an OpenStreetMap extract and choose the held-out
   neighbourhood by seed.
3. **Judge against an independent reference.** For chess that is python-chess. For
   physics it is a recorded input sequence and tolerances, not a second
   implementation of the agent's game.
4. **Calibrate before trusting the case** (ADR-0057): an empty workspace, a plausible
   weaker build and a reference solution. Keep the reference in
   `data/reference/<case>/`, which is git-ignored.
5. **Keep the frame-time check an observation** (ADR-0073). The CPU renderer is
   consistent between runs and says nothing about a GPU.

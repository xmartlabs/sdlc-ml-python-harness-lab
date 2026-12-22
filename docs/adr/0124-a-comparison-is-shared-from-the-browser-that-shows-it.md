# ADR-0124: A comparison is shared from the browser that shows it

- **Status:** Accepted
- **Date:** 2026-12-22
- **Deciders:** Marcos Soto
- **Related:** [ADR-0060](0060-compare-can-ask-a-model-to-read-the-table.md),
  [ADR-0070](0070-the-interface-speaks-english-and-spanish.md),
  [ADR-0117](0117-a-browser-game-is-played-in-a-page-with-no-origin.md)

## Context

Compare is for the person who runs the lab. To tell others "we compared these two
models, and this is what they built", the operator copied numbers by hand and took
screenshots. They asked for a report to share: a PDF or a post, in the language they
pick, to paste in the network they pick, with no brand, and with a short video when
the case is a game.

A demo made by hand on 2026-12-22 (Opus 5.5 and Opus 5.6 on `opencity-web-v1`)
fixed what the report looks like. It also showed two problems:

- The stills a grader takes cannot be put side by side. Each run is graded on its own
  held-out map.
- Filming the game in the lab's containers, which have no GPU, was estimated at about
  25 minutes per run (6 s per frame). The same film on the computer's own graphics
  took about 25 s.

## Decision

1. **A Share page for 2 to 4 finished runs**, at `/advanced/compare/share`, reached
   from Compare and from a model comparison. It shows the report as it will be sent,
   and gives an image, a one-page PDF, a video and the text of a post. The report has
   its own language switch and carries no lab brand.
2. **Numbers come from the record; words can be edited.** `GET /api/compare/share`
   returns the numbers. The page writes a title, a summary and findings from them,
   and a finding is written only when the numbers alone say it. The person can change
   any sentence and any name, never a figure in the table. The report always says that it is one run of each; the
   post says it too, and there the person can remove it.
3. **The judge's score is left out.** It is a model's opinion, and a reader outside
   the lab cannot tell it from a check.
4. **The page warns before a doubtful number is published:** when more than the model
   changed, when the runs are from different cases, when a run has no checks, and
   when the final grade does not match the grade of the last step on the same files.
5. **The game is filmed in the operator's browser.** The web sandbox already serves
   the game there (ADR-0117). For a case with a film route, the sandbox's copy gets a
   second page: the game's own page with the lab's recorder and the route loaded
   first. It runs in the same kind of frame as Play, with no origin and no network,
   and sends pictures of its canvas. The page turns them into one H.264 video with
   the runs side by side. The files are made in the browser and are not stored.
6. **How a case is told lives in `benchmarks/<case>/share/`.** `share.json` holds its
   title, its request and its credit in both languages. `route.js` drives the game
   through the API its prompt asks for. They are not in `task.yaml` because that
   file's hash is the version of the case, and a new sentence must not separate its
   runs into two versions.

Two libraries are added to the frontend, both loaded only when a file is made:
`mediabunny` (MPL-2.0) for the video and `jspdf` (MIT) for the PDF.

## Alternatives

- **Film in the runner image.** Works on any host, but takes far longer, and it
  competes with runs for the CPU.
- **Drive the host's Chrome from the host helper (ADR-0114).** This is how the demo
  was made. It needs Playwright and Chrome on the host, and it widens a helper whose
  whole point is to do one thing.
- **Record the tab with `getDisplayMedia`.** It asks for permission every time, and a
  slow frame becomes a stutter. Here each frame waits until it is drawn.

## Consequences

- Any comparison can be shared as numbers. A video needs a route, written once per
  game; `opencity-web-v1` has one. The Godot games run in a container's desktop, so
  their pictures are added by hand for now.
- The film shows the game's canvas only. What a game draws in HTML on top (a minimap,
  key hints) is not in it, so a credit that a licence asks for goes in `share.json`
  and is written on the image, the PDF and the video.
- The recorder runs beside code a model wrote. The page takes only JPEG pictures and
  short captions from it, with limits on size and number. The worker writes the film
  page without following any link the model left in its workspace.
- The tab has to stay in view while it films. A browser stops drawing a hidden one.

## Observed outcome

Checked on 2026-12-22 on an isolated lab with copies of K-003 and K-005: both games
filmed and the video ready 28 s after the click (1920x618, 30 fps, 8 s, 9 MB, H.264),
in Chrome on an M-series Mac. The page flagged K-003, whose final grade was taken while
the computer slept. Safari and Firefox were not tried.

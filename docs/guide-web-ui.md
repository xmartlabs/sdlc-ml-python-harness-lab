# Web UI guide — Agentic Harness Lab

The local web app (Vite on `http://localhost:5173`, FastAPI + Celery behind it)
is the operator surface for the lab: launch benchmark runs, watch them execute in
isolated containers, score them, and compare harnesses and models. This guide
walks the end-to-end flow and what each screen does.

Start it with `make app-up` (brings up api + worker + redis + frontend).

> **This is the screen-by-screen reference.** To get something done — make a case,
> run a comparison, read a result, audit a repository, take a skill home — start at
> [docs/README.md](README.md): six one-page journeys that send you here when you need
> the detail.

## The core loop

```
pick a Case → choose model + harness + prompt → Create run
   → watch it execute (logs stream live)
   → it finishes: a case with validation commands scores itself;
     one with only a rubric is LLM-judged
   → Compare runs across models / conditions
```

The LLM judge, the audit and the other in-process LLM calls go through one
transport: the AI gateway when `GATEWAY_BASE_URL` + `GATEWAY_TOKEN` are set,
otherwise the Claude Code CLI with a Claude credential
([ADR-0043](adr/0043-one-llm-transport-gateway-first-claude-cli-second.md)).

Everything the web app runs also has a CLI equivalent (`make bench-run …`); the
form shows the equivalent command as a reference. The web lane and the CLI are
two front-ends over the same runner (`scripts/bench_run.py`).

That loop is one run at a time. A *comparison* needs more than one, and a comparison
you intend to act on needs a design — which is what the next section is about.

```
state a question → declare the arms → launch N repetitions
   → read the deltas and the case matrix
   → record a finding → test it with another experiment
```

## Five ways to use the lab

The screens below document *what each one does*. This section is the other half:
**which job you are doing**, and which screens that job touches.

The lab distinguishes four modes ([ADR-0028](adr/0028-evaluation-modes.md),
[ADR-0040](adr/0040-subject-validation-mode.md)), and they are not labels — each
one fixes a different set of factors and therefore licenses a different kind of
conclusion. An experiment declares its mode, and the lab **refuses a design the
mode cannot answer**.

| | **Mode A** — Harness evaluation | **Mode B** — Cross-repo | **Mode C** — Discovery | **Mode D** — Subject validation |
|---|---|---|---|---|
| **Question** | Does this change to the harness cause a better outcome? | Does the harness work outside the repo it was designed in? | How does this team work with agents? | Does the tool I built work reliably when an agent drives it? |
| **Held fixed** | repo, case, model | harness, model, task family | — | the subject, the case, the repo |
| **Varied** | the harness | the repository | — | harness and model |
| **Licenses** | a causal claim, with repetitions | where it holds and where it degrades | nothing — **exploratory evidence, not experimental evidence** | a pass rate **per arm** |
| **Never** | pool across repos | pool across repos | present as a measurement | pool across arms, or say anything about the harness |

### Mode A — did our change help?

The everyday question: a new skill, a rule, a prompt, a harness version.

1. **Experiments** → create one with mode `harness_evaluation`, your cases, and two
   conditions: a `control` (today's setup) and a `treatment` (the change).
2. Launch it with 2 repetitions for a judgement, 5 for a validation. Agents are
   stochastic; one trial per arm cannot tell a real difference from run-to-run
   variance, and the screen labels a single repetition as exploratory.
3. Read the **experiment detail**: the condition table, the deltas, and — most
   usefully — the **case matrix**, which shows *where* the treatment helped.

The lab will reject the design if it varies the model or the repository as well:
whatever difference you measured could not be attributed to the harness.

### Mode B — does it travel?

1. **Repositories** → register the repos you want to cover.
2. **Experiments** → mode `cross_repo`, one condition per repository, everything else
   identical.
3. Read the result **per repository**. A mean across three codebases is not a
   measurement of anything — they are not equivalent conditions. What you legitimately
   learn is which repos the harness holds up in and which properties break it.

### Mode C — what can we learn from this repo?

No control, no causal claim. You are looking, not proving. Outputs are **findings**,
and everything they produce is labelled exploratory until an experiment tests it.

### Mode D — does my tool work?

The question most people arrive with, and the only one that needs nothing set up
first. You built something — an agent behind an API, an MCP server, a service
wrapper — and a skill that drives it. **Home → Validate your tool** walks it through
five gated steps: stage the skill, declare the subject and **an executable
validation command** (a hard block, because without one the runs execute and
report nothing), pick harness/model arms with no control role, watch the runs and
open a sandbox, and read **one pass rate per arm**.

Nothing is ablated, so the result says nothing about the harness. The sentence it
licenses is "this subject passed N of M under `<harness>`/`<model>`", and it never
adds the arms together. Lane C of
[guide-skill-validation.md](guide-skill-validation.md) is the walkthrough.

### Mode E — does a stronger model need less harness?

**Home → Does a stronger model need less harness?** (or **Evaluate → Harness x
model**) builds a full grid: every harness level on every model. Pick cases — ones the
smallest model does not already pass without a harness — and models, listed smallest
first, current generation before previous. The harness levels form a nested ladder:
**no harness** (governance masked), **governance only** (rules on, every skill off) and
**full harness**; untick the middle rung for a two-level grid. Models the configured
gateway does not serve are marked before launch, and the form states the run count.

The experiment page shows a **Harness x model** panel instead of a comparison:

- each cell's pass rate, with cost per resolved task;
- the harness effect per model with its 95% interval;
- the interaction — how the effect changes from the first model to the last — with
  its interval and one sentence of reading.

The change is called *established* only when its interval excludes zero **and** at
least three cases were scored in every cell; the cases, not the repetitions, are the
unit of evidence. The interaction's interval is conservative by construction and can
extend past what the design could reach.
See [ADR-0066](adr/0066-harness-and-model-vary-together-only-in-a-full-grid.md).

When the cases carry `tier:<name>` tags, a **Capability frontier** panel follows: per
arm, the highest tier done reliably (ADR-0069). A tier with fewer than four cases cannot
be established; the panel says so above the table and marks the frontier the runs so
far point to with a **?** — see [Small models](guide-small-models.md).

## Auditing someone else's repository — worked example

This is the flow that spans everything above: take a repository you did not write,
find out how an agent behaves in it, and turn what you see into something testable.
It has two halves — a **one-time setup** that ends with an experiment queued against
the repository, and a **workbench** you come back to afterwards.

### Setup: Audit a repository (four steps, once)

**1. Point at the repository.** The step opens a folder picker on the directory the lab
sits in. Each row is one folder: click it to open it, and the folders that are git
repositories say so — a branch icon, a `git` badge, and the **Audit this folder** button
sitting on the row itself, so choosing one is a single click rather than "open it, then
find the button". The breadcrumb above the list says where you are and every step in it
is a jump back; **Up one level** goes back one, and at the top it says so instead of
offering a dead button.

That one press registers the repository — the folder's own `origin` and branch supply the
URL and the ref — copies it into `data/checkouts/` and freezes it at the commit it is on.

For a repository that is not on this machine yet, register it with the form below the
picker and clone it yourself: the lab shows the exact `git clone` command with the
destination filled in, you paste it into your own terminal where your ssh keys and tokens
already work, and it watches for the clone, reports its HEAD, and you press **Pin this
commit**.

Either way the lab never contacts the remote and never asks for a credential (ADR-0042,
[ADR-0045](adr/0045-a-checkout-the-lab-can-be-given-not-only-watched.md)). Everything
downstream reads your local checkout at the pinned commit. `git pull` moves nothing until you press **Re-pin to HEAD**:
that is what lets two experiments a week apart compare agents rather than a moving
branch.

**2. Harness audit.** Press **Generate the audit**. The lab reads the tree at the
pinned commit — rules files, the opening of every skill and agent, commands, the hooks
in `.claude/settings.json`, pre-commit, CI, Makefile targets, build manifests, README —
and the auditor model writes a short report with fixed sections: a summary ("this
repository ships a harness made of…"), the harness parts and what each is worth, the
language and toolchain, the standards its rules impose, the gaps, and three to five
use cases with a validation hint each
([ADR-0054](adr/0054-a-repository-is-audited-before-the-lab-runs-anything-on-it.md)).
It runs in the worker like every other LLM reading and uses `AUDITOR_MODEL` when set.

The callout under the report is the lab's, not the model's, and it decides where the
wizard goes:

| Verdict | Decided from | What happens |
|---|---|---|
| **The lab cannot run cases here** | No Python or Node ecosystem detected — by marker file, or by which extensions dominate the tree (a mostly-`.cbl` repository is named as COBOL) | The audit ends. No continue button. |
| **No harness to evaluate** | Nothing written for an agent: no rules file, skills, agents, commands or hooks. CI and pre-commit do not count. | The primary flow ends; one secondary button continues, to compare the repository against the lab harness. |
| **Can be evaluated here** | Supported runtime and a harness present | **Choose or create a case →** |

Each proposed use case has **Draft this as a case**, which pre-fills the next step's AI
draft with it. Below the report, the deterministic readiness checklist and the gate
check are still there: rules files, skills, agents, CI, ADRs, the validation gate
inferred from the repository's own files — which you can **adopt** in one press.
Everything there is *detected*; what the lab could not observe says "Not detected".

Then press **Run gate check**. It provisions the pinned commit in the runner image,
runs the repository's setup and its own validation commands, and stops — no agent, no
prompt, no model. Without it a red run is ambiguous between "the agent failed" and
"this repository does not build here", which look identical and mean opposite things.
A green gate check is what makes every later failure a fact about the agent.

A gate check that could not run its suite reports **no se pudo medir**, not a red
suite: "your tests fail" and "we could not run your tests" are different claims, and
only one of them is about the repository.

**3. One case.** Four ways to get one, all storing the case against this repository;
every case created or selected here is ticked for the experiment in step 4:

| Source | When to use it |
|---|---|
| **AI draft** | Fastest. The assistant reads your checkout — README, layout, the repo's own rules file, its adopted gate — and drafts a task that repository plausibly gets asked for. |
| **From history** | Mines commits that changed source **and** its tests together: tasks the team performs and already knows how to verify. |
| **By hand** | You know exactly what you want measured. |
| **Existing case** | Reuse a case already in the catalog against this repository. |

> Running `build a Tetris clone` against a payments API measures nothing. This step is
> what makes everything after it interpretable.

**Freeze the case and its rubric before running anything.** A case edited after seeing
results is not a measurement. A derived candidate carries the commit it came from,
which is what lets you show later that the case predates the results.

**4. Run an experiment.** Tick the cases (the ones from step 3 plus any from the
catalog), pick the repetitions, and choose the comparison:

- **This repository only — one arm.** A subject validation with no control: does the
  case pass here at all?
- **This repository vs the lab harness (ml-python-base).** A harness evaluation:
  `native` (the repository's own governance, nothing injected) against `injected` (the
  lab's harness materialised into the same workspace at the same commit). The only
  thing that varies is the harness.

A `bare` arm is not on offer: it is a masked lab container and cannot be put inside
somebody else's repository (ADR-0049). Pick the **Harness** and its **Executor model**
from the menus: `claude` and `codex` list their own CLI's model names and offer
*CLI default*, which needs no configuration at all, while `opencode` opens the
three-tier picker (source → provider → model) used everywhere else and starts on the
gateway's default. Switching the harness clears the model, because the two menus name
different things and a model carried across would name one the new harness cannot
reach. **Create and launch** queues the runs and links to the experiment.

### Workbench: the repository's own page

**Repositories → the repository** now has everything in one place: its **Checkout**
(re-pin, dirty-tree warnings), its **Readiness** and gate check, its **Cases** library,
its **Experiments**, and its **Report**.

The Experiments tab offers the two comparisons worth making, each with the checkout and
commit already fixed so the only thing varying is the harness:

- **Native vs native + skills** — same repository, same cases; the treatment arm gets
  the skills you pick. Leave **Enforce skill use** on when you are evaluating one
  specific skill: without it the arm measures the skill's *availability*, not its use
  (ADR-0041). Turn it off when the question is which skills an agent reaches for
  unasked.
- **Native vs the lab harness** — `native` against `injected`. This answers the
  question a client actually asks:

  > What does your harness add over how we already work?

  Injection copies the lab's skills, agents, adapter file and governance documents into
  the clone before the baseline commit — so they never appear in the agent's own diff.
  If their repo already ships a `CLAUDE.md`, it is displaced to `CLAUDE.md.native.bak`
  and the collision is recorded in the run's manifest: replacing a team's governance
  changes the thing being measured, so it is never silent.

**Read the runs.** The **Scores** panel separates facts (a command exited) from
observations (parsed from artifacts) from judgements (a model's opinion). The audit
reads **their** governance for a `native` run, not the lab's — so its rule-adherence
findings are about the rules the agent was actually given.

**Turn what you saw into claims.** Findings → record what the runs showed, with the run
ids as evidence, a recommendation, and the intervention that would implement it.
**Draft experiment** turns a finding into a design to review. A finding citing no runs
is labelled an observation; a finding an experiment **refuted** keeps its record.

The **Report** tab assembles all of it — the pinned commit, the gate check, the case
library, the experiments with their caveats, the accepted findings — as markdown you
can download and hand over.

```
Clone → Pin → Gate check → Case → Experiment → Finding → Report
```

**What this does not do.** The lab observes how an agent behaves in a repository; it
is not a static code-quality audit. What you can say afterwards is how *agent-ready*
the repo is and where an agent trips over it — missing tests, no lint gate, absent
conventions — each claim linked to runs. That is a stronger deliverable than a
scorecard, and a narrower one than it might be mistaken for.

## Where things live

The navigation is grouped by **capability** — what you came to try — in seven
entries ([ADR-0090](adr/0090-the-navigation-is-grouped-by-capability.md)). Each
entry opens a **hub**: a board of cards that say what a capability does, whether
it is **In the UI**, **Terminal only** or **To build**, and where it lives. No
screen moved: every route below answers as it always did, the old flat paths
still redirect, and an entry stays highlighted while you are inside any screen
it owns.

| Entry | Hub | Screens it reaches |
|---|---|---|
| **Home** | `/` | showcase of real runs (each opens a flow), five doors, the loop, first journeys, what needs attention |
| **Models** | `/models` | Compare models, Harness × model, Tune your local model, Local results |
| **Harness & skills** | `/harness` | the two profiles and the latest pruning verdict (live); New evaluation; Skills |
| **Benchmarks** | `/benchmarks` | Cases, grouped by family (SWE-bench, healthtech, 3D games, security, web, build, yours) |
| **Local model** | `/local/tune` | Tune your local model (server setup, tests, then OpenCode on a real case or on your code), Local results ([guide](guide-local-models.md)) |
| **Ad hoc tasks** | `/adhoc` | your folder + a prompt → run, review, apply or undo, compare runs by model ([guide](guide-adhoc-tasks.md)) |
| **Results** | `/results` | Experiments, Runs, Ranking, Findings, Compare, Improvements |
| **Library** | `/library` | runs you keep: never purged, ready to play, continue or export ([ADR-0112](adr/0112-runs-worth-keeping-live-in-a-library.md)) |
| **System** | `/system` | Settings, Health, Storage, Guide |

### Guided flows

Most of what people come to try starts from a guided flow, at `/flows/<name>`
([ADR-0093](adr/0093-the-lab-is-driven-by-guided-flows.md)). Each one asks one question
per step, answered with buttons, and keeps the long explanation behind an ⓘ. A flow
diagram beside it lights up what you chose and marks the next step. Click a lit node,
or an answer in the trail, to go back.

| Flow | You choose | It creates |
|---|---|---|
| **Models and harness** → *Models* | case → Model 1 → Model 2 (optional) → harness level (full, minimal, none) → repetitions | a Compare-models experiment (family `models-<case>`); one model alone is a one-arm probe |
| **Models and harness** → *Harness levels* | case (3D included) → agent and model → levels (none, minimal, full) → repetitions | one A/B per adjacent level pair, in one family, each with a verdict |
| **Skills** → *Try a skill* | where the skill comes from → skill → base (minimal, full, both) → case → model → repetitions | one A/B per base, in one family ([ADR-0092](adr/0092-a-skill-is-trialled-on-a-chosen-base-and-improved-in-a-loop.md)) |
| **Skills** → *Improve a skill* | skill → an experiment that used it → LLM audit → review the v2 draft → stage it → v1 vs v2 | a refine experiment |
| **Metrics** | compare runs · what to improve · what we measure | nothing: it reads |

Two doors each hold two branches, because each pair asks one kind of question.

- **Models and harness** asks first *What do you compare?*: models (at a harness level
  you pick) or harness levels (on one model).
- **Skills** asks first *Try a skill* or *Improve a skill*.

The old routes `/flows/harness` and `/flows/improve` still work: they land on the
matching branch and keep `?case=` and `?skill=`.

Every **Which case?** step shelves its cards by kind of case, each shelf with a
heading, a count and one line on what it holds. The shelf comes from the case's tags
(`frontend/src/caseGroups.mjs`), never from a stored field, and only changes the layout.
The first rule that matches wins:

| Shelf | Tags | Today |
|---|---|---|
| **Healthtech** | `healthcare`, unless `frontend` or `browser` | the clinic ladder, the intake ladder, `sbar-prep-v1`, `healthbench-consensus-v1` |
| **Code** | none of the below; SWE-bench instances too | build, fix, frontend and security-fix cases |
| **Review & audit** | `code-review` or `audit` | `pr-review-v1`, `security-audit-v1` |
| **3D games** | `3d` or `godot` | `chess3d-v1`, `racing3d-v1`, `opencity3d-v1` |
| **Gameplay** | `play` | a case where the model plays a fixed game (`racing-play-v1`) |

Empty shelves are hidden, and a step with a single shelf stays one flat grid. A new
case lands on the right shelf by its tags alone; tag it `play` if the model plays a game.
`healthcare` is checked first, so a patient interview the model plays sits with the
other healthtech cases rather than with the games. The shelves are listed in the step
in the order Code, Review & audit, 3D games, Gameplay, Healthtech.

The last step always shows **arms, runs, estimated cost and time**, and only then
**Create and launch (N runs)**:

- The estimate is the lab's median for that case and model. With no measured run it
  shows "—".
- Repetitions are a stepper from 1 to 10.
- **Create and launch** queues the runs. It passes the same preflight as the Experiments
  page, so a run that cannot start is refused before anything is queued. **Create only**
  leaves the experiment in Experiments to launch later.

Every model step works the same way: pick the **agent** (`opencode`, `claude`, `codex`,
`gemini`), then one of **its** models.

- Each agent tab says whether it can run now. Sign codex and gemini in under
  System → Agent CLIs.
- Under opencode, choose **Local** or **Through the gateway**, then a vendor.
- A model the run would be refused for, such as a Claude model with no gateway card,
  shows disabled with the reason.
- On the **claude** tab, a row sets the **reasoning effort** (`--effort`): Default, low,
  medium, high, xhigh or max. Pick it before the model. The same model at two efforts
  makes a valid pair to compare.

**Runs** are one click away from every page: the pill at the top shows how many are
active, and **Runs** and **Metrics** sit under *Lab* in the sidebar.

### The Home showcase

Home opens with a rotating banner of real runs: the racing3d car → kart
continuation, chess3d across models, OpenCity as the player and the grader see
it, and a replay of an agent-containment run. Hovering or focusing it holds the
slide, **Pause** stops it, and `prefers-reduced-motion` starts it paused.

To feature another run, add its media to `frontend/public/showcase/` and one
entry to `frontend/src/showcase.ts` (copy in both languages, the run id as
`source`). Keep clips short (≤ 12 s, ≤ 1 MB, no audio). A 3D run's grader
already saves screenshots in `data/runs/<id>/workspace/.lab-grade/shots/`.

### Trying a skill from the UI

**Skills → Catalog** marks each governed skill as *in minimal* or *optional*.
On an optional one, **Try on top of minimal** opens the **Try** tab with it
selected: pick the cases it targets plus one general case, a model and the
repetitions, then **Create trial**. That calls `POST /api/experiments/skill-trial`,
which builds the same two-arm experiment as `make add-skill-trial`
([ADR-0089](adr/0089-a-profile-grows-one-trialled-skill-at-a-time.md)) and
**does not launch it** — the link takes you to the experiment, where the usual
launch form and preflight run.

### Look and feel

The UI follows the Xmartlabs brand (`xmartlabs-branding` skill): Outfit for
text, Space Grotesk for headings, XL Pink as the single accent, and a dark
theme grounded in XL Dark. Everything visual lives in `frontend/src/styles.css`
as tokens and shared classes; pages do not carry `style={{}}` attributes. The
classes that every wizard shares:

| Class | What it is | Rule of thumb |
|---|---|---|
| `.stepper` | the numbered progress pills | `--done` (green index), `--current` (accent), disabled = not reached yet |
| `.pick-list` | a list of selectable rows | rows are full-width; the selected row tints (`accent-soft`) rather than fills, so its description stays readable |
| `.checkbox` | a checkbox or radio with its label | the control sits on the left; the base text-field sizing does not apply to it |
| `.tab-bar` / `.tab` | content switches | `.tab-bar--inline` when it sits next to a panel title |
| `.primary` / `.secondary` / `.ghost` / `.button-link` | actions, in descending weight | all lay out as `inline-flex`, so an icon aligns with the label |
| `.callout` (`--ok`, `--warning`, `--danger`) | inline notices | keep the icon as the first child |
| `.assist-card` | an optional AI helper inside a form | accent border, never a required field |

Icons come from `frontend/src/components/icons.tsx` (inline Lucide geometry),
never from emoji or text glyphs: emoji ignore the theme and render differently
on every platform.

### Language

The **EN | ES** switch under the brand at the top of the sidebar (and in **Settings → Appearance**)
sets the interface language; the browser remembers it, and a first visit follows the
browser's language. Every component keeps its strings beside its markup:

```tsx
const MESSAGES = defineMessages({
  en: { title: "Experiments", runs: (count: number) => `${count} runs` },
  es: { title: "Experimentos", runs: (count: number) => `${count} corridas` }
});
const m = useMessages(MESSAGES); // inside the component
```

The Spanish block is type-checked against the English one, so a string added in one
language only fails `make check-frontend`. Strings that take values are functions, so
each language owns its word order; helpers outside a component read
`pickMessages(MESSAGES)` at call time, never at module load. Use the glossary in
[ADR-0070](adr/0070-the-interface-speaks-english-and-spanish.md) for every term of the
method. Text the backend composes — verdicts, readings, reasons, check results — and
these guides stay in English for now.

To check a change without opening a browser, screenshot the dev server headlessly:

```sh
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new \
  --window-size=1440,1400 --screenshot=out.png http://localhost:5173/evaluate/subject
```

## Screens

### Home — what do you want to try today?

The landing page opens with the [showcase](#the-home-showcase) of real runs, then
five doors — **Models and harness**, **Skills**, **Metrics**, **Benchmarks**,
**Local model** — each opening its flow or page. *Your repo* is not a door
([ADR-0099](adr/0099-a-local-model-is-a-door-of-its-own.md)): its hub still answers at
`/your-repo`. The sidebar reaches a repository through **Repo check**
([ADR-0115](adr/0115-a-repository-checkup-comes-before-the-audits-decisions.md)), and
Home through the **Start in 30 seconds** band and the *Your team's repo* journey. Below them: the **Start in 30 seconds** band
(`make harness-check REPO=<path>` and the [demo guide](demo-guide.md)), the lab's
loop as a diagram, four first journeys by what you have (a local model, a new
skill, a new frontier model, your team's repo), what the lab will and will not
tell you (it measures harnesses and workflows, never people), and the six guide
journeys — shown always, not only on a fresh lab.

The five evaluation modes sit under **Evaluation modes, in detail**. Each card
states the question it can answer, what it holds fixed, what it varies, and what
it is **not** allowed to claim — so the choice of mode happens before any data is
collected rather than after.

- **Validate your tool** → the five-step subject-validation wizard. First because
  it is the only door that opens on a fresh instance — no repository needed — and
  it leaves behind what the other two consume: a staged skill and a case with a
  real validation command.
- **Evaluate a harness change** → the wizard at **Evaluate → New evaluation**.
- **Does a stronger model need less harness?** → **Evaluate → Harness x model**, the
  full harness x model grid (Mode E below).
- **Audit a repository** → the three-step setup, then the repository's own page.

Cross-repo evaluation keeps its mode but not its card: it needs two registered
repositories, so its entry point lives on **Evidence → Repositories** and appears
exactly when the second repository does.

The **Validated runs passing** figure lower down pools every case, model, harness
and arm in the window. It is labelled as such because it is a sign of activity, not
an experiment result — the composite the lab refuses everywhere else.

Below the cards, **What needs attention?** lists only what someone can act on —
regressed cases, suggested findings waiting for review, findings with nothing
testing them, finished runs with no scores, failed experiment arms, experiments
below five repetitions, repositories with no validation gate. Every item carries
its own way in. When there is nothing to do it says so instead of filling the
space.

Under that, an **evidence summary** of six figures, each with its denominator. The
full leaderboard, the model and prompt filters and the official SWE reference rows
moved to **Advanced → Benchmarks**: a home page should answer *what should I do
next*, not *what data exists in the system*.

### New evaluation — the wizard for Modes A and B

**Where the cases run** is the first choice, and it decides which loop you are in:

- **This lab** (the default) — the harness under test is the lab's own governance,
  the synced `ml-python-base` release. This is the continuous-improvement loop the
  lab was built around: change a skill, measure it, cut a release, re-measure. No
  target repository is involved, and none is asked for.
- **An external repository** — the agent works inside someone else's codebase,
  cloned fresh per run. Only here does *Governance source* (`native` vs `injected`)
  mean anything, because only here are there two governance surfaces to compare;
  inside the lab that factor is disabled and says why.

The rest of the form is built so it cannot express a design the lab would refuse.
One factor varies at a time — one or **several** skills (several are tested as a
bundle: a win belongs to the bundle, not to any single member) — everything else
is pinned across the arms, and in cross-repo mode each repository becomes its own
arm and the results stay separated.

#### The factors, and what each one can claim

The harness is four things at once — a governance body (`CLAUDE.md`, the
SessionStart hook, the subagents, `.github/`, `memory/`), a skill catalog, a
prompt preamble that directs the agent through them, and an activation block
that asks for the skills outright. **Full harness** moves all four together;
the other factors move one.

| Factor | Control → treatment | What a difference can be attributed to |
|---|---|---|
| **Full harness** | bare → everything | the harness as a unit, not to any part |
| **Governance body** | bare → rulebook only, skills hidden on both arms | the governance body alone |
| **Add / Remove skills** | catalog without → with the skill(s) | the skills, on top of a governed agent |
| **Harness prompt** | plain prompt → governed prompt, catalog on both arms | the preamble's wording |
| **Activation** | catalog available → catalog also asked for | being told to use it (ADR-0041) |
| **Governance source** | the repo's own setup → the lab's injected | *external repository only* |

Inside *This lab*, the control arm of **Full harness** and of **Governance body**
is genuinely bare: it runs in an empty workspace with the lab's governance masked
inside the runner container — no `CLAUDE.md`, no hooks, no subagents, no
`.github/`, no MCP servers, and no skills
([ADR-0049](adr/0049-a-bare-arm-is-a-masked-runner-not-a-lab-root-run.md)). It
needs the Docker backend; on the host lane there is nothing to mask with and the
run is refused rather than recorded as a condition it does not have.

The prompt pair comes from the case's own two variants — `default` (the task, and
nothing about the harness) and `harness` (the same task body with
`benchmarks/_harness_preamble.md` prepended), or `swe_default`→`swe_harness` for
imported SWE-bench instances
([ADR-0047](adr/0047-a-case-exposes-two-prompt-variants-the-task-and-the-task-plus-the-harness.md)).
`prompt_variant` is a first-class condition axis for exactly this reason.

Setting **both arms to the same prompt** on *Full harness* is allowed and narrows
the claim to "the governance body plus the catalog, with the wording held fixed".
It is refused only when the arms would be genuinely identical.

**The ladder.** Reading the four single-factor experiments together is what
answers *how much* each part contributes. `make ladder MODEL=<model>` creates
them as one **family** — bare → governance → +skills → +harness prompt →
+activation, each rung's control identical to the previous rung's treatment — and
the experiments list filters by family
([ADR-0051](adr/0051-the-harness-ladder-is-one-family-of-single-factor-experiments.md)).
Rung 2 will report *the treatment never happened* when the agent opens no skill:
that is the rung's finding, not a broken experiment, and it is why rung 4 exists.

A rung is one **(harness CLI, model)** pair. The value of a harness is a function
of the model: a small local model may lean on a rulebook that a capable one
ignores, so a ladder on Haiku and a ladder on a 7B model are two measurements and
are never compared to each other.

**Ask the agent to use the harness** appears under the prompt pair whenever the
factor is *Full harness*, and is **on by default** — as is *Enforce skill use* for
*Add skills*. Both default on because the treatment there is a skill the arm already
has, and an arm that never invokes it measured availability
([ADR-0046](adr/0046-an-experiment-reports-validity-before-it-reports-a-verdict.md)).
Turn it off only to ask the different question: whether the agent reaches for the
skills unprompted. *Remove skills* leaves it off, since its treatment is removal. A prompt written in this UI says nothing about
governance, so the full-harness arm may never open a skill and the pair would
measure only what sat on disk. On *Full harness* the skill grid also starts with
the **whole catalog selected** — what that factor names is the catalog, and an
activation block built from an empty selection is empty, which is how a
full-harness arm reached its runs with `skills_invoke: []` and invoked none of
its skills. Untick individual skills to narrow the block. The selection is named in an
activation block at the start of every step of that arm (`skills_invoke`,
[ADR-0041](adr/0041-a-skill-under-test-is-invoked-not-just-available.md)). The
bare arm never receives it — it cannot see those skills at all, and a run told
to invoke a skill it cannot see is refused at preflight. "Add skills" offers the *staged* catalog and
"Remove skills" the *governed* one, because that is what `skills_extra` and
`skills_disabled` each accept.

**Enforce skill use** sits under the skill list for both factors. Off, the
selected skills are only *available* to the arm that has them, and the agent
opens them only when the case or the skill's own triggers call for it — the
test of "does it reach for them unasked", the right one for a whole harness of
skills. On, that arm is also told at the start of every step to invoke them and
follow them (`skills_invoke`, ADR-0041) — the test of "does it help when asked
for", the usual one for a single skill. It applies to the whole selection: a
multi-selection is either all asked for or all left to the agent. Whichever you
choose, every run records `skill_invoked` and `skill_invocations`, and an arm
that never opened its skills gets that said at the top of its verdict.

**How it runs** carries the classic run form's own controls — the three-tier
model picker, the harness, the prompt variant, the step budget, dry run — so the
wizard is the whole journey. The prompt pickers — the shared one here and the
bare/governed pair under **What varies** — offer only the variants *every*
selected case declares, not the union: an experiment runs one design across all
of its cases, so a variant only some of them define would hand the rest an empty
prompt and the launch would be refused (ADR-0059). Selecting cases from two
prompt families — a hand-written lab case and a SWE-bench instance, say — leaves
nothing in common, and the form blocks creation and names the families instead.
**Create & launch runs** queues arms × cases × repetitions in one step;
*Create without launching* leaves a draft the experiment page can launch later. The panel at
the bottom shows the exact arms about to be created, and lists what is blocking
creation until nothing is.

**Check config** runs the same creation preflight as the classic form, and it
checks the *shared* configuration only — case, models, harness, budget — never
the per-arm prompts or skills. So a green "Ready" is withheld while anything is
blocking creation, where it would otherwise read as permission to launch; a
refusal is always shown, since it carries a reason the blockers cannot. Editing
anything that shapes the arms voids the verdict, which describes only the
configuration that produced it.

Repetitions are chosen from three named levels — **1 (exploratory)**,
**2 (judgement)**, **5 (validation)**. A single repetition gets no directional
headline however large the difference looks.

The experiment's id is derived from the question. Asking the same question
again — the usual case being *the same comparison, run on a different harness* —
does not collide: the wizard files the new experiment under the next free id
(`does-x-improve-outcomes-2`) and says so, leaving the earlier experiment and its
runs untouched.

Ticking **Use the regression suite** replaces the case picker with a suite's own
declared design — its canonical cases and its per-case repetition counts
([ADR-0037](adr/0037-regression-suite-produces-experiments.md)). What comes back is
an ordinary harness-evaluation experiment, read through the same case matrix. This
is how a harness release is validated: previous version vs new, over the suite,
producing **fixed / broken / unchanged**.

### Repo check
**Repo check** (`/evaluate/checkup`, in the sidebar) shows what to improve in a
repository's agent harness: its rules files, skills, hooks, permissions and tools
([ADR-0115](adr/0115-a-repository-checkup-comes-before-the-audits-decisions.md)). It is
decided by code. It calls no model, starts no run and costs nothing.

1. **Pick the repository.** The page lists the registered ones. *Point at another
   repository* opens the audit's first step, where you pick a folder and the lab
   freezes it at a commit.
2. **Read the result.** The headline counts what is fine and what to improve. Each
   finding has a title and an explanation in plain words, what to do, and what the
   check saw.
3. **Say who you are and what you want.**
   - *Not a developer / A developer* changes how much technical detail is shown and
     which outputs are offered.
   - *Optimize* takes one or several of token use, speed, quality and security.
     - The findings reorder: what helps your objectives first.
     - Each finding says what fixing it does to each objective: *improves*, *worsens*
       or *to measure*.
     - With several objectives, a finding that helps one and hurts another is marked
       *tension between objectives*, and you decide.
   - *For* picks the tools whose context load is shown.
4. **Mark findings and choose an output.**
   - **Send to the team** builds a sanitized issue and a prefilled GitHub link. You
     open it; the lab never publishes it. Your terms to hide, the lab's hosts, local
     paths and credentials are taken out first. A finding about a credential is never
     included.
   - **Prompt for an agent** is a text to paste into Claude Code, Codex or OpenCode
     inside the repository. It stays on your machine.
   - **Apply to my copy** (developers) opens an [ad hoc task](guide-adhoc-tasks.md) with that
     prompt. You pick the folder, review the diff, and *Apply* writes uncommitted
     changes.
   - **Measure first** (developers) links to what the lab can compare on the
     repository today, and says what it cannot yet: running the repository without one
     of its own pieces.

Every finding has a kind:

| Kind | Meaning |
|---|---|
| **Safe fix** | Hygiene decided by code. It does not change what the agent reads or may do. Marked by default. |
| **Worth measuring** | It changes what the agent reads. Compare before and after. |
| **Team decision** | It changes what stops the agent or what it may do. |

*What the agent reads before every task* shows, per tool, the rules file it loads by
itself, what that file imports, and the skill descriptions for a tool that lists them.
The line is the ~2,500-token threshold of the instruction-budget check.

**Private context and terms to hide.** What you write about the repository is sent to
the assistant's model with your question and nowhere else. It is kept in your browser.
The terms you list are replaced with `[hidden]` in every issue. They apply to the issue
only: the assistant is sent the repository's name and text as they are, with
credentials masked.

**Ask the assistant.** It sees the findings, the opening of the rules files and your
context. It explains, and may suggest findings to mark or objectives to choose, which
apply only when you press *Apply the suggestion*. It runs nothing and changes nothing.
Pick its model in the menu; the default is the lab's audit model.

### Repository audit — Mode C: setup, then a workbench

Setup runs once per repository, at **Evaluate → Audit a repository**:

1. **Point at the repository** — pick the folder you already have on this machine and
   the lab registers, copies and freezes it in one press; or register a remote one and
   run the `git clone` command it writes out in your own terminal, where your
   credentials already work, and **pin** its commit
   ([ADR-0042](adr/0042-the-lab-reads-a-repository-through-the-engineers-own-checkout.md),
   [ADR-0045](adr/0045-a-checkout-the-lab-can-be-given-not-only-watched.md)).
   Nothing after this reads the remote.
2. **Harness audit** — an auditor model reads the tree at the pinned commit in two
   passes ([ADR-0054](adr/0054-a-repository-is-audited-before-the-lab-runs-anything-on-it.md),
   [ADR-0058](adr/0058-the-audit-maps-harness-components-to-claims.md)). The first
   pass maps every **harness component** — skill, hook, rules file, agent, or a
   deterministic command the harness invokes — to what it *claims*, when it *fires*,
   what would be *observable* if it helped, which lab skill does the *same job*, and
   what the claim *needs* outside the checkout (`jira`, `github`, `docker`,
   `network`, `target_repo`, `browser`). It also says the harness's **shape**:
   `in_place` (it governs work on this repository) or `installable` (it is copied
   into another project), with the installer it found and the unit of work
   (*a ticket → a PR*). Between passes the lab fills in what the model may not
   decide: **evaluable here** from declared service capabilities, whether the
   counterpart is a real lab skill, whether the installer exists — and it runs the
   repository's own suite at the pin, so a red suite is a fact the second pass has
   to work with. The second pass proposes cases that name the components they
   exercise and say whether they measure a **harness claim** or **work on the
   harness**; a case naming a component the lab cannot evaluate is kept on the page
   as *dropped*, with the reason. For each kept case the lab derives the experiment
   arms mechanically — `native-on`, `native-off` (`skills_disabled`) and
   `lab-counterpart` (`skills_extra`) when the case exercises skills, the
   `native`/`injected` pair otherwise — so the arms shown are arms the runner can
   execute unchanged. The verdict under the report is still the lab's own, from the
   evidence: an unsupported runtime ends the audit, a missing harness ends the
   primary flow, and only a supported runtime with a harness goes on. Below it, the
   deterministic readiness checklist — validation gates, setup, rules files, skills,
   agents, commands, ADRs, CI — where anything not observed says **Not detected**,
   and the **gate check**, which runs the repository's own commands at the pin with
   no agent.
3. **One case** — drafted by the assistant (from a description, or from a use case
   the audit proposed), mined from the repository's own history
   ([ADR-0032](adr/0032-cases-are-derived-from-a-targets-own-history.md)), written by
   hand, or reused from the catalog.
4. **Run an experiment** — the selected cases, N repetitions, either one `native` arm
   (does it pass here at all) or `native` vs `injected` (the repository's own setup
   against the lab harness). Setup ends with the experiment queued.

Afterwards the repository has its own page under **Evidence → Repositories**, with
its checkout, readiness, case library, experiments and report. Two experiment presets
live there — `native` vs `native + skills`, and `native` vs the lab harness — both
with the pinned commit fixed so the harness is the only thing that varies. Findings
stay on **Evidence → Findings**, and the report links to them.

### Benchmarks (Advanced) — the leaderboard and the overview
Leads with what the lab knows about itself, computed server-side
(`GET /api/overview`) so the numbers cannot drift from what the same definitions
mean elsewhere:

| Figure | What it counts |
|---|---|
| **Harness version** | the version the most recent run carried |
| **Success rate** | objectively-validated runs that passed, in the window. A manual-score run is *unknown* and is excluded, never counted as a failure |
| **Regressions** | cases whose latest verdict is a failure **after an earlier pass**. A case that has only ever failed is an open problem, not a regression |
| **Median cost** | the median, not the mean — one runaway run distorts a mean badly. Beside it, cost per success, which is the figure a decision turns on |
| **Regression suite** | active cases carrying their own objective validation, i.e. the ones that can gate a change without a human |
| **Experiments** | created in the window |

Every figure shows its **denominator**. A rate over four runs and one over four
hundred are different claims, and the screen refuses to render them the same.

**Quality over time** plots the weekly success rate. A week with no validated run is
left blank rather than drawn as zero — a gap on the baseline would show a collapse
that never happened.

**Harness signal** is the second panel, and it answers a different question from
everything above it. The figures in the header come from `Validation` — *did the runs
pass, what did they cost*. These come from the score registry — **is the harness
earning its keep**:

- **Skill adherence** — the share of the available harness an auditor judged genuinely
  used. A harness of 24 skills an agent reaches two of is not a good harness, and no
  other figure on the page would say so. It is a *judgement*, and labelled one.
- **Items useful / redundant per run** — the per-item verdicts, averaged.
- **Diff size** (median) and **boundary violations** (forbidden paths touched).

When adherence falls below 40% the panel says what to do about it: that is a finding
about the *harness*, not the model — read the per-item verdicts in a run's **Harness
catalog**, ablate the items that never earn their keep, and measure the difference.

**Worth attention** surfaces what is actually actionable: regressed cases by name,
finished runs with no scores yet (scoring is on demand, so those are missing from
every experiment summary), and open findings with nothing testing them.

Below the overview is the lab's **leaderboard**, swebench.com-style: every terminal
run counts as one attempt, grouped by **condition** (harness + executor model +
prompt variant + harness version) and ranked by **% resolved** with a
proportional bar.

- **% resolved is per-attempt**: resolved runs / objectively-validated runs of
  that condition. Manual-score cases have no objective verdict, so
  they show avg/best score but no %.
- **Filters**: lane (case type), harness, model, prompt variant, and **harness
  version** — so you can ask "does harness v0.4.0 + conductor + qwen3.6-35b beat
  the bare model?" directly. The per-run version comes from `template_ref` in
  `metadata.json` (recorded at run time; older runs fall back to the harness
  fingerprint hash).
- **Official reference rows** (toggle) come from the curated file
  `data/reference/swebench_official.json` — edit it by hand to refresh (agent,
  model, `pct_resolved`, date, source URL per row). They render with an
  **oficial** badge as a thermometer against the real leaderboard.
- ⚠️ The comparison is **indicative**: your % runs over the lab's curated subset
  and your conditions; official rows are pass@1 over the 500 SWE-bench Verified
  instances.

### Runs
Under **Advanced → Runs**, where single runs are launched and tracked. The
everyday entry is **Evaluate → New evaluation** (an experiment with a control
and a treatment); the **New run** form is the one-run alternative:

- **Case** — what the agent is asked to do (see Cases). Selecting a case sets the
  available **Prompt variants**.
- **Harness** — the agent scaffold under test: `opencode` (containerized,
  gateway models), `claude` (containerized too, with `CLAUDE_CODE_OAUTH_TOKEN`
  or `ANTHROPIC_API_KEY` in `.env`; host mode also works) or `codex` (host mode
  only, `make app-host`, native OpenAI login). To test claude/codex, follow the
  [claude/codex runbook](runbook-claude-codex.md); design in
  [harness-adapters.md](harness-adapters.md).
- **Planner / Executor model** — chosen in three tiers, **source → provider → model**:

  1. **Source.** *AI Gateway* routes through LiteLLM (Langfuse traces, per-model
     `max_tokens` caps, one name mapping in the middle). *Direct (local)* talks
     straight to your own hosts — LM Studio at `LMSTUDIO_BASE_URL`, Ollama at
     `OLLAMA_BASE_URL`. The distinction used to be invisible: a heading reading
     "LM Studio (local)" actually held gateway aliases, so two very different
     routes looked like one menu.
  2. **Provider.** Chips with a count. Under the gateway: LM Studio, Ollama,
     OpenAI, Claude, Gemini, NVIDIA, Other — split by id prefix, the only signal
     LiteLLM's `/models` list carries; an id no rule matches lands in *Other*
     rather than disappearing. Under Direct: one chip per host that answered.
  3. **Model.** The list for that source and provider, launchable models first.
     Under the select, one line states what the pick means for a run: a direct
     model's loaded window, or *not routable* for a gateway model nothing can
     reach (enable it on the Settings page first).

  A gateway card can be routable and still be dead, and those are different
  problems: *not routable* means this harness has no way to address the id,
  *backend unavailable* means the machine behind the card is not serving it —
  the LAN host is off, or the card declares no `api_base` and LiteLLM would
  silently send the request to its own default host. The picker reuses the
  direct-host probe it already ran for the Direct source, so the check costs no
  extra round-trip, and it fails open: a host nothing probed keeps its verdict
  open rather than being hidden. Dead cards still sort below working ones and
  carry the reason in the line under the select and as a badge in Settings.

  Gateway models come **live from LiteLLM** — add one to the gateway, press
  **Refresh from gateway** in Settings, and it appears here and becomes routable,
  no hand-edited lists. Direct models come from the host itself, carrying the two
  facts that decide whether a run works: whether the model is loaded and with how
  much context. Their ids are the ones the host registers, so no alias can rename
  or reroute them in transit.

  A source with nothing in it stays **clickable and says why** — "LM Studio at
  http://…:1234 did not answer", per host, since one machine can be up while the
  other is down. A disabled button with no reason is the one thing this picker
  must not do.

  **⟳ Reload** re-reads everything, dropping the server-side caches. The lists
  have separate cache lifetimes, so this is the one action that guarantees a
  model you just loaded is visible.

  See [ADR-0012](adr/0012-dynamic-gateway-model-list.md),
  [ADR-0016](adr/0016-opencode-config-overlay-for-model-routing.md) and
  [the direct lane](local-model-runtime-config.md#the-direct-lanes-skip-the-gateway-when-you-are-iterating).
- **Score mode** — web runs are `manual` (interactive is CLI-only), but
  "manual" now means *a human may overwrite it*, not *a human must supply it*:
  SWE-bench cases auto-score from their objective verdict, and any case that
  carries a `scoring_rubric` is graded against that rubric by the audit LLM
  (recorded with provenance `llm_judge`). A case with no rubric and no
  objective verdict is the only one that still waits for a person.
- **Max steps**, **Resume**, **Dry run** — run controls. Max steps is
  prefilled from the selected case's own `max_steps`, so a one-step case
  does not silently advertise a ten-step budget.
- **Skills** ablation — disable governed skills or enable experimental staged
  skills *for this run only*, to A/B the harness. A non-empty ablation makes the
  run a distinct arm (`condition_hash`). See [ADR-0011](adr/0011-per-run-skill-ablation-and-staging.md).
- **Validate config** — runs the creation preflight (`POST /api/runs/preflight`)
  without creating anything: case and harness availability, `GATEWAY_TOKEN`,
  whether the executor is routable and reachable, and the context window the
  backend is *actually serving* (ADR-0020). A green verdict means Create run will
  not be refused; on a cold model the first check pays the JIT load (~40s), and
  the measurement is memoized so pressing Create right after costs nothing extra.
  Editing any field clears the verdict, since it only describes the configuration
  that produced it.

#### Batch mode — queue a whole comparison at once

Every comparison worth making is more than one run: a harness A/B is two, a model
sweep is four, and telling a real difference from run-to-run variance means
repeating each of those. **Batch mode** builds that grid in one submission
([ADR-0023](adr/0023-batch-run-execution.md)).

Press **Batch mode** next to the preset button. Four of the single selects become
additive checkbox lists, seeded from whatever you currently have selected — so the
batch starts as "what I was about to run" and you widen it from there:

- **Cases**, **Prompt variants**, **Harnesses**, **Executor models** — each list is
  an axis. Every combination is queued.
- **Target repositories** — the axis that answers "does this hold outside the repo
  it was designed in?" ([guide](guide-target-repositories.md)). Read those results
  per repository: a mean across different codebases is not a measurement, because
  the repositories are not equivalent conditions.
- **Repetitions** — trials per combination.
- **Prompt variants** offers the *union* across the selected cases, not the
  intersection: cases legitimately define different variant sets, and an
  intersection would empty the axis as soon as one case is unusual. Each case is
  then paired only with the selected variants it actually defines, so selecting
  a SWE-Pro case (which has `swe_conductor`) alongside `cli-textstats-v1` (which
  does not) queues `swe_conductor` for the first case only. **The stated run count already
  accounts for this**, which is why it can be lower than the product of the axes.
  A case that defines *none* of the selected variants is rejected rather than
  silently dropped — the batch would not be the one you asked for.
- Leaving **Executor models** empty means "do not vary the model" — the harness
  default is used for every run.

Planner model, max steps, dry run and the **Skills** ablation are held constant
across the batch. That is the point: those are the variables you are controlling.

The submit button states the cost before you pay it — **Queue 24 runs** — and
refuses to submit past `HARNESS_LAB_MAX_BATCH_RUNS` (default 50). The count is
worth reading: each unit is a Docker container spending model budget.

Validation is **all-or-nothing**. Every combination is preflighted before anything
is created, so a rejection means nothing was queued and there is no half-executed
batch to unpick. Preflight is deduplicated by executor and harness, so a 24-run
batch over two models pays two context probes, not twenty-four.

On success the form reports the `batch_id`. Paste it into the run list's search
box to narrow the table to exactly that batch; runs belonging to one carry a
**batch** badge.

`resume` is not available in batch mode — it resumes one specific workspace, which
means nothing when you are asking for N fresh trials.

The **run list** identifies each run by its **case title** (the same descriptive
name you see when importing a SWE-bench Pro instance), with the attempt id
(`K-009`), the short instance id, and the `F2P n / P2P m` test counts underneath.
Hovering the run cell shows a tooltip with the exact run id, the case id, the
test counts, and the full CLI command — so the row stays scannable and nothing
is lost.

It also shows, per run, its **harness** and **executor model** (parsed from the
command, for fast visual scanning), state, score, **created** age, and an
**Improvements** column.

Beside the state, a **checks failed** / **checks passed** badge reports the
automated verdict when one exists ([ADR-0021](adr/0021-benchmark-artifact-integrity.md)).
It matters most for manual-score cases: a run whose produced code does not even
start otherwise looks identical to one waiting for your review. No badge means
the checks have not run or the case has no objective criterion.

A failed run also says *why*, in one word, with the full reason on hover:

| Badge | Meaning | Counts as an attempt? |
|---|---|---|
| **lab error** | Never started — runner image missing, Docker unreachable, bad config | No |
| **worker restarted** | Killed mid-flight by a restart; retry resumes it | No |
| **lease lost** | The lab lost its hold on the shared skill catalog mid-run, so another run may have rewritten it; stopped rather than measured. Usually a Redis restart (the stack's Redis keeps no data across restarts), or Redis unreachable for about 90 s | No |
| **endpoint down** | `run_max_stream_errors` provider requests failed back-to-back — or the run ended, however cleanly, with every model request it ever made having failed | No |
| **no response** | The provider accepted the request and answered nothing for `run_model_wait_seconds` | No |
| **stalled** | Ran, then went quiet for `run_stall_seconds` with no model request in flight | Yes |
| **timed out** | Exceeded `run_timeout_seconds` | Yes |
| **agent error** | The agent's own output ended in an error | Yes |

The first four carry a **no result** note and are **excluded from the leaderboard**:
nothing about the model or the harness can be read from them, and counting them
would inflate a condition's attempt total with runs the model was never given the
chance to get wrong. Retry them instead. The classification lives in
`src/harness_lab_app/run_failures.py`, so the list, the API and the leaderboard
share one definition.

- **Created** shows the run's age (`5h ago`); its tooltip carries the exact
  creation timestamp plus the last execution window — start → end and how long
  it took. Timestamps come from the API as naive UTC and are rendered in your
  local timezone (`frontend/src/dates.ts`).
- **Search / Type / Harness / State** filter the list. **Type** uses the same groups
  as the *Which case?* step (Code, Review & audit, 3D games, Gameplay,
  Healthtech, from `frontend/src/caseGroups.mjs`) and lists only the groups that
  have runs. **Per page** (10/25/50/100) plus
  the pager at the bottom keep long histories navigable. Every column header
  except *Actions* is a **sort** toggle (click again to flip direction); the
  default is newest-created first.
- Filters and sorting are client-side over the runs already loaded — no extra
  API round-trip, and the counter in the panel header shows `N of M runs` while
  a filter is active.

The **Improvements** column tells you where the run stands in the improvement
cycle — derived from `data/runs/<id>/improvements.json`:

- **yes** — synthesis ran and proposed at least one change (go save/review them);
- **no** — synthesis ran and proposed nothing (clean run / outcome gate closed);
- **pending** — synthesis hasn't run yet (open the run and generate it).

Create the run and you land on its **detail page**, which opens with the
**Condition** — the experiment and arm this run belongs to, the case, the
repository and the resolved commit, the harness, the governance source, the model
and the step budget, and the validation gate it will be judged by. A log is only
interpretable as a member of a design, so that comes first and the logs, artifacts,
validation & score panel, attribution, LLM audit and in-platform sandboxes (web
terminal / desktop) follow underneath.

A run created outside an experiment says so — **ad-hoc run, not part of an
experiment** — rather than being drawn as though it were an arm of something.

The **attribution** panel's governance coverage now names its own denominator: which
repository's governance surface the fraction is over, under which `harness_source`,
with its fingerprint. The **LLM audit** carries the same surface as a collapsible
file list. A `native` run is judged against the target repository's own governance
and an `injected` one against the harness the lab actually put there — never against
rules the run did not receive
([ADR-0036](adr/0036-audit-judges-a-run-against-its-own-governance.md)). Audits
recorded before that say so instead of showing a surface they never had.

Inside either sandbox, a run whose output is a web page opens with `open-html`:

```bash
open-html index.html   # desktop: a Chromium window; terminal: /work/page.png
```

On the **desktop** sandbox it opens a Chromium window next to the xterm; on the
**terminal** sandbox there is no display, so it renders the page headless to
`/work/page.png` (set `SHOT_PATH` to change that) — download it from the
artifacts panel or read it from `data/runs/<id>/sandbox-terminal/`.

#### When a run stops making progress

Four budgets end a run that will not end itself, and they catch different things:

- **Run timeout** (`run_timeout_seconds`, default 7200) — the total budget. It
  catches a run that is too *slow*.
- **Stall timeout** (`run_stall_seconds`, default 600) — time since the last line
  of output **while no model request is in flight**. It catches a run that is
  *stuck*, which the total budget structurally cannot: a hung run and a healthy one
  look identical from outside, so silence needs its own clock.
- **Model wait** (`run_model_wait_seconds`, default 2400) — the same silence, but
  while the provider owes the run a first token. It gets its own, much larger
  budget because a local model says nothing while it processes the prompt.
- **Endpoint errors** (`run_max_stream_errors`, default 5) — consecutive failed
  provider requests with no progress between them. opencode retries a failing
  stream forever, so without this a run spends its entire budget on an endpoint it
  cannot reach.

One failure shape slips past all four budgets: the run *ends on its own* before
any threshold trips. Run `…qutebrowser…-K-003` made two provider requests, both
rejected in two seconds by a gateway configuration error (`max_tokens` above the
model's completion cap) — fewer than `run_max_stream_errors` — and the harness
script then carried on to scoring, archived an empty diff and exited 0. Recorded
as completed, it would have gone on the leaderboard as the model attempting the
case and resolving nothing. The lab therefore checks one more thing at the end
of every run: if it made model requests and **not one of them was answered**, the
run is marked failed as **endpoint down** regardless of its exit code, and does
not count as an attempt.

A stalled run is marked **failed** with the reason and the last thing it said
before going quiet — normally the tool call it is wedged inside. Run
`tetris-v1-K-034` is why this exists: the agent shelled out to a pygame process
that caught SIGTERM and never died, the surviving grandchild held the stdout pipe
open, and opencode blocked reading it. Forty-seven minutes of nothing, state
"running", and only the two-hour ceiling would ever have ended it.

Which clock applies is read off opencode's own log, and getting that wrong is not
academic: with one 600s clock for both silences, every 35B run died at its first
turn while still processing the prompt and was filed as the agent wedging the
harness ([ADR-0022](adr/0022-watchdog-splits-model-wait-from-agent-stall.md)). A
model-side failure is never the agent's fault, so **no response** and **endpoint
down** do not count as attempts, while **stalled** does.

The tell, if you want to confirm by hand: `ls -l data/runs/<id>/opencode.log` (has
it moved?) and `docker top harness-run-<id> -eo pid,etime,stat,pcpu,args` (a child
whose elapsed time is absurd for what it is — a `timeout 2` alive for 47 minutes).
Traffic on your model host is the other signal, and it separates the two silences:
a stuck agent is blocked in a tool call, a prefilling model has your GPU pinned.

When a budget ends a run, the harness stops the container itself, so the exit code
that follows is its own SIGKILL (137) rather than anything the agent did. The run's
last event therefore leads with the reason and keeps the code as context — `Run
timed out after 7200s (exit code 137)` — instead of the bare `Run exited with 137`
that read like a crash the lab never had.

Run detail reports **Queued for** and **Execution** separately for the same reason.

#### Continue — push a stopped run further

Once a run has stopped, its detail page offers **Continue**: write a
follow-up prompt and the lab queues a *child* run whose workspace is seeded
from this one's final state (`<parent>-C-001`). The parent is not modified,
so its score and provenance keep describing what actually produced them.
The *Model* chooser, the same one guided runs use, hands the workspace to
another model, of this harness or of another one (opencode with local or
gateway models, claude, codex, gemini, Antigravity CLI). It opens on the
parent's harness, model and effort; *Keep this run's model* undoes a pick
([ADR-0113](adr/0113-a-continuation-may-hand-the-workspace-to-another-harness.md)).

A continuation is a human intervention, so continued runs are hidden from
the **Benchmarks** page by default — tick *include continuations* to see them. Full
walkthrough: [Continuing a run](guide-run-continuation.md),
[ADR-0026](adr/0026-run-continuation-as-child-runs.md).

#### Scores — the three kinds of claim, drawn apart

Recorded automatically when a run reaches a terminal state, and refreshed by a
re-validate. **Score this run** backfills a run that predates automatic scoring.

Each row shows `name@version` and its **provenance**
([ADR-0034](adr/0034-score-registry.md)):

- **fact** — a command exited, a token was billed. Reproducible without judgement.
- **observation** — parsed from the run's artifacts. True of *the record*, not
  necessarily of the world: what the log did not capture did not happen, as far
  as an observation is concerned.
- **judgement** — a model's opinion. Defensible, not checkable, and not
  reproducible run to run.

They are drawn differently on purpose. `test_pass_rate = 1.0` and
`skill_adherence = 0.81` look identical once both are numbers in a table, and the
second borrows the authority of the first.

##### Facts — what the machine did

| Metric | What it is |
|---|---|
| `task_validation_pass` | every one of the case's validation commands exited 0. The success metric of every experiment |
| `test_pass_rate` | passed ÷ *conclusive* checks. Its resolution is the number of validation commands the case declares: one command makes it binary, ten make it a gradient. A check that timed out, was killed, could not find its command or had no network is excluded, never counted as a failure ([ADR-0048](adr/0048-a-check-that-did-not-measure-is-not-a-failure.md), [ADR-0062](adr/0062-a-check-the-environment-failed-is-not-a-verdict.md)) |
| `cost_usd` | what the provider charged, from the CLI's own accounting. **`0` for a self-hosted model on opencode** (`lmstudio/…`, `ollama/…`, `gateway/lmstudio-…`): measured as free, not unknown. `usage.json` says so in `cost_source: self_hosted` |
| `billed_tokens` | **every token billed**: input + output + prompt cache written + prompt cache re-read. This is what a harness actually costs — a 25-skill catalog in the system prompt is re-read on every turn |
| `total_tokens` | uncached input + output only. Kept for continuity with older runs; it can move *down* while cost moves up, so read `billed_tokens` |
| `cache_read_tokens` | the prompt cache re-read across the run's turns, on its own |
| `output_tokens` | every token the model **generated**, reasoning included. On a self-hosted model, where the bill is $0, this is what a harness costs: decode is the slow half of inference |
| `agent_steps` | harness **restarts**, not work: one invocation that ran fifty turns counts 1. Alone it reads a stop-criterion difference as an agent difference — read it with `agent_turns` and the run's `stop_reason` |
| `agent_turns`, `agent_tool_calls` | the work measures |
| `wall_time_minutes` | the **step clock**: wall time of every harness invocation, summed. The same clock for opencode, claude and codex, and for a masked bare arm and a full-harness one. Queueing, provisioning and scoring are outside it |
| `model_minutes` | (opencode) how long the model itself spent answering, summed over its turns. The gap to `wall_time_minutes` is tool execution and harness overhead |

##### Observations — what the record shows

| Metric | What it is, and its blind spot |
|---|---|
| `skill_invoked` | share of the skills *this run is about* that the agent opened — a `Skill` tool call or a read of the skill's `SKILL.md`. **A lower bound**: a harness that injects a skill's body without either leaves no trace and scores 0 ([ADR-0041](adr/0041-a-skill-under-test-is-invoked-not-just-available.md)). Emitted only when the run is about some skill; never a zero for "not observed" |
| `skill_invocations` | the raw count, neutral direction |
| `governance_read_coverage` | share of **that run's own** governance surface the agent opened. The denominator is resolved per run: a `native` arm is measured against the target repo's documents, never the lab's ([ADR-0036](adr/0036-audit-judges-a-run-against-its-own-governance.md)). Also a lower bound — context-injected content leaves no read event |
| `expected_files_modified` / `forbidden_files_modified` | only when the case declares `files_expected` / `files_forbidden`. A correct solution may legitimately land elsewhere |
| `diff_lines_changed`, `files_changed` | **neutral on purpose**: neither a big nor a small diff is good in itself |

##### Judgements — what a model thought

Three different judges look at three different things, and none of them is a
fact. **All of them read free-form context**: the criteria are prose, the input
is a *rendering* of the run rather than the run itself, and the judge is whatever
model `AUDITOR_MODEL` / `DEEPEVAL_MODEL` names. Each metric is measured **once**
— no retry, no second opinion, no agreement check between judges — so two runs
that did the same thing can be scored differently, and the same run scored twice
can move. (The rubric judge runs at temperature 0.2, the DeepEval judges at 0.0;
neither makes the number reproducible, because the prompt is prose and the model
is free to weigh it differently.) Read them as a reader's opinion of the record,
never as a tiebreak between two facts.

**`rubric_score` — the case's own ladder, judged from the diff.** One gateway
call per run. The judge is given: the case's `scoring.md` rubric, the task
prompt, the automated checks with their PASS / FAIL / **INCONCLUSIVE** verdicts,
the diff (clipped to 24k characters) and the agent's own report — which it is
told to treat as a *claim*, not a result. Every check's verdict reaches it: when
the evidence is long, the outputs are shortened, never the list. Any other section
that is clipped says how much was left out.

Rubric levels are tagged with what can establish them, and the judge obeys the
tag ([ADR-0050](adr/0050-a-case-ships-its-own-tests.md)):

- `[check]` — only a passing automated check can award it.
- `[diff]` — the code can, and the judge must quote the lines that implement it.
- `[manual]` — only a human running the program can. **The judge never awards
  it** and stops at the highest level below.

Levels are cumulative, and code holds the judge to it
([ADR-0125](adr/0125-a-failed-check-caps-the-rubric-score.md)). When a check failed, the
score cannot pass the level below the lowest one that names that check, and the note
opens with "Capped at 4, the judge gave 9". To get this in your own rubric, write the
levels as a table and name between backticks the checks each level requires, one by one:
`san_*` or "`a` to `d`" caps nothing. If your levels do not build on each other, write
that they are "not cumulative".

This is why a case whose upper levels are all `[manual]` honestly caps an
automated score at "runs without crashing", however good the program is: the
evidence to award more does not exist. The fix is a case that ships tests, not a
more generous judge. `rubric_score` rides in the deltas table so a disagreement
between two arms is visible; it is **never** the experiment's success metric.

**DeepEval — three trajectory metrics, and only two of them use a model.** The
input is `render_trajectory`: a text rendering of the run's tool calls, clipped
to 120 steps (the first 60 and the last 60 when a run is longer), plus the task
and the agent's closing message.

| Metric | How it is computed |
|---|---|
| `task_completion` | **LLM (GEval)**. Free-text criterion: did the trajectory accomplish the stated task, judging only what is recorded — no assuming steps that are not there |
| `step_efficiency` | **LLM (GEval)**. Free-text criterion: were the steps necessary? Penalises repeated identical reads, edits later undone, aimless searching, re-running a failing command unchanged. Explicitly does *not* penalise a long trajectory that is long because the task is large |
| `tool_correctness` | **deterministic, no model.** Compares the tools actually called against `expected_tools`, which the case derives from its own declarations: `files_expected` implies `Edit`, `validation_commands` imply `Bash`. A case that declares neither implies nothing, and the metric is **skipped** rather than scored against an expectation nobody wrote down |

Both GEval metrics score 0–1 with a written rationale, visible in the run's score
rows — GEval writes its own evaluation steps from the criterion before scoring,
so the rubric text above is the whole of what steers it. Set `DEEPEVAL_MODEL=off`
to turn the judged pair off entirely; the deterministic one keeps working. A metric whose judge raised is recorded as
**skipped with a reason** — never as a zero, because a failed judge has not
scored, it has not scored *badly*.

**The LLM audit — `skill_adherence`, `harness_items_useful`,
`harness_items_redundant`.** A second pass over the run's logs, diff, usage and
the governance surface it actually had. It emits one verdict per harness item
(*useful · redundant · improve · unknown*) and those three metrics are the
aggregate. `skill_adherence` is the share of the available harness the auditor
judged genuinely used — a 24-skill harness an agent reaches two of is not a good
harness, and no other figure on the page says so. It reads logs; it does not
observe invocation, which is why it is a judgement and `skill_invoked` beside it
is an observation. It runs only when you press **Run audit**.

#### Send traces — read the run turn by turn

When Langfuse is configured, the run header gains **Send traces** and **View in
Langfuse**. The export is automatic at the end of a run; the button is for
historical runs and for re-sending after a Langfuse outage. Re-exporting updates
the same session instead of duplicating it, so it is always safe to press.

Nothing appears here when tracing is off, which is the default. Full
walkthrough: [Langfuse observability](guide-langfuse-observability.md),
[ADR-0027](adr/0027-langfuse-traces-rebuilt-from-run-artifacts.md).
The worker runs at concurrency 1, so a batch queues behind itself and a run can sit
for hours before its container starts; a single created-to-ended duration cannot
tell a slow model from a busy queue, which is exactly the question you are asking
when a run looks slow.

The clocks are visible read-only under Settings → Runtime facts. Any of them can be
disabled with `0` (`HARNESS_LAB_RUN_STALL_SECONDS`,
`HARNESS_LAB_RUN_MODEL_WAIT_SECONDS`, `HARNESS_LAB_RUN_MAX_STREAM_ERRORS`); see
[local-model-runtime-config.md](local-model-runtime-config.md) for how to pick
`run_model_wait_seconds` for a slow model.

### Cases
The catalog of tasks. How to choose between the ways in — AI draft, SWE-bench and
SWE-bench Pro import, a repository, a `task.yaml` — is
[create a case](journey-create-a-case.md); this section is the screen itself.

- **Draft it with AI** — describe the case in one sentence and the assistant
  shapes the whole thing: case type, a free id, name, description, the
  instruction the agent receives, the per-step plan for a `multi_step` case, the
  step budget, and the validation commands. Every field lands editable, so the
  draft is a starting point rather than a decision, and any command the lab
  could not run is listed with the reason instead of being dropped in silence.
  It uses the same transport as every other LLM call — your gateway, or the
  Claude Code CLI when that is all that is configured
  ([ADR-0043](adr/0043-one-llm-transport-gateway-first-claude-cli-second.md)).
  Leave **Model** on *Transport default* unless you want a specific one.

- **tetris-v2** — the seeded base case (build a Tetris through a `Game` contract;
  ten shipped tests grade it, so `test_pass_rate` is the objective signal and the
  LLM judge's rubric level rides beside it as `rubric_score`).
- **cli-textstats-v1** — a small stdlib CLI with three exact-stdout checks.
- **SWE-bench** — import a real GitHub issue+fix from SWE-bench Lite/Verified via
  the *Import SWE-bench* box or `make swebench-import INSTANCE=<id>`. These
  **auto-score objectively** (resolved → 10). Only a validated subset runs in the
  generic runtime — see [swebench-curated-set.md](swebench-curated-set.md).
- **Objective agentic cases** — dataset-free `build_from_scratch` tasks with
  exit-code validation, e.g. `benchmarks/cli-textstats/`
  (`make case-import TASK=…`). Great for trying a new model on a self-contained
  task with an objective floor.

**Write the validation commands, whichever way you got there.** The New case
form takes them one per line, and a case without any cannot score itself: every
run of it stops in `awaiting_manual_score` waiting for a person
([ADR-0038](adr/0038-every-run-leaves-with-a-score.md)).

#### Managing a case from the browser

Selecting a case opens the **case editor** below the list. Everything a case is
made of is editable there, and nothing about the create → edit → run loop needs
a shell.

- **Case ID is fixed.** It is the key every run in the history joins on, so
  renaming it would orphan past results. Use **Clone** to start a variant.
- **Prompt variants** are the strategies you want to compare — one prompt each,
  named. The run form picks one by name, and the leaderboard groups by it.
- **Step prompts** apply to `multi_step` cases: step 1 uses the prompt variant,
  and each entry drives the step with the same number. Leave the list empty and
  the runner falls back to its generic continuation prompt.
- **Validation commands** run in the sandbox after the agent finishes; a
  non-zero exit fails the objective score. `{run_id}` and `{workspace}` are
  substituted.
- **SWE-bench cases are read-only.** Their prompts and test lists *are* the
  benchmark; editing them would silently invalidate every comparison already
  recorded. Clone one to build a variant you can change.

A case created here lives in the database only, which is all the runner needs:
the worker stages the case as `data/runs/<run-id>/case_spec.json` before the
container starts. That is what the `not_synced` badge means — not a problem, and
not something to fix before running.

**Sync to YAML** is the export path, not a prerequisite. It writes
`benchmarks/<case-id>/task.yaml` plus one prompt file per variant, so the case
can be committed to the repo and driven from the CLI lane. After a sync, later
edits show as `modified_since_sync` until you export again.

### Healthtech
One domain, three questions: build clinic logic, play a patient intake, and
judged clinical writing. Patients are synthetic. The family sits on the
Benchmarks hub and on the Cases family filter, next to SWE-bench, alongside
every other family. Each case in the shelf carries a badge naming which
question it answers:

- **Build**: the clinic ladder (`clinic-slots-t1` to `clinic-rules-t3`),
  ordinary `build_from_scratch` cases with exit-code validation, same as any
  other case in the Build family, just tagged `healthcare`.
- **Play**: the `intake-play` ladder (`intake-play-t1` to `intake-play-t3`).
  The agent interviews a synthetic patient topic by topic through a `patient`
  tool, the same pattern as the racing-play case
  ([ADR-0102](adr/0102-a-model-plays-a-fixed-game-as-a-lab-case.md)). A run's
  **Scores** panel shows one line, `Intake:` followed by the mode badge
  (Played or Scripted, with its source) and `coverage <pct>% · <n> asks · items
  <n>/16`, plus a count of diagnostic phrasings when above zero. Its
  **Interview** tab reads the episode turn by turn: each question the grader
  accepted, the patient's reply, the time since the first question, and the
  form handed in beside it (`sbar-prep-v1` runs get the same tab).
- **Judge**: `sbar-prep-v1`, open-ended clinical writing with an objective
  floor plus a named judge, read the same way as any other judged case (see
  Scores below).

#### Interview language

The interview cases (`intake-play-t1` to `t3`, `sbar-prep-v1`) can run in Spanish
or English ([ADR-0105](adr/0105-the-interview-language-is-part-of-the-arm.md)).
The patient and the model speak the language you pick:

- **Guided Models flow**: after **Which case?**, a case that offers two or more
  languages adds an **In which language?** step. The case's default comes first,
  marked as such. Every arm runs in the language you pick. A case with one
  language shows no extra step.
- **Compare models, Subject validation, New evaluation, the Experiments launch
  panel and the single-run form** show a **Language** selector under the case
  when the case offers two or more. New evaluation and the Experiments panel show
  it only when the design has exactly one case, because their settings are shared
  by every case. A batch has no language axis: its runs speak each case's
  default.
- **Run page**: the **Condition** panel shows **Language** for a run of such a
  case.

The language is part of the arm, like reasoning effort. Colloquial Rioplatense
Spanish is part of what t2 and t3 measure, so an English run is another
measurement, not a translation. A run in another language gets another condition
hash. An experiment's first launch locks it, and a harness evaluation may not vary
it. To compare languages, use Subject validation, or run one model comparison per
language and read them side by side.

### Experiments
A question, declared arms, and the runs that answer it
([ADR-0033](adr/0033-experiment-above-run.md)). The difference from a batch is that
an experiment makes a claim, so the lab checks the design against the declared mode
and **refuses one that cannot answer it** — a comparison varying both the harness and
the repository produces a number attributable to neither.

The detail view opens with a **validity card whenever the comparison has a problem**,
above the verdict and never inside it
([ADR-0046](adr/0046-an-experiment-reports-validity-before-it-reports-a-verdict.md)).
It answers a question the verdict cannot: *could this comparison have measured the
thing it names?* Seven things put a card there:

- **The treatment never happened** — an arm carrying skills opened none of them in any
  run. It measured the skills' availability, not the skills.
- **These runs measured the connection** — half or more of an arm's runs died in the
  harness (`harness_error`) or failed outright, or the arm has no scored runs at all.
- **No headroom** — the control passed every repetition, so only "no change" or a
  regression was ever representable.
- **The objective was never measured** — every arm's runs finished, and every one of
  their checks settled nothing (a command that was not found, a sandbox with no
  network). The experiment recorded the sandbox, not the agents.
- **Nothing resolved on either side** — the mirror of "no headroom": no arm passed
  anything, so the dimension ranks nobody. When every run failed the *same* check it
  is the environment that decided, and the card says so
  ([ADR-0062](adr/0062-a-check-the-environment-failed-is-not-a-verdict.md)).
- **The arm mixes treated and untreated runs** — it invoked its skills in some and not
  others.
- **The design was objected to when it was created** — a warning the wizard showed you
  and you created the experiment anyway.

When any of these is severe, the headline becomes **Comparison not valid** and the
sentence the lab would have led with moves down to *Measured: …*. Nothing is hidden:
the deltas, highlights and case matrix are all still there. They stop being the first
thing read, which is the whole change.

Under it, the **verdict**: whether the treatment improved things, on
which metrics, at what cost, and how much evidence stands behind it — "12 cases × 5
repetitions" — plus the case movements as `fixed / broken / unchanged`. The wording
is deliberately cautious. A tie on success is reported as a tie on success and
nothing more: two arms that both resolved the case read as **Same outcome, lower
cost** (or *higher cost*, or *mixed efficiency*) when the cost, tokens, steps or wall
time moved by at least 10%, and only as **No difference observed** when nothing moved
either. Where the arms stopped under different rules the headline says the cost moved
and refuses to say who won, because that delta partly measures the stop criterion. The
wording is deliberately cautious. The lab runs no hypothesis test, so it never says
*significant*; it says exploratory (1 repetition), a judgement (2–4), a validation
(5 or more), within observed variance, or improvement observed.

#### Uncertainty — how wide the result still is

The repetition ladder says that five runs are more than two. It does not say how wide
five runs still are, so every experiment now shows its intervals
([ADR-0064](adr/0064-an-experiment-shows-its-uncertainty.md)):

- **Every arm's success rate carries its 95% interval**, as in `60% [23–88]`. This is
  a Wilson interval over the scored runs, which stays honest at the edges: 0 of 5
  reads `0% [0–43]`, not a confident zero.
- **The success delta carries a 95% interval in points**, as in
  `+40 pp, 95% interval [-12, +80] pp`, and the verdict's claim repeats it. The lab
  resamples by case first and then by repetition within each case. Repetitions of one
  case share its difficulty, so forty runs over four cases are not forty independent
  facts. The interval is also never narrower than Newcombe's interval from the two
  arms' Wilson intervals, so a unanimous 0/5 against 5/5 does not read as
  "+100, certainly". The same runs always draw the same interval, because the
  resampling seed is fixed.
- **When the delta's interval includes zero**, the page and the verdict say so: these
  runs are also compatible with no effect. For a tie, the verdict says that a tie this
  wide does not show the arms are equivalent. This is a description, not a test, and
  it never changes the headline.
- **pass^k** sits under the success rate: the share of cases where *every* one of
  k tries passed, with k the fewest repetitions any case has in any arm. **pass@k**
  (at least one of k passed) sits beside it, and the gap between them shows how much
  retrying hides.
- **A planning hint** under the conditions table answers one question: how many
  repetitions per case per arm would detect a 20-point difference (two-sided 5%, 80%
  power). It plans from a 50% rate until every arm has 10 scored runs, and from the
  noisiest observed arm after that. It ignores what pairing by case saves, so it errs
  high. It is advice for the next design and never a judgement on this one. It appears
  only for designs that compare arms.

The summary API carries the same numbers: `success_rate_ci_low/high` and `pass_k` per
condition, `delta_ci_low/high`, `interval_crosses_zero` and `paired_cases` on each
comparison's `success`, and `repetition_plan` plus `repetitions_needed_for_20pp` on
the summary.

#### Reading — the experiment in plain language

Below the verdict, **Read this experiment** hands the same evidence to an LLM and
gets back prose, in six fixed sections
([ADR-0053](adr/0053-an-experiment-is-read-back-as-prose.md)):

1. **Veredicto** — did the harness help, by how much, and can this comparison be
   trusted. An invalid comparison is said first.
2. **Qué se comparó** — the arms, and what differs between them.
3. **Resultado** — success and cost per arm, numbers copied verbatim.
4. **Qué se usó y qué no** — per arm: which governance documents were read and
   which were not; which skills were invoked, which were *asked for and not
   invoked*, and which were available and never opened.
5. **Por qué (no) se puede confiar** — every validity issue in plain words.
6. **Qué hacer ahora** — two or three concrete next steps.

The button stays disabled until **every run has stopped** — a reading of half an
experiment would describe a comparison that does not exist yet and be stored as
though it did. The evidence the model was given is saved beside the text and can
be unfolded under it, so any sentence can be checked against the number it came
from. It is one gateway call with `AUDITOR_MODEL`, it is labelled with the model
that wrote it, and it never replaces the cards: it is a layer over them.

Under that it keeps outcome, efficiency and behaviour in separate rows, shows every
mean with its spread, colours a delta by the metric's **declared direction** (a drop
in cost is a win; a drop in pass rate is not), and flags a delta that sits inside
run-to-run variance. A metric that **either arm lacks on any run** is shown as
*not comparable* with how many runs are missing it, never as a delta computed on the runs
that happened to record it; when that metric is `cost_usd`, `billed_tokens` or
`wall_time_minutes`, the validity block adds **The arms cannot be compared on cost**
and the headline leaves that figure out. Below it, the **case matrix** shows where a treatment helped and
where it did not — an average of "+8 points" can be "fixed four cases, broke two".

Two caveats are raised automatically because they are the ones that read as
results when they are not:

- **Beyond noise is left blank when there is no noise to compare against.** One
  repetition per arm has no spread, and repetitions that all land on the same
  value make the noise floor exactly `0.0` — which would wave *any* non-zero
  delta through as "beyond noise". Coarse metrics at low repetition counts hit
  this constantly, so the answer there is *unknown*, not *yes*.
- **Arms that stopped for different reasons carry a warning.** Every run records
  a `stop_reason` (`completion_signal`, `budget_exhausted`, `no_progress`,
  `swe_resolved`, `harness_error`). An arm that ends on a completion signal and
  an arm that burns its whole step budget are not two measurements of the same
  quantity: the gap between them is partly the stop criterion, not the work, and
  effort and cost deltas must be read with that in mind.

`agent_steps` counts **harness restarts, not work** — one invocation that ran
fifty turns counts 1. `agent_turns` and `agent_tool_calls` are the work metrics;
compare those when you want to know how much the agent actually did.

**Run this experiment** launches the declared design: you supply only what every arm
shares (model, harness, step budget), and anything the design varies is overridden
per arm afterwards — so a value typed there cannot leak into the comparison as a
confound.

Low repetition counts are labelled wherever they appear. One trial is an exploratory
result, and the screen says so rather than letting it look like a finding.

Two lifecycle actions keep the working set honest, and they are deliberately
different claims:

- **Abandon** hides the experiment from the default list (a *Show abandoned*
  toggle brings it back) and from the attention feed. Its runs **stay in the
  corpus** — abandonment is "stop showing me this", never "this never happened".
- **Delete** erases the measurement: the experiment, its conditions, its runs,
  their configs, artifacts **and scores** leave every dashboard and aggregate.
  An experiment with runs is only deletable together with them (half a deletion
  would strand orphan measurements — the very bias a cleanup is trying to
  remove), and one with pending or running arms must be cancelled first.

### Findings
What the runs showed, what to do about it, and whether that was tested
([ADR-0035](adr/0035-findings-and-manual-maturity-assessment.md)). A finding carries
its evidence, a recommendation, the intervention that would implement it, and the
experiment that settled it. A finding citing no runs is labelled an observation; a
finding an experiment **refuted** keeps its record.

**Draft experiment** turns a finding into a design to review — not into a created
experiment, because the harness axis the intervention changes is a choice a sentence
does not determine.

The **Suggested** tab is the review queue for patterns the lab noticed in the run
corpus: a case that regressed, a case that has never passed, harness items the
auditor keeps judging unused. Each carries its evidence and an editable
recommendation, and each needs a name before **Accept** or **Reject** enables — a
finding nobody owns is an assertion nobody has to defend. A rejection is recorded
too, so the same pattern is not raised again next week.

### Repositories
The repositories a case can be run against. By default a run works in the lab's own
workspace; registering a target lets the same case run inside another repo — your
team's service, a client's codebase — cloned fresh per run.

The property that makes it a measurement rather than a demo: the ref you pick is
resolved to a **commit SHA before the run starts**, and that commit is what the run
records and what its `condition_hash` covers. A run pinned to `main` stays on the
commit it used, so cloning it later reproduces the experiment instead of picking up
whatever was pushed since ([ADR-0029](adr/0029-target-repositories-pinned-per-run.md)).

**Check** resolves the default ref on demand, so an unreachable repository or a
typo'd branch is reported here rather than as a failed run.

A target's **validation commands** replace the case's when a run has one — the repo
knows how it is tested better than a portable case does. They run **from inside the
workspace** and **with no network**: installing is the setup phase's job, and cutting
the network at validation is what stops audited code from calling out while it is
being measured. A command that installs will therefore die in its own installer every
time, so the readiness report carries an **Offline validation** line that names any
such command — including a `make test` whose recipe calls `make install` — before a
run proves it ([ADR-0062](adr/0062-a-check-the-environment-failed-is-not-a-verdict.md)).
Full walkthrough: [Target repositories](guide-target-repositories.md).

Once two active repositories are registered the page header offers **Test the
harness across these repositories**, the entry to a `cross_repo` experiment. It
lives here rather than on the home page because this is where the thing it needs
is created; with fewer than two, the header says so instead.

### Skills
Two tiers: the **governed catalog** (read-only, shipped with the harness) and
**staged skills** — experimental skills you trial per-run via the ablation panel
and promote when they earn their keep. The page includes a how-to for the A/B loop.

Staged skills are whole trees, not single files. Get one in three ways:

- **Import a skill** — a GitHub URL (repo, subdirectory or `blob` link), a raw
  `SKILL.md` URL, or an archive URL, optionally pinned to a ref;
- **Upload** a `.md`, `.zip` or `.tar.gz`;
- **New staged skill** — write the `SKILL.md` inline.

Import and upload return a **preview** first (file list, detected name and
description, warnings, total size) and write nothing until you confirm; replacing an
existing staged skill is a separate opt-in. **Edit** opens a file browser: pick a
file on the left, edit it on the right, add or delete files there too. Binary assets
are stored and materialized but not editable in the browser.

Everything lives in the database; `data/skills_staging/` is a rebuildable
materialization, so the git working tree stays clean while you experiment
([ADR-0017](adr/0017-multi-file-staged-skills-and-remote-import.md)). Editing any
file — including a helper script — changes the skill's `condition_hash`, so arms
stay distinguishable.

### Improvements
Cross-run worklist for the improvement cycle: after a run's proposals are
synthesized, the **Save** button on the run detail snapshots them here (one
row per proposal, with run date and template version for comparing iterations).

Each row shows the **harness** that produced the run (claude, opencode, …), and
the toolbar can **filter by harness** — useful to work claude-only or
opencode-only batches, since the harness decides which files a fix should touch.
Select any subset — across runs and cases — and **Generate combined issue**
consolidates them, via one LLM pass plus the sanitizer pipeline, into a single
prefilled ml-python-base issue.

The generated issue opens with a deterministic **Target harness surface** block,
computed from the selection's harnesses (never by the LLM):

- all proposals from **one harness** → that harness's adapter (e.g. claude →
  `CLAUDE.md` + `.claude/`; opencode → `AGENTS.md` + `opencode.json`);
- **mixed harnesses** → the shared governed `.github/` layer (synced to every
  adapter);
- if any run used a **self-hosted model** (`gateway/…` executor), a note reminds
  that weaker models benefit from more explicit, front-loaded governance.

The same directive steers the LLM's `affected_artifacts`, so the issue lands in
the surface that actually influenced the runs. Details in
[improvement-cycle.md](improvement-cycle.md).

### Advanced Compare
Side-by-side runs, and an ad-hoc one: **no causal claim is implied unless the
conditions satisfy an experiment design**. The runs lined up here were not
necessarily matched on repository, model or repetition count, so a difference can
come from anything that differed between them. The screen says so at the top. To
make a claim, run an experiment. Below the built-in rows, every **registry score** either run
recorded appears with its provenance, and the winning cell follows each metric's
*declared direction* rather than the sign — a lower cost wins, a lower pass rate does
not.

**Share** ([ADR-0124](adr/0124-a-comparison-is-shared-from-the-browser-that-shows-it.md)).
With 2 to 4 finished runs picked, *Share* opens the comparison as something to send to
people outside the lab. A model comparison has the same button, with the first graded
run of each model.

- **Language** switches the report between Spanish and English, apart from the
  interface's own language.
- **Image**, **PDF** and **Copy text** give the same numbers in three forms: checks
  passed, cost and working time. None carries a lab brand or names a network.
- **Change the text** edits the names, the title, the summary and the findings. The
  figures in the table come from the runs and cannot be edited. You can add your own
  screenshot of each result there.
- **Film the games** shows for a browser game with a film route (`opencity-web-v1`).
  It plays the same route in each game, in your browser, and makes two pairs of
  pictures and a side-by-side video. Keep the tab in view while it films.
- A yellow notice names what to check before you publish. If it says that a final grade
  does not match its last step, validate that run again.

The judge's score is not in the report: it is a model's opinion. Nothing is stored, so
filming again is needed after you leave the page.

**Reading** ([ADR-0060](adr/0060-compare-can-ask-a-model-to-read-the-table.md)).
Under the table, *Explain this comparison* asks an LLM to say what the numbers mean:
whether anything improved, which cells were never measured rather than measured at
zero, what was held constant and what varied between these runs, and why a hand-picked
selection is not a causal claim. Six fixed sections, in English, over the same evidence
the table renders plus the run context it cannot show — the configuration each run
carried, its failed checks, the judge's rationale, and which governance docs and skills
it actually opened.

Nothing is generated until you press the button: an unread comparison is an empty box.
Pressing it again replaces the reading rather than adding one. The reading is stored
against the *set* of runs, so reordering the columns returns the same text and changing
one empties the box again. It is a **judgement** and is badged as one. The button waits
until every selected run has stopped.

Line up runs of the same case across models or harness conditions:

- Pick 2–4 runs; the **metrics table** shows case, models, prompt, objective
  result, final/composite score, tokens, cost, time, steps, and interventions —
  with the best cell per row highlighted.
- **The three skill rows are three conditions, not one.** *Skills removed* is an
  ablation, *skills added* is a staged skill, and *skills asked for* is the prompt
  telling the agent to invoke them
  ([ADR-0041](adr/0041-a-skill-under-test-is-invoked-not-just-available.md)). They
  are counted separately and labelled by direction because they point opposite
  ways: a column reading "24 skill(s)" under *removed* is the **bare** arm, and one
  reading "24 skill(s)" under *asked for* is the fullest **treatment**. A single
  direction-less "Ablation" count rendered those two identically, which reads as the
  exact inverse of what happened.
- The aggregated ranking by condition (% resolved, harness version, official
  reference) lives on the **Advanced → Benchmarks** leaderboard.

Typical use: run the same case with a new model and a previous one, then open
Compare to see the objective and cost deltas.

### Library
**Lab → Library** (`/library`) holds the runs you keep
([ADR-0112](adr/0112-runs-worth-keeping-live-in-a-library.md)). The **☆ Keep in
library** button on a finished run's page adds it, and clicking it again removes
it.

- **Never purged.** System → Storage's workspace purge skips a kept run, so it
  can still be played, continued with another model, or exported. Everything
  not kept can be purged to free space.
- **A card per run.** Each card shows the run's own first shot (or the grader's
  opening frame), an editable title and note, the models that built it, the
  grader's result, the size on disk, and Play, Open, Export and Remove.
- **Export to folder.** This copies the game, without caches or `.git`, to
  `data/exports/<run_id>/`. It adds a README (how to run it, the models and the
  prompt of every continuation) and `lab-run.json`. From there it is yours: `cd`
  into it, `git init`, and push it wherever you like. Exporting again never
  touches that folder: it writes a new one, `<run_id>-<timestamp>`.
- **Open in terminal.** After an export, this button opens your default
  terminal in the export's folder (ADR-0114). The API runs in Docker and cannot
  start programs on your computer, so a small helper does it from the host.
  `make app-up` starts the helper, `make app-down` stops it, and
  `make terminal-helper-start` starts it again after a reboot.
  - The button appears only when the lab is open at `localhost`, because the
    terminal opens on the computer that runs the lab.
  - On macOS it opens the app set to open shell scripts (Terminal unless you
    made iTerm2 or another app the default). On Linux it opens the
    distribution's default (`xdg-terminal-exec`, then `x-terminal-emulator`) or
    the first terminal it finds.
  - To pick another terminal, set `HARNESS_LAB_TERMINAL` before `make app-up`:
    an app name on macOS (`Ghostty`), a command on Linux.
- **Limits.** Ad hoc runs cannot be kept, because their files follow their own
  retention. A kept run cannot be retried under its own id, since that would
  replace the workspace it keeps. Continue it as a child run instead.

### Active now
**System → Active now** (`/system/active`) lists what the lab has running, with a
button to stop each one. It refreshes every 5 seconds.

- **Sandboxes**: Play games, terminals and desktops opened from a run. They stay
  up until someone stops them, so this is where a forgotten *Play* shows. *Open*
  goes to the running one; *Stop all* closes every one.
- **Runs**: queued (`pending`) or executing. *Cancel* is the run page's cancel:
  the run is graded on the work it left (ADR-0080). A queued run says what it is
  waiting for, and its own page shows the same line (ADR-0121):
  - the run or task holding its queue. A run whose agent has finished still holds
    it while the worker grades each step, although it already shows as completed;
  - how many tasks go before it;
  - the run on the other queue, when one of the two changes the lab's skills;
  - that no worker answers for its queue, or that it is in no queue. These two do
    not solve themselves: check Health, or cancel the run and retry it.

  Otherwise the run starts by itself. Cancelling it and creating it again does
  not make it start sooner. Behind a paused run it waits for you.
- **Pause and Continue** (here and on the run page, ADR-0122). *Pause* freezes a
  running run in the middle of its step, for example to close the laptop and move.
  *Continue* is enabled only while a run is paused, and the run goes on from the
  same point.
  - The pause does not count for the run's time, its time limits or its duration.
  - A paused run keeps its queue. The runs behind it wait until you continue or
    cancel it.
  - The computer may sleep, but not restart, and Docker must keep running. After a
    restart the run is failed, and *Continue from step N* on its page picks it up
    from the last step it finished. A single-step run starts over.
  - A run that is being graded cannot be paused. Grading survives sleep.
  - Closing the computer without pausing no longer cuts the run by itself: on
    waking it goes on, unless another run used the lab's skills meanwhile. The
    model request in flight may still fail, so pause first when you can.

The list comes from the lab's database (`GET /api/activity`), and the reason a run
waits from the queue itself (`GET /api/runs/{id}/waiting`). The API has no
docker socket, so on open, and on **Check containers**, the page asks the
worker to compare the sandbox rows with the containers docker really has
(`POST /api/activity/reconcile`). A row whose container is gone is marked stopped,
and a `harness-sandbox-` container that no row expects is removed. A sandbox
still starting within 3 minutes is left alone.

### Health
What the lab can reach, and where its generated state has drifted
([ADR-0018](adr/0018-health-and-drift-panel.md)). One row per check, worst first,
refreshing every 30 seconds:

- **AI gateway / Redis / Celery worker** — is the stack actually wired up. No worker
  reply means runs will sit in `pending`.
- **Docker runtime** — reported *by the worker*, because the API has no docker socket
  by design ([ADR-0002](adr/0002-celery-docker-per-run-execution.md)). Covers the socket
  itself and whether the runner image has been built.
- **Generated skill views** and **governed git tree** — the drift signals. A run that
  died mid-ablation leaves the tracked tree modified; this is where you see it.
- **Staged-skill materialization** and **model routing overlay** — the `data/`
  derivations. They tell you when a model you enabled is not routable yet, or when
  `data/skills_staging/` disagrees with the database.
- **Run queue** — runs active for over six hours, which usually means a worker died
  under them.
- **Langfuse tracing** — whether run traces are reaching Langfuse. Tracing switched
  off reads as `ok`: not using it is a choice, not a fault. It only warns when the
  lab *asked* for tracing and is not getting it — missing keys, or a host that does
  not answer. See [Langfuse observability](guide-langfuse-observability.md).

A failing row carries its own **repair button**. There are exactly five repairs —
re-sync skill views, rebuild the staging tree, refresh the model catalog, reconcile
stuck runs, build the runner image — and nothing else can be triggered from the
browser. Repairs are never automatic: `skills_sync` rewrites tracked files and
reconciling fails live runs, so both wait for you to ask.

**Build runner image** covers the one condition that used to send you to a
terminal on a fresh machine. The build runs on the worker (the only process with
the socket) against its own `/app` mount of the repo, takes a few minutes, and
does not hold the request open — re-check the panel when it finishes. Until the
image exists, creating a run is refused at preflight rather than queued and
killed milliseconds later.

### Settings
The backoffice: everything you would otherwise change with a shell on the server.

- **Gateway connection** — base URL and token, with **Test connection** probing the
  pair without saving it. Saved values take effect on the next request; no restart.
  Secrets are shown masked and are never sent back to the browser in the clear —
  leave a secret field blank to keep the stored value.
- **LM Studio (direct, no gateway)** — what the host at `LMSTUDIO_BASE_URL` is
  serving right now, read from its own API: model id, state, loaded context and
  maximum window. Nothing is adopted or stored; **Refresh from LM Studio** re-reads
  the server, so loading or ejecting a model there shows up here on the next click.
  Set the URL under *Local runtimes*, including the `/v1` segment — a run using one
  of these models is refused up front if the host is unreachable, the name is not
  served, the model is not loaded, or its window is under 32k. That strictness is
  deliberate: unlike the gateway probes there is no ambiguity to protect.
- **Model catalog** — **Refresh from gateway** adopts whatever LiteLLM serves right
  now. Each model can be renamed, enabled/disabled, or made the default. *Enabled*
  models are routed to opencode through a config overlay at run launch, so a model
  you enable here works immediately while `opencode.json` stays untouched
  ([ADR-0016](adr/0016-opencode-config-overlay-for-model-routing.md)). A model the
  gateway stopped serving is marked *not served* rather than deleted, so its label
  survives a provider being down. Ids the gateway routes to the same backend model
  are marked *merged into …* and appear once in the run picker;
  **Check context** measures the window a backend is really serving and flags
  anything under 32k, which run creation also refuses
  ([ADR-0020](adr/0020-context-window-preflight-and-alias-merge.md)).

  The catalog table and both run-form pickers are grouped by serving backend in a
  fixed order — **LM Studio (local) → Cloud → Ollama (rarely used)** — because the
  gateway serves ~40 aliases and a flat alphabetical list interleaved the local
  backend this lab runs on with `ollama-*` routes that are usually down. Within a
  group, models you can launch come before ones nothing can route, and models you
  have named come before ones still carrying their bare gateway id, so the default
  executor sits at the top of the menu rather than buried in it. Backends are
  matched by id prefix; anything unprefixed falls into Cloud, so a new backend
  shows up in the menu instead of disappearing from it.
- **Model defaults / Local runtimes / Harness credentials / Tracing** — the
  allowlisted slice of `.env` ([ADR-0014](adr/0014-web-editable-env-allowlist.md)).
  Every write is atomic and keeps a rolling backup in `data/app/env-backups/`.
  *Tracing* is where Langfuse is switched on: `LANGFUSE_ENABLED` plus both keys,
  and optionally `LANGFUSE_PROJECT_URL` so run pages can deep-link to a session
  ([guide](guide-langfuse-observability.md)).
- **Runtime facts** — `HARNESS_LAB_*` settings, read-only: they are cached at
  process start and changing them needs a restart. This includes
  `max_batch_runs` (default 50), the ceiling the run form reads to size a batch —
  the form reads it rather than mirroring it, so the two cannot disagree.

The password is deliberately **not** on this page: it is set on the server with
`make set-password`, so a stolen session cannot lock you out of your own lab
([ADR-0015](adr/0015-single-user-session-auth.md)). Until you set one, the lab runs
in *open mode* — every screen carries a banner, and anyone who can reach the address
can drive it. Once set, the app opens on a password prompt and the sidebar gains a
**Sign out** button; sessions last 7 days and `make set-password ROTATE=1`
invalidates all of them at once.

## Continuous-improvement cycle

The lab feeds improvements back to your harness repos: after a run's LLM audit,
`make improve RUN=<id>` synthesizes GitHub issue proposals from the "needs
improvement" signals (skills, governance docs, subagents), and `CREATE=1` files
them in `ml-python-base` / `harness-engineering-guide` on your approval. See
[improvement-cycle.md](improvement-cycle.md).

## Does the harness help? — worked example

The founding question, end to end. This is what happens between picking a case
and reading an answer.

**1. Pick the case.** *Evaluate → New evaluation → Evaluate a harness change*,
venue **This lab**. The case decides what can be measured at all:

- `tetris-v2` — ships ten pytest assertions through a `Game` contract, so
  `test_pass_rate` is a gradient and the judge's rubric is provable from checks.
- `cli-textstats-v1` — three exact-stdout checks, fast and cheap.
- An imported SWE-bench instance — one binary outcome (resolved / not).

**Before spending anything, ask whether the case has headroom for this model.**
If the bare model already solves it in every repetition, the design can only ever
show "no change" or a regression — the summary will say **No headroom**, and it
will be right. A case that a capable model passes bare is not a bad case; it is a
bad case *for that model*. This is the lever that decides whether you will see
anything: the same harness that does nothing for a strong model may carry a
smaller one, so pair a hard case with a strong model, or an easy one with a
small model.

**2. Pick the factor.** *Full harness* asks "does the whole thing earn its
keep?" — one number, attributable to no single part. If you want to know *which*
part, run the ladder instead (see the factor table above).

**3. Check the arms the wizard shows you.** With *Full harness* in the lab venue:

| | control `bare` | treatment `full-harness` |
|---|---|---|
| workspace | empty, governance masked in the container | the lab root |
| prompt | `default` — the task, nothing about the harness | `harness` — the same task with the preamble |
| skills | none visible | the whole catalog |
| activation | never | on by default, naming the catalog each step |

**4. Repetitions.** 1 explores, 2 is a judgement, 5 is a validation. At roughly
$0.25–$3 per run depending on the case and model, a 2-arm × 1-case × 2-repetition
design is four runs.

**5. Launch, then read in this order:**

1. **The validity card**, if there is one. *The treatment never happened* means
   the harness arm invoked no skill — the comparison measured availability, not
   use, whatever the numbers below say. *No headroom* means the case could not
   have shown an improvement.
2. **The verdict's highlights**: success and `test_pass_rate` (did it work),
   then `cost_usd` and `billed_tokens` (what it cost). ▲/▼ follow each metric's
   declared direction, so a fall in cost is green and a fall in pass rate is not.
3. **Read this experiment** for the same thing in prose, including the explicit
   list of what each arm read and invoked and what it did not.
4. **The case matrix**, when there is more than one case: an average of "+8
   points" can be "fixed four, broke two".

**What a null result means.** "Both arms passed, the harness cost 2.6×" is a real
finding about *this case and this model*, not a broken experiment — and the two
most common reasons for it are visible on the same page: the case had no headroom,
or the harness was never actually used. Fix whichever the validity card names
before concluding anything about the harness itself.

## Testing a new model — worked example

Fastest path, no gateway: load the model in LM Studio with an explicit context
length, press **Refresh from LM Studio** on the Settings page, and pick it from the
**LM Studio (direct, no gateway)** group in the run form. Use the gateway path below
when you want the run's traces and costs in Langfuse.

1. Register the model in your LiteLLM gateway (your ai-gateway).
2. Settings → **Refresh from gateway**. The model is adopted, enabled and routable
   immediately; `opencode.json` is not touched. (Once it earns its keep, run
   `make sync-gateway-models` to curate it into the tracked map for the CLI lane —
   that is a promotion, not a prerequisite.)
3. Advanced → Runs → New run → pick a case (e.g. `pytest-dev__pytest-10051` or
   `cli-textstats-v1`), set **Executor model** to the new model, Create run.
4. Repeat with the previous model (same case + prompt).
5. Compare → select both runs → read the objective/score/cost deltas.

# Ad hoc tasks — run a real task on your own repository

Use the lab for everyday work, not only benchmarks. Pick a folder on this
machine, write what you want done, run it with any harness and model, review
the change, and apply it to your folder with one button — or copy a command and
apply it yourself. Every run is measured, so you can run the same task again
with another model and compare what each cost.

Decision records: [ADR-0095](adr/0095-an-adhoc-task-runs-on-a-copy-and-is-applied-on-request.md),
[ADR-0100](adr/0100-an-adhoc-task-carries-its-skill-to-try-and-can-review-a-pull-request.md)
(skill to try at creation, its version per run, pull-request reviews),
[ADR-0119](adr/0119-an-adhoc-task-can-start-from-a-folder-without-git.md)
(folders without git, kept runs, new empty folders).

## Before you start

- The folder can be a git repository with at least one commit, or any folder
  without git (see [Folders without git](#folders-without-git)). A pull-request
  review needs git.
- It must sit under the local sources root: `HARNESS_LAB_LOCAL_SOURCES_DIR` in
  `.env` (default: the folder the lab itself lives in). Change it and restart
  with `make app-up`.
- Docker Desktop must share that folder (Settings → Resources → File sharing).
  The picker reads it read-only; **Apply** mounts the one folder read-write for
  a few seconds.
- After pulling this change, run `make app-up` (or `docker compose up -d`) so
  the API and workers reload and the worker gets the new environment variable.

## The flow

1. **Ad hoc tasks → New task.** Pick the **starting point**:
   - **A folder on this machine** — browse to it. For a git folder the lab
     shows its branch, HEAD and any uncommitted files. **Uncommitted changes
     are not copied**: the agent works on your last commit, so commit or stash
     first if the task depends on them. A folder without git shows how much
     the lab will import.
   - **A run from the library** — a kept run. The lab exports it to a new
     folder in `data/exports/` and the task starts there. **New ad hoc task**
     on a library card opens this form with the run already picked.
   - **A new empty folder** — the lab creates `data/exports/<name>/` and the
     task starts there, to build something from scratch.
2. **Write the prompt** (*Free task*), or switch to **Review a PR** (see
   [below](#review-a-pull-request)). One thing per task, the acceptance criterion,
   and the files involved if you know them. Optional: setup commands (run in the
   copy before the agent, e.g. `uv sync`) and verification commands (your tests).
   - **Skill to try (optional)** — a staged skill from the Skills page, and whether
     to tell the agent to use it. It is preselected every time you run this task;
     each run can still change it.
3. **Create task.** The lab copies the folder into
   `data/checkouts/adhoc-<name>-NNN` and pins your HEAD (a folder without git
   is committed there as a snapshot). Your folder is not touched.
4. **Run with…** a harness, model and effort. The panel says where your code
   goes: a cloud model sends it to that provider; an `lmstudio/` or `ollama/`
   model keeps it on this machine. Then pick the **agent harness**:
   - **Your repo** (default) — only what your repository ships: its
     `CLAUDE.md`, skills and agents, if any. Nothing from the lab.
   - **Lab minimal** — the lab's harness with the minimal profile (7 skills:
     plan, debug, verify, research, review).
   - **Lab full** — the lab's whole harness, every skill plus its subagents.
   - **Skill to try** (optional) — one staged skill from the Skills page on
     top of any level; tick **Tell the agent to use it** to require it. It
     starts as the one picked when the task was created.

   The lab's harness goes into the copy only. If your repo has a `CLAUDE.md`,
   the copy's is replaced (yours is kept beside it as `CLAUDE.md.native.bak`).
   None of it is in the change you apply, not even an edit the agent makes to
   a lab skill. Run the same task at two levels with the same model to see
   what the harness changes.
5. **Review.** When the run ends you get the changed files with flags worth a
   second look (lockfile, CI, deleted, binary, secret-like, large) and the diff.
   Then choose:
   - **Apply to my repo** — writes the change into your folder as uncommitted
     edits. Nothing is committed, staged or branched; you commit it yourself.
     It is refused, with the reason, when you have uncommitted changes in a
     file it touches, a merge or rebase in progress, or the change no longer
     fits your files. A refused apply writes nothing.
   - **Undo** — reverses an applied change while those files are unchanged.
   - **Copy command** — `git -C <folder> apply --3way <patch>` for your own
     terminal; `--3way` lets you resolve a conflict the button refuses.
   - **Approve without applying**, **Reject** (with a reason) or **Discard**.
6. **Evaluate it** (under the review): **Terminal** and **Desktop** open a copy
   of the run's workspace to run the tests, start the app or play the game;
   **Grade with the LLM judge** scores it 0-10 against the task itself (one
   model call); **Run the LLM audit** explains how the agent worked and which
   skills it opened.
7. **Run again with another model — or another version of the skill.** Every
   run of a task starts from the same commit, so the table compares like with
   like: agent harness, the skill tried as `name@<version>` (a `*` marks a
   required skill), tokens, cost (real, estimated for subscriptions, $0 for
   local models), minutes, files and lines changed, decision, apply state.
   Editing a staged skill changes its version, so v1 and v2 show apart.

## Folders without git

A folder with no `.git` is imported as a **snapshot**: the lab copies it into
its own checkout and commits it there as `harness-lab`, so every run starts
from the same files. Your folder gets no `.git` and no commit.

- **What is left out of the copy.** Dependency, build and cache folders
  (`node_modules`, `.venv`, `__pycache__`, `.godot`, …) and private files
  (`.env` and `.env.*`, `.envrc`, `.npmrc`, `.pypirc`, `.netrc`, `*.pem`,
  `*.key`, `*.p12`, `*.pfx`, `id_rsa`-style keys) are left out;
  `.env.example` and other templates stay. A `.gitignore` in the folder also
  applies.
- **Size limit.** A folder over `HARNESS_LAB_ADHOC_SNAPSHOT_MAX_MB` (default
  2048 MB, not counting what is left out) is refused, naming its largest
  subfolders. A folder that holds the lab itself is refused too: pick a
  folder inside it, or one beside the lab.
- **Apply** writes the change only if every file it touches still holds what
  the snapshot held: if you edited one since creating the task, Apply refuses
  and names it. Start a new task from the folder as it is now. **Undo** works
  as for a git folder.
- **Copy command** is `GIT_CEILING_DIRECTORIES=<parent> git -C <folder> apply
  <patch>`. The ceiling stops git from using a repository around the folder:
  `data/exports/` sits inside the lab's own.
- **A kept run's export** is a fresh copy each time; the run itself, as graded,
  never changes. Open the export in a terminal from the library to work there
  yourself between runs.

## Review a pull request

**New task → Review a PR** builds a review task from a PR whose head is already
in your folder. The lab never fetches from GitHub: it has no credential for
your remote. Fetch the head first, without checking it out:

```bash
git -C <folder> fetch origin pull/651/head:pr-651
```

Then fill in the PR number, the head (`pr-651`), the base branch (default
`origin/main`), and paste the title and description: the run has no GitHub
access, and the intent is half of a review. Pick a depth (quick, standard,
deep) and, usually, the review skill to try.

The lab finds where the head leaves the base in your folder (read-only), pins
the task at the head, and writes the prompt with that range **by commit**,
`<merge-base>...HEAD`. A range written as `origin/main...HEAD` would fail
inside the run: its workspace is a clone of the lab's copy and has no
`origin/*` branches. The agent writes `review.json`; there is nothing to apply,
so **Reject** the run once you have read it.

To compare: run the task with no skill, then with the skill, then edit the
skill and run again, all on the same model. Read each run's `review.json` in
the diff and the judge's grade. Runs only measure the review itself; posting
comments to GitHub happens outside the lab.

## What is kept, and for how long

| | Kept |
|---|---|
| Always (database) | prompt, harness, model, effort, tokens, cost, time, turns, files/lines changed, decision and reason, apply state, judge score |
| Until rejected/discarded, or 7 days | the whole run: workspace (sandbox), steps (skills used), diff and logs (audit, judge) |
| Applied changes past 7 days | only `change.patch` (a few KB), so Undo works |

Rejected and discarded runs lose their files immediately. Change the retention
with `HARNESS_LAB_ADHOC_RETENTION_DAYS`.

### Keeping only the tasks you want

Star a task (in the list, or **Keep** on its page) to keep it. **Delete
unkept** on the task list deletes every other task at once and reports the
space freed. **Delete** on a row, or **Delete task** on its page, removes one.

Deleting a task removes its copy, its runs and its metrics; your folder is
never touched. Tasks with a run still going, or with a change applied to your
folder, are skipped by **Delete unkept** and say why: undo the change (or let
the run finish) first. A kept task's run files still follow the retention
above; keeping is about the task and its measurements.

## Storage page

**System → Storage** shows disk use by category and offers purges:

- **Expired ad hoc files** and **all ad hoc files** — metrics stay.
- **Sandbox copies** of stopped sandboxes.
- **Benchmark workspaces** ("light mode") — deletes the workspace copy of
  finished benchmark runs older than N days. Diff, logs, steps, usage and
  scores stay; those runs can no longer open a sandbox, be re-validated or be
  continued. The run is marked `purged_at`.

## What can go wrong

| Symptom | Cause | Fix |
|---|---|---|
| "is outside the local sources root" | the folder is not under `HARNESS_LAB_LOCAL_SOURCES_DIR` | point the variable at a parent folder and restart |
| Apply fails with "could not mount your folder" | Docker Desktop does not share it | add it under File sharing |
| "uncommitted changes in files this change touches" | your work in progress overlaps the change | commit or stash, then apply |
| "does not fit your current files" | you changed the same lines since the task was created | use the copy command (`--3way`) and resolve, or create a new task on your new HEAD |
| "Interrupted by a worker restart" | the stack restarted during an apply | check the files the change touches (`git status`, if the folder has git) before trying again |
| The run did not see my latest edit | only commits are copied (or, without git, the folder as it was at task creation) | commit, then create a new task |
| "changed since the task was created" (folder without git) | you edited a file the change touches | create a new task from the folder as it is now |
| "too big to import" | the folder without git is over the snapshot limit | pick a subfolder, or raise `HARNESS_LAB_ADHOC_SNAPSHOT_MAX_MB` |

## Measuring with it

One run of one task is an anecdote. The useful numbers are aggregates over many
tasks: acceptance rate, cost per accepted change, and runs until acceptance, by
harness and model. Ad hoc runs never enter the leaderboard or experiments.
Aggregate by harness and model, never by person.

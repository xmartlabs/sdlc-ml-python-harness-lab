# ADR-0119: An ad hoc task can start from a folder without git

- **Status:** Accepted
- **Date:** 2026-12-17
- **Deciders:** Marcos Soto
- **Amends:** [ADR-0095](0095-an-adhoc-task-runs-on-a-copy-and-is-applied-on-request.md)
- **Related:** [ADR-0100](0100-an-adhoc-task-carries-its-skill-to-try-and-can-review-a-pull-request.md),
  [ADR-0112](0112-runs-worth-keeping-live-in-a-library.md),
  [ADR-0114](0114-a-host-helper-opens-an-export-in-a-terminal.md),
  plan [2026-12-17-adhoc-folder-import](../plans/2026-12-17-adhoc-folder-import.md),
  guide [guide-adhoc-tasks.md](../guide-adhoc-tasks.md)

## Context

The lab is offered as "run a task on folder X, with or without skills, and see
what it cost and how good it was". ADR-0095 built that on `git clone`: a task
had to start from a git repository with a commit. Two folders the operator
works in every day are not repositories:

1. **A library export** (`data/exports/<run>/`, ADR-0112). The export leaves
   `.git` out on purpose, so continuing a kept game as an ad hoc task was
   refused with "is not a git repository".
2. **A folder that is not a project yet**: notes, a client's handover, a new
   empty folder to start something in.

Git did three jobs in an ad hoc task: (a) the fixed starting point every run
clones, (b) `change.patch`, built in the run's own workspace, and (c) Apply and
Undo in the operator's folder, guarded by `git status`. Only (a) and (c) need
the operator's folder to be a repository.

## Decision

**A folder without git is imported as a snapshot: the lab copies it into its
own checkout and commits it there. Apply on such a task checks every touched
file against that snapshot's content instead of asking `git status`.**

1. **Snapshot import.** The folder is copied into
   `data/checkouts/adhoc-<slug>-NNN/`. The copy leaves out:
   - dependency, build and cache folders (`adhoc_git.NOISE_DIRS` and the
     library's `EXPORT_SKIP`), including nested `.git` folders;
   - private files a git folder would never have committed: `.env` and
     `.env.*` (templates such as `.env.example` stay), `.envrc`, `.npmrc`,
     `.pypirc`, `.netrc`, `*.pem`, `*.key`, `*.p12`, `*.pfx` and `id_rsa`-style
     keys. The snapshot is what the agent reads, which may be a
     cloud model.

   Symlinks are copied as links, never followed. The lab runs `git init`, then
   `git add -A` (the folder's own `.gitignore` applies), then one commit as
   `harness-lab` (`--allow-empty`, so an empty folder works). That commit is
   the task's `base_commit`; runs, patch, metrics, judge and comparison work
   unchanged. The operator's folder is only read. A folder over
   `HARNESS_LAB_ADHOC_SNAPSHOT_MAX_MB` (default 2048, counted without what is
   left out) is refused, naming its largest subfolders. So is a folder that
   holds the lab itself (possible when the local sources root sits above the
   lab): its copy would land inside it and copy itself until the path is too
   long.
2. **Three starting points.** `POST /api/adhoc/tasks` takes exactly one:
   - `source`: a folder under the local sources root, git or not.
   - `library_run_id`: the kept run is exported now to a new folder, as the
     library's Export does, and the task starts there. Apply writes into that
     export. The run's workspace, which was graded, is never written.
   - `new_folder`: an empty `data/exports/<name>/` is created and the task
     starts there.

   The last two live in `data/exports/` because the API mounts the local
   sources root read-only, and the terminal helper (ADR-0114) already opens
   folders there. `AdhocTask.source_root` says what `source_path` is relative
   to: `local` (every older task) or `exports`. `AdhocTask.snapshot` marks the
   imported copy. A pull-request review still needs a git folder.
3. **Apply and Undo without git.** They use the same one-shot container, patch
   and lease. In snapshot mode, `adhoc_git` skips the checks that only make
   sense in a repository: an operation in progress, the index lock, HEAD moved,
   and `git status`. Instead, every file the patch touches must hold exactly
   the bytes of its blob in the snapshot commit, read from the lab's checkout
   (`""` means the file must not exist). Undo keeps its applied-hash guard. If
   the lab's copy is gone, Apply refuses rather than guessing. The printed
   command is
   `GIT_CEILING_DIRECTORIES=<parent> git -C <folder> apply <patch>`.
4. **Git never looks above the operator's folder.** Every `git apply` on it now
   runs with `GIT_CEILING_DIRECTORIES` at the folder's parent. `data/exports/`
   sits inside the lab's own repository. Discovering that repository,
   `git apply` reads every path as outside the current directory and skips it,
   so `--check` passed on a patch that did not fit (reproduced in a test). For
   a git folder, the ceiling changes nothing.
5. **A rename is a deletion plus an addition in `change.patch`**
   (`--no-renames`). `git apply --numstat` names only a rename's new path, so
   the old one escaped every check on the operator's folder: `git status`
   overlap, applied hashes, and now the snapshot guard. This applies to git
   tasks as well.

## Consequences

- A kept run can be continued as an ad hoc task, with any harness, model and
  skill, and compared like any other task. The operator's edits made in the
  export after creating the task are protected file by file.
- A snapshot task cannot see "how far the folder moved". Its detail says it is
  an imported copy. A second task on the same folder takes a new snapshot.
- Ignored files are copied into the lab's checkout but not committed, so runs
  never see them. They cost disk until the task is deleted.
- A `.gitattributes` that normalises line endings could make a snapshot blob
  differ from the file on disk. Apply then refuses: a false refusal, never a
  silent overwrite.
- Migration: two `adhoctask` columns, added in place with defaults
  (`source_root='local'`, `snapshot=0`).

## Alternatives considered

- **`git init` in the operator's folder.** It writes `.git` and a commit into
  their folder, which ADR-0095's rule and the authorship rule both forbid.
- **Teach the runner to diff directories without git.** This means a second
  patch format and a second apply path, drifting from the one every run uses.
  The snapshot commit makes the folder look like any other task to the rest of
  the lab.
- **Store a manifest of file hashes at import.** The snapshot commit already
  is that manifest, and it cannot disagree with what the runs started from.
- **Only offer the patch for a non-git folder.** This is safer, but it leaves
  the loop "run, review, apply, run again" broken exactly where the operator
  asked for it.

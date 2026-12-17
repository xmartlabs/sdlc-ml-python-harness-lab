# Ad hoc tasks on any folder (2026-12-17)

**Goal:** an ad hoc task can start from a folder without git — any folder under
the local sources root, a kept run from the library, or a new empty folder — so
"run a task on folder X, with or without skills" works on every folder, not only
on git repositories. Decided with the operator on 2026-12-17; recorded as
ADR-0119 (amends ADR-0095).

## Why it was missing

ADR-0095 builds an ad hoc task from `git clone` of the operator's folder, pinned
at HEAD. A library export (`data/exports/<run>/`) never has `.git`
(`library_service.EXPORT_SKIP`), so continuing a kept game as an ad hoc task was
refused with "is not a git repository". Git was used for three things:

1. **The fixed starting point** every run of the task clones (comparability).
2. **`change.patch`**, diffed in the run's own workspace, which the runner always
   commits as `harness-lab`. Independent of the operator's folder.
3. **Apply and Undo** in the operator's folder: `git apply`, guarded by
   `git status` (no uncommitted edit in a touched file).

Only 1 and 3 need the operator's folder to be a repository.

## Design

### 1. Snapshot import (replaces the clone when there is no `.git`)

- Copy the folder into `data/checkouts/adhoc-<slug>-NNN/` without dependency and
  cache directories (`adhoc_git.NOISE_DIRS` ∪ `library_service.EXPORT_SKIP`).
  Symlinks are copied as links, never followed.
- `git init`, `git add -A` (the folder's own `.gitignore` applies), one commit as
  `harness-lab` (`--allow-empty`, so an empty folder works). That commit is the
  task's `base_commit`; the rest of the pipeline is unchanged.
- Refuse a folder above `HARNESS_LAB_ADHOC_SNAPSHOT_MAX_MB` (default 2048),
  naming the largest subfolders.
- `AdhocTask.snapshot = True`. The operator's folder is only read.
- The snapshot commit doubles as the manifest: the expected content of a file at
  Apply time is its blob in that commit, read from the lab's copy.

### 2. Where a task can start

`AdhocTask.source_root` says what `source_path` is relative to:

- `local` (default, every task before this change): the local sources root.
- `exports`: `data/exports/`. Used by the two new starting points, so they work
  whatever `HARNESS_LAB_LOCAL_SOURCES_DIR` is.

`POST /api/adhoc/tasks` takes exactly one of:

- `source` — a folder under the local sources root, git or not;
- `library_run_id` — export the kept run (a new `data/exports/` folder, as the
  library's Export does) and start from that export. Apply writes into the
  export; the run's workspace, which was graded, is never touched;
- `new_folder` — create `data/exports/<name>/` empty and start from it. Under
  `data/exports/` because the API mounts the local sources root read-only, and
  the terminal helper (ADR-0114) already opens folders there.

A pull-request review still needs a git folder.

### 3. Apply and Undo on a snapshot task

Same one-shot container, same patch, same lease. In snapshot mode
`adhoc_git.check_apply` skips the git-only checks (operation in progress, index
lock, HEAD moved, `git status`) and instead requires, for every touched file,
that its SHA-256 equals the snapshot's (`""` = must not exist). Undo keeps its
applied-hash guard. Every `git apply` on the operator's folder runs with
`GIT_CEILING_DIRECTORIES` at the folder's parent: `data/exports/` sits inside
the lab's own repository, and a `git apply --check` that discovered it would
treat every path as outside the directory and pass vacuously. The printed
command becomes `GIT_CEILING_DIRECTORIES=<parent> git -C <folder> apply <patch>`.

### 4. Unchanged

Harness levels (repo / minimal / full), skill to try, metrics, judge, comparison
table, retention, delete unkept.

### Out of scope

Uploading a zip. Including a git folder's uncommitted changes (the snapshot
could serve it later).

## Phases

1. `adhoc_git`: snapshot mode in `check_apply` / `apply_patch` / CLI; ceiling
   env on every apply call. Tests in `test_adhoc_git.py`, including a non-git
   folder nested inside a git repository.
2. `adhoc_service`: `_snapshot_folder`, `source_root` resolution
   (`task_folder`, `task_host_folder`), `create_task` starting points,
   `inspect_source` size report, `apply_check` / worker passing snapshot hashes,
   `apply_command`. Model columns + in-place migration. Tests in
   `test_adhoc_service.py`.
3. `adhoc_apply` / `tasks.apply_adhoc_change`: host folder and lease by root,
   snapshot hashes, snapshot flag to the container.
4. API: `AdhocTaskCreate` fields; `GET /api/adhoc/source` snapshot fields.
5. Frontend: starting point in the New task form (folder / kept run / new
   folder), non-git notice, "New ad hoc task" on library entries.
6. Docs: ADR-0119, `guide-adhoc-tasks.md`, `memory/learnings.md`.
7. Verify: `make check`, frontend build, one live run on a library export
   with a cheap model, Apply and Undo.

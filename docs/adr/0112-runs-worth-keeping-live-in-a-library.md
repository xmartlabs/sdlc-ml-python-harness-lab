# ADR-0112: Runs worth keeping live in a library; the rest can be purged

## Status

Accepted, 2026-12-12.

## Context

`data/runs` held 6.6 GB over 202 runs on 2026-12-12. A SWE-bench run takes
about 300 MB and a 3D game about 200 MB. The *Storage* purge (ADR-0095) frees
space by deleting finished runs' workspaces and keeping their measurements. It
could not tell a run the operator wants to keep from one they never want to see
again. A game built by a model is something to play, continue with another
model (ADR-0110) and show, and the purge would have deleted it like any other
workspace.

## Decision

- **Keeping a run.** A `LibraryEntry` (run id, title, note) marks a run as kept.
  - Only a finished run with its workspace can be kept, since there is nothing
    else to keep.
  - An ad hoc run cannot be kept. Its files follow the ad hoc retention
    (ADR-0095), which purges them once decided or after
    `adhoc_retention_days`. The way to keep its change is to apply it.
  - A kept run is not retried under its own id. Scratch wipes its workspace,
    continue restores an earlier step and resume reruns over it, so `retry_run`
    refuses all three. Continuing it as a child run (ADR-0110) leaves it
    untouched.
  - The ★ on the run page adds it to the library or removes it.
- **The purge skips kept runs.** The workspace purge never touches a kept run.
  Removing a run from the library makes it purgeable again.
- **The Library page** (`/library`, in the Lab menu) shows each kept run as a
  card:
  - a picture: the run's own first shot in `shots/`, or else the grader's
    opening frame;
  - its title and note, editable in place;
  - the models that built it, along its chain of continuations;
  - the grader's result and its size on disk;
  - Play, Open, Export and Remove.
- **Export to a folder, with no git.**
  - *Export* copies the kept run's workspace to `data/exports/<run_id>/`,
    leaving out caches and lab-private folders (`.godot`, `.local`, `.cache`,
    `.lab-grade`, `.git`, virtualenvs).
  - It adds a README: title, note, grader result, how to run it, the models and
    the prompts of every continuation.
  - It adds `lab-run.json` with the same facts.
  - An export never replaces an earlier one, where the operator may have
    committed or edited. A later export of the same run goes to
    `data/exports/<run_id>-<UTC timestamp>/`.
  - The lab does no git there. The operator takes the folder and versions or
    publishes it with their own tools.
  - `data/exports/` is ignored by the lab's own git.

## Consequences

- Space is now reclaimed by keeping what matters and purging the rest, not by
  age alone.
- An export is a copy, so deleting the run later does not touch it. *Storage*
  lists exports as their own category, to delete by hand.
- Only the kept run's own workspace is protected. Its ancestors can be purged,
  because a continuation copies only its parent's workspace, and the export
  README keeps the whole chain's prompts.
- Pushing an export to a repository, and continuing from there with
  `target_repo_id`, is left to the operator. It needs git credentials and a
  choice of repository that the lab does not need to own.

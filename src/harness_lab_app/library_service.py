"""The library: runs the operator keeps, and a way to take one away (ADR-0112).

A run is kept by adding it to the library. Its workspace is then exempt from
the storage purges (``storage_service``), so the game it holds can still be
played, continued or exported. Everything else follows the purges as before.

Exporting copies a kept run's workspace, without caches, into
``data/exports/<run_id>/`` with a short write-up of where it came from. The lab
does no git there: the operator takes the folder wherever they want.
"""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlmodel import Session, select

from harness_lab_app.case_profile import (
    CaseProfileError,
    play_command_for,
    play_web_for,
)
from harness_lab_app.config import get_settings
from harness_lab_app.models import (
    Case,
    LibraryEntry,
    Run,
    RunConfig,
    RunState,
    Validation,
    utc_now,
)
from harness_lab_app.storage_service import tree_bytes

# Only a run nothing still writes to can be kept: its workspace is final.
KEEPABLE_STATES = {
    RunState.completed,
    RunState.failed,
    RunState.cancelled,
    RunState.awaiting_manual_score,
}
# Regenerable or private to the lab: never part of an export.
EXPORT_SKIP = {
    ".git",
    ".godot",
    ".local",
    ".cache",
    ".lab-grade",
    ".venv",
    "__pycache__",
    "node_modules",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
}
# A run's chain of continuations is short; this only stops a corrupt cycle.
_MAX_CHAIN = 50


class LibraryError(ValueError):
    """A library request that cannot be honoured as asked."""


class LibraryService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.settings = get_settings()

    # ---- keeping ---------------------------------------------------------

    def kept_ids(self) -> set[str]:
        return {entry.run_id for entry in self.session.exec(select(LibraryEntry))}

    def get(self, run_id: str) -> LibraryEntry | None:
        return self.session.exec(
            select(LibraryEntry).where(LibraryEntry.run_id == run_id)
        ).first()

    def keep(
        self, run_id: str, title: str | None = None, note: str | None = None
    ) -> LibraryEntry:
        """Add a run to the library, or update its title and note."""
        from harness_lab_app.adhoc_service import is_adhoc_id

        run = self._run(run_id)
        entry = self.get(run_id)
        if entry is None:
            if is_adhoc_id(run_id):
                # Ad hoc runs follow their own retention (ADR-0095): their
                # files are purged once decided or past adhoc_retention_days,
                # whatever the library says. Keep the change by applying it.
                raise LibraryError(
                    f"Run '{run_id}' is an ad hoc run: its files follow the ad hoc "
                    "retention, not the library. Apply the change to your folder "
                    "to keep it."
                )
            if run.state not in KEEPABLE_STATES:
                raise LibraryError(
                    f"Run '{run_id}' is {run.state.value}; keep it once it finishes."
                )
            if not self._workspace(run_id).is_dir():
                raise LibraryError(
                    f"Run '{run_id}' has no workspace left (purged or never "
                    "produced), so there is nothing to keep."
                )
            entry = LibraryEntry(run_id=run_id, title=self._default_title(run))
        if title is not None and title.strip():
            entry.title = title.strip()
        if note is not None:
            entry.note = note.strip()
        entry.updated_at = utc_now()
        self.session.add(entry)
        self.session.commit()
        self.session.refresh(entry)
        return entry

    def remove(self, run_id: str) -> None:
        entry = self.get(run_id)
        if entry is not None:
            self.session.delete(entry)
            self.session.commit()

    # ---- reading ---------------------------------------------------------

    def entries(self) -> list[dict[str, Any]]:
        entries = self.session.exec(select(LibraryEntry)).all()
        rows = [self.describe(entry) for entry in entries]
        return sorted(rows, key=lambda row: row["updated_at"], reverse=True)

    def describe(self, entry: LibraryEntry) -> dict[str, Any]:
        run = self.session.exec(select(Run).where(Run.run_id == entry.run_id)).first()
        config = self._config(run)
        chain = self.chain(entry.run_id)
        return {
            "run_id": entry.run_id,
            "title": entry.title,
            "note": entry.note,
            "created_at": entry.created_at,
            "updated_at": entry.updated_at,
            "case_id": config.case_id if config else "",
            "harness": config.harness if config else "",
            "model": (config.executor_model or "") if config else "",
            "state": str(run.state) if run else "deleted",
            "chain": chain,
            "grader": self._grader(entry.run_id),
            "has_workspace": self._workspace(entry.run_id).is_dir(),
            "bytes": tree_bytes(self.settings.data_runs_dir / entry.run_id),
            "has_cover": self.cover_path(entry.run_id) is not None,
            # Either kind of game: one a desktop launches, or a page (ADR-0117).
            "playable": bool(self._play_command(config) or self._play_web(config)),
        }

    def chain(self, run_id: str) -> list[dict[str, str]]:
        """The run and the runs it continues, oldest first."""
        out: list[dict[str, str]] = []
        current: str | None = run_id
        while current and len(out) < _MAX_CHAIN:
            run = self.session.exec(select(Run).where(Run.run_id == current)).first()
            if run is None:
                break
            config = self._config(run)
            out.append(
                {
                    "run_id": run.run_id,
                    "model": (config.executor_model or "") if config else "",
                    "harness": config.harness if config else "",
                    "prompt": (config.continuation_prompt or "") if config else "",
                }
            )
            current = run.parent_run_id
        return list(reversed(out))

    def cover_path(self, run_id: str) -> Path | None:
        """A picture of the run: its own hero shot, else the grader's opening frame."""
        workspace = self._workspace(run_id)
        shots = workspace / "shots"
        if shots.is_dir():
            pictures = sorted(
                path
                for path in shots.glob("*.png")
                if path.is_file()
                and not path.is_symlink()
                and not path.name.startswith("before")
            )
            if pictures:
                return pictures[0]
        start = workspace / ".lab-grade" / "shots" / "start.png"
        if start.is_file() and not start.is_symlink():
            return start
        return None

    # ---- exporting -------------------------------------------------------

    def export(self, run_id: str) -> dict[str, Any]:
        """Copy a kept run, without caches, into ``data/exports/<run_id>/``.

        An existing export is never replaced: the operator may have committed
        or edited there. A later export goes to ``<run_id>-<UTC timestamp>/``.
        """
        entry = self.get(run_id)
        if entry is None:
            raise LibraryError(f"Run '{run_id}' is not in the library; keep it first.")
        workspace = self._workspace(run_id)
        if not workspace.is_dir():
            raise LibraryError(f"Run '{run_id}' has no workspace left to export.")
        exports = self.settings.exports_dir
        folder = run_id
        target = exports / folder
        if target.exists():
            stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
            folder = f"{run_id}-{stamp}"
            target = exports / folder
        if target.resolve().parent != exports.resolve() or target.exists():
            raise LibraryError(f"Refusing to export to {target}.")
        exports.mkdir(parents=True, exist_ok=True)
        shutil.copytree(
            workspace,
            target,
            symlinks=True,
            ignore=lambda _dir, names: [name for name in names if name in EXPORT_SKIP],
        )
        details = self.describe(entry)
        run = self._run(run_id)
        play = self._play_command(self._config(run))
        readme = "README.md" if not (target / "README.md").exists() else "LAB_RUN.md"
        (target / readme).write_text(_write_up(details, play), encoding="utf-8")
        (target / "lab-run.json").write_text(
            json.dumps(
                {
                    "run_id": run_id,
                    "title": details["title"],
                    "note": details["note"],
                    "case_id": details["case_id"],
                    "grader": details["grader"],
                    "chain": details["chain"],
                    "exported_at": datetime.now(UTC).isoformat(),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        files = sum(1 for path in target.rglob("*") if path.is_file())
        host_root = self.settings.host_repo_root
        shown = Path(host_root) / "data" / "exports" / folder if host_root else target
        return {
            "run_id": run_id,
            "folder": folder,
            "path": str(shown),
            "files": files,
            "bytes": tree_bytes(target),
        }

    # ---- helpers ---------------------------------------------------------

    def _run(self, run_id: str) -> Run:
        run = self.session.exec(select(Run).where(Run.run_id == run_id)).first()
        if run is None:
            raise LookupError(f"Run '{run_id}' not found")
        return run

    def _config(self, run: Run | None) -> RunConfig | None:
        if run is None:
            return None
        return self.session.get(RunConfig, run.run_config_id)

    def _workspace(self, run_id: str) -> Path:
        return self.settings.data_runs_dir / run_id / "workspace"

    def _grader(self, run_id: str) -> str:
        row = self.session.exec(
            select(Validation).where(Validation.run_id == run_id)
        ).first()
        if row is None:
            return ""
        return str((row.objective or {}).get("summary") or "")

    def _case(self, config: RunConfig | None) -> Case | None:
        if config is None:
            return None
        return self.session.exec(
            select(Case).where(Case.case_id == config.case_id)
        ).first()

    def _play_command(self, config: RunConfig | None) -> str:
        case = self._case(config)
        if case is None:
            return ""
        try:
            return play_command_for(case)
        except CaseProfileError:
            return ""

    def _play_web(self, config: RunConfig | None) -> str:
        case = self._case(config)
        if case is None:
            return ""
        try:
            return play_web_for(case)
        except CaseProfileError:
            return ""

    def _default_title(self, run: Run) -> str:
        config = self._config(run)
        if config is None:
            return run.run_id
        model = (config.executor_model or "").removeprefix("gateway/")
        return f"{config.case_id} · {model}" if model else config.case_id


def _write_up(details: dict[str, Any], play_command: str) -> str:
    """The export's README: what this is, where it came from, how to run it."""
    lines = [
        f"# {details['title']}",
        "",
        f"Exported from Harness Lab run `{details['run_id']}` "
        f"(case `{details['case_id']}`).",
    ]
    if details["note"]:
        lines += ["", details["note"]]
    if details["grader"]:
        lines += ["", f"Grader: {details['grader']}."]
    if play_command:
        local = play_command.replace("/work", ".")
        lines += [
            "",
            "## Run it",
            "",
            f"The lab launched it with `{play_command}`, where `/work` is this "
            f"folder. Locally: `{local}`.",
        ]
    lines += [
        "",
        "## How it was built",
        "",
        "| Run | Harness | Model |",
        "|---|---|---|",
    ]
    for step in details["chain"]:
        lines.append(f"| `{step['run_id']}` | {step['harness']} | {step['model']} |")
    for step in details["chain"]:
        if step["prompt"]:
            lines += [
                "",
                f"### Prompt of `{step['run_id']}`",
                "",
                step["prompt"].strip(),
            ]
    lines += [
        "",
        "The first run followed the case's own prompt "
        f"(`benchmarks/{details['case_id']}/` in the lab).",
        "",
    ]
    return "\n".join(lines)

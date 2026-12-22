import hashlib
from collections.abc import Generator
from pathlib import Path

from sqlalchemy import event, text
from sqlmodel import Session, SQLModel, create_engine

from harness_lab_app.config import get_settings


def _sqlite_path(database_url: str) -> Path | None:
    prefix = "sqlite:///"
    if not database_url.startswith(prefix):
        return None
    return Path(database_url.removeprefix(prefix))


class LabDatabaseInUse(RuntimeError):
    """The host tried to open the database the running Docker stack writes."""


def _stack_api_running() -> bool:
    """True when the compose stack's ``api`` service is up (host side only)."""
    import shutil
    import subprocess

    if shutil.which("docker") is None:
        return False
    try:
        out = subprocess.run(
            ["docker", "compose", "ps", "--services", "--filter", "status=running"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return "api" in out.split()


def _refuse_host_open_of_live_db(engine, sqlite_path: Path) -> None:
    """Stop a host process from opening the stack's own SQLite file.

    On the Docker Desktop bind mount SQLite's locks do not span the Mac and the
    VM. A host process that opens ``data/app/harness_lab.db`` checkpoints on
    close and deletes the ``-wal``/``-shm`` the containers still hold open, so
    every later api commit lands in an unlinked WAL no worker can read: a launch
    returns 201 and the worker silently skips a run it cannot find
    (clinic-slots-t1-K-005, 2026-11-24; also 2026-11-17 and 2026-11-19).

    Checked on the first connection, not at import, so importing the module
    stays free. Applies only to the default database on the host: inside a
    container, or with an explicit ``HARNESS_LAB_DATABASE_URL`` (``make
    app-host``, a scratch copy), nothing changes. ``make`` targets reach the
    live database through the api container instead (``LAB_PY``).
    """
    import os

    if Path("/.dockerenv").exists() or os.environ.get("HARNESS_LAB_DATABASE_URL"):
        return
    checked: list[bool] = []

    @event.listens_for(engine, "do_connect")
    def _guard(*_args, **_kwargs):
        if not checked:
            checked.append(_stack_api_running())
        if checked[0]:
            raise LabDatabaseInUse(
                f"{sqlite_path} belongs to the running Docker stack. Opening it "
                "from the host deletes the WAL the containers write to. Run this "
                "inside the api container (docker compose exec -T api python …, "
                "or a make target), stop the stack first (make app-down), or set "
                "HARNESS_LAB_DATABASE_URL to a copy."
            )
        return None


def get_engine():
    settings = get_settings()
    sqlite_path = _sqlite_path(settings.database_url)
    if sqlite_path is not None:
        sqlite_path.parent.mkdir(parents=True, exist_ok=True)
    connect_args = (
        {"check_same_thread": False}
        if settings.database_url.startswith("sqlite")
        else {}
    )
    engine = create_engine(settings.database_url, connect_args=connect_args)
    if settings.database_url.startswith("sqlite"):
        if sqlite_path is not None:
            _refuse_host_open_of_live_db(engine, sqlite_path)
        _tune_sqlite(engine)
    return engine


def _tune_sqlite(engine) -> None:
    """Make SQLite survive a worker that writes while the UI reads.

    The default rollback journal takes a database-wide exclusive lock on every
    commit, and `_stream_run` commits once per log line of a running benchmark —
    so the API polling the same file competed with thousands of writes a minute
    and surfaced them as `database is locked`. WAL lets readers run against the
    last committed snapshot while a write is in flight.

    `synchronous=NORMAL` is the pairing WAL is designed for: durable across a
    process crash, and only at risk of losing the last commits if the host loses
    power — an acceptable trade for a lab's run log. `busy_timeout` turns the
    remaining contention into a short wait instead of an immediate error.

    Applied per connection because `synchronous` and `busy_timeout` are
    connection-scoped; `journal_mode` is a property of the file and simply
    re-confirms itself after the first connection sets it.
    """

    @event.listens_for(engine, "connect")
    def _set_pragmas(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA busy_timeout=5000")
        finally:
            cursor.close()


engine = get_engine()


def init_db() -> None:
    SQLModel.metadata.create_all(engine)
    _apply_sqlite_compat_migrations()


def _apply_sqlite_compat_migrations() -> None:
    settings = get_settings()
    if not settings.database_url.startswith("sqlite"):
        return

    with engine.begin() as connection:
        columns = {
            row[1]
            for row in connection.execute(text("PRAGMA table_info('run')")).fetchall()
        }
        if "cancel_requested" not in columns:
            connection.execute(
                text(
                    "ALTER TABLE run ADD COLUMN cancel_requested BOOLEAN NOT NULL DEFAULT 0"
                )
            )
        if "notes" not in columns:
            connection.execute(
                text("ALTER TABLE run ADD COLUMN notes VARCHAR NOT NULL DEFAULT ''")
            )
        for column in ("experiment_id", "condition_label"):
            # Nullable for the same reason as batch_id below: a run created
            # outside an experiment belongs to none, and inventing membership
            # would put runs into a design they were never part of.
            if column not in columns:
                connection.execute(text(f"ALTER TABLE run ADD COLUMN {column} VARCHAR"))
                connection.execute(
                    text(
                        f"CREATE INDEX IF NOT EXISTS ix_run_{column} ON run ({column})"
                    )
                )
        if "batch_id" not in columns:
            # Nullable on purpose: pre-existing runs were not part of a batch,
            # and backfilling them with a synthetic id would invent grouping
            # that never existed.
            connection.execute(text("ALTER TABLE run ADD COLUMN batch_id VARCHAR"))
            connection.execute(
                text("CREATE INDEX IF NOT EXISTS ix_run_batch_id ON run (batch_id)")
            )
        if "extra_wait_seconds" not in columns:
            # The time a person granted a slow phase with "Keep waiting"
            # (run_progress, tasks._PhaseWatch). Zero for every run before it.
            connection.execute(
                text(
                    "ALTER TABLE run ADD COLUMN extra_wait_seconds INTEGER "
                    "NOT NULL DEFAULT 0"
                )
            )
        # Pause and continue (ADR-0122). No earlier run was ever paused.
        for column, kind in (
            ("pause_requested", "BOOLEAN NOT NULL DEFAULT 0"),
            ("paused_at", "DATETIME"),
            ("paused_seconds", "INTEGER NOT NULL DEFAULT 0"),
        ):
            if column not in columns:
                connection.execute(text(f"ALTER TABLE run ADD COLUMN {column} {kind}"))
        if "lane" not in columns:
            # Null for every earlier run: they all ran on the one lane, `runs`,
            # which is how reconciliation reads a null (ADR-0082).
            connection.execute(text("ALTER TABLE run ADD COLUMN lane VARCHAR"))
        if "parent_run_id" not in columns:
            # Nullable for the same reason as batch_id: a run that predates
            # continuations had no parent, and inventing one would fabricate
            # lineage the leaderboard then reports as a human intervention.
            connection.execute(text("ALTER TABLE run ADD COLUMN parent_run_id VARCHAR"))
            connection.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_run_parent_run_id "
                    "ON run (parent_run_id)"
                )
            )

        audit_columns = {
            row[1]
            for row in connection.execute(text("PRAGMA table_info('audit')")).fetchall()
        }
        if audit_columns and "findings_json" not in audit_columns:
            connection.execute(
                text(
                    "ALTER TABLE audit ADD COLUMN findings_json JSON NOT NULL DEFAULT '{}'"
                )
            )
        # Governance provenance per audit. Backfills empty rather than guessing:
        # an audit written before the surface was recorded genuinely does not
        # know what it judged, and an invented `lab_root` would assert otherwise.
        if audit_columns and "governance_json" not in audit_columns:
            connection.execute(
                text(
                    "ALTER TABLE audit ADD COLUMN governance_json JSON "
                    "NOT NULL DEFAULT '{}'"
                )
            )

        # Which instrument produced a score. Empty for everything recorded
        # before the adapter existed — those values are real, they simply do not
        # know which rubric made them, and saying so beats inventing one.
        score_columns = {
            row[1]
            for row in connection.execute(text("PRAGMA table_info('score')")).fetchall()
        }
        if score_columns and "provenance_json" not in score_columns:
            connection.execute(
                text(
                    "ALTER TABLE score ADD COLUMN provenance_json JSON "
                    "NOT NULL DEFAULT '{}'"
                )
            )

        # A generated experiment carries its per-case repetition plan and the
        # suite it came from. Every experiment created by hand predates both and
        # keeps the uniform repetitions it was designed with.
        experiment_columns = {
            row[1]
            for row in connection.execute(
                text("PRAGMA table_info('experiment')")
            ).fetchall()
        }
        if experiment_columns and "case_repetitions" not in experiment_columns:
            connection.execute(
                text(
                    "ALTER TABLE experiment ADD COLUMN case_repetitions JSON "
                    "NOT NULL DEFAULT '{}'"
                )
            )
        if experiment_columns and "suite_id" not in experiment_columns:
            connection.execute(
                text(
                    "ALTER TABLE experiment ADD COLUMN suite_id VARCHAR "
                    "NOT NULL DEFAULT ''"
                )
            )
        if experiment_columns and "family_id" not in experiment_columns:
            connection.execute(
                text(
                    "ALTER TABLE experiment ADD COLUMN family_id VARCHAR "
                    "NOT NULL DEFAULT ''"
                )
            )
        # What is under test when it is not the harness (ADR-0040). Backfills
        # empty, which is accurate: every experiment that predates the mode was
        # interrogating the harness, and had no separate subject to name.
        if experiment_columns and "subject" not in experiment_columns:
            connection.execute(
                text(
                    "ALTER TABLE experiment ADD COLUMN subject VARCHAR "
                    "NOT NULL DEFAULT ''"
                )
            )

        # What the design was warned about at creation (ADR-0046). Backfills
        # empty: an experiment that predates the column was never told anything,
        # and inventing objections for it retroactively would be a worse lie
        # than the silence it already has.
        if experiment_columns and "design_notes" not in experiment_columns:
            connection.execute(
                text(
                    "ALTER TABLE experiment ADD COLUMN design_notes JSON "
                    "NOT NULL DEFAULT '[]'"
                )
            )

        finding_columns = {
            row[1]
            for row in connection.execute(
                text("PRAGMA table_info('finding')")
            ).fetchall()
        }
        if finding_columns:
            for column, ddl in (
                (
                    "origin",
                    "ALTER TABLE finding ADD COLUMN origin VARCHAR NOT NULL DEFAULT ''",
                ),
                (
                    "author",
                    "ALTER TABLE finding ADD COLUMN author VARCHAR NOT NULL DEFAULT ''",
                ),
                ("accepted_at", "ALTER TABLE finding ADD COLUMN accepted_at DATETIME"),
            ):
                if column not in finding_columns:
                    connection.execute(text(ddl))

        runconfig_columns = {
            row[1]
            for row in connection.execute(
                text("PRAGMA table_info('runconfig')")
            ).fetchall()
        }
        for column in ("skills_disabled", "skills_extra", "skills_invoke"):
            if runconfig_columns and column not in runconfig_columns:
                connection.execute(
                    text(
                        f"ALTER TABLE runconfig ADD COLUMN {column} JSON NOT NULL DEFAULT '[]'"
                    )
                )
        # Reasoning effort (ADR-0081). Backfills "", the CLI's own default:
        # that is what every historical run actually ran with, not a gap.
        if runconfig_columns and "executor_effort" not in runconfig_columns:
            connection.execute(
                text(
                    "ALTER TABLE runconfig ADD COLUMN executor_effort "
                    "VARCHAR NOT NULL DEFAULT ''"
                )
            )
        # The interview language (ADR-0105). Backfills "", the case's default
        # language: every historical run ran in its case's only language.
        if runconfig_columns and "case_language" not in runconfig_columns:
            connection.execute(
                text(
                    "ALTER TABLE runconfig ADD COLUMN case_language "
                    "VARCHAR NOT NULL DEFAULT ''"
                )
            )
        # A retry that continues after the last completed step (ADR-0083). 0 is
        # every run before it: it ran its steps from the first.
        if runconfig_columns and "resume_from_step" not in runconfig_columns:
            connection.execute(
                text(
                    "ALTER TABLE runconfig ADD COLUMN resume_from_step "
                    "INTEGER NOT NULL DEFAULT 0"
                )
            )
        if runconfig_columns and "continuation_prompt" not in runconfig_columns:
            connection.execute(
                text(
                    "ALTER TABLE runconfig ADD COLUMN continuation_prompt "
                    "VARCHAR NOT NULL DEFAULT ''"
                )
            )
        # Target repository pairing (ADR-0029). Empty string, not NULL: absence
        # of a target is a real state ("runs in the lab's own workspace"), and
        # the readers treat "" as that state rather than branching on None.
        for column in ("target_repo_id", "target_ref", "target_commit"):
            if runconfig_columns and column not in runconfig_columns:
                connection.execute(
                    text(
                        f"ALTER TABLE runconfig ADD COLUMN {column} "
                        "VARCHAR NOT NULL DEFAULT ''"
                    )
                )
        # Harness condition (ADR-0031). The default backfills historical rows
        # with `lab_root`, which is not a placeholder — it is what those runs
        # actually did, so the column is accurate the moment it is added.
        if runconfig_columns and "harness_source" not in runconfig_columns:
            connection.execute(
                text(
                    "ALTER TABLE runconfig ADD COLUMN harness_source "
                    "VARCHAR NOT NULL DEFAULT 'lab_root'"
                )
            )

        # Case provenance and expected/forbidden surfaces (ADR-0032). Existing
        # cases default to `synthetic`: they were handcrafted or seeded, and
        # calling them `organization` would claim a lineage they do not have.
        case_columns = {
            row[1]
            for row in connection.execute(text("PRAGMA table_info('case')")).fetchall()
        }
        if case_columns and "provenance" not in case_columns:
            connection.execute(
                text(
                    'ALTER TABLE "case" ADD COLUMN provenance '
                    "VARCHAR NOT NULL DEFAULT 'synthetic'"
                )
            )
        for column in ("files_expected", "files_forbidden"):
            if case_columns and column not in case_columns:
                connection.execute(
                    text(
                        f'ALTER TABLE "case" ADD COLUMN {column} '
                        "JSON NOT NULL DEFAULT '[]'"
                    )
                )

        if case_columns and "origin_target_id" not in case_columns:
            connection.execute(
                text(
                    'ALTER TABLE "case" ADD COLUMN origin_target_id '
                    "VARCHAR NOT NULL DEFAULT ''"
                )
            )

        # The operator's own clone of a target repository (ADR-0042). Existing
        # targets default to empty, which is the "read it over the network"
        # behaviour they already had.
        target_columns = {
            row[1]
            for row in connection.execute(
                text("PRAGMA table_info('targetrepository')")
            ).fetchall()
        }
        for column in ("checkout_path", "pinned_commit"):
            if target_columns and column not in target_columns:
                connection.execute(
                    text(
                        f"ALTER TABLE targetrepository ADD COLUMN {column} "
                        "VARCHAR NOT NULL DEFAULT ''"
                    )
                )
        if target_columns and "pinned_at" not in target_columns:
            connection.execute(
                text("ALTER TABLE targetrepository ADD COLUMN pinned_at DATETIME")
            )

        saved_proposal_columns = {
            row[1]
            for row in connection.execute(
                text("PRAGMA table_info('savedproposal')")
            ).fetchall()
        }
        if saved_proposal_columns and "run_created_at" not in saved_proposal_columns:
            connection.execute(
                text("ALTER TABLE savedproposal ADD COLUMN run_created_at DATETIME")
            )
        for column in ("template_version", "template_fingerprint"):
            if saved_proposal_columns and column not in saved_proposal_columns:
                connection.execute(
                    text(
                        f"ALTER TABLE savedproposal ADD COLUMN {column} "
                        "VARCHAR NOT NULL DEFAULT ''"
                    )
                )

        local_machine_columns = {
            row[1]
            for row in connection.execute(
                text("PRAGMA table_info('localmachine')")
            ).fetchall()
        }
        if local_machine_columns and "bandwidth_gbs" not in local_machine_columns:
            connection.execute(
                text("ALTER TABLE localmachine ADD COLUMN bandwidth_gbs FLOAT")
            )

        # When a run's bulky files were purged (ADR-0095). Null for every run
        # before purging existed: they still have all their files.
        if columns and "purged_at" not in columns:
            connection.execute(text("ALTER TABLE run ADD COLUMN purged_at DATETIME"))
        adhoc_run_columns = {
            row[1]
            for row in connection.execute(
                text("PRAGMA table_info('adhocrun')")
            ).fetchall()
        }
        if adhoc_run_columns and "applied_hashes" not in adhoc_run_columns:
            connection.execute(
                text(
                    "ALTER TABLE adhocrun ADD COLUMN applied_hashes JSON "
                    "NOT NULL DEFAULT '{}'"
                )
            )
        adhoc_task_columns = {
            row[1]
            for row in connection.execute(
                text("PRAGMA table_info('adhoctask')")
            ).fetchall()
        }
        # No task was kept before the operator could mark one.
        if adhoc_task_columns and "keep" not in adhoc_task_columns:
            connection.execute(
                text("ALTER TABLE adhoctask ADD COLUMN keep BOOLEAN NOT NULL DEFAULT 0")
            )
        # Every ad hoc run before harness levels ran on the repository alone.
        if adhoc_run_columns and "harness_level" not in adhoc_run_columns:
            connection.execute(
                text(
                    "ALTER TABLE adhocrun ADD COLUMN harness_level VARCHAR "
                    "NOT NULL DEFAULT 'repo'"
                )
            )
        # ADR-0100: a task's default trial skill, its pull request, and the
        # skill version each run used. Older rows had none of them.
        if adhoc_run_columns and "trial_skill_hashes" not in adhoc_run_columns:
            connection.execute(
                text(
                    "ALTER TABLE adhocrun ADD COLUMN trial_skill_hashes JSON "
                    "NOT NULL DEFAULT '{}'"
                )
            )
        for column, ddl in (
            ("trial_skill", "VARCHAR NOT NULL DEFAULT ''"),
            ("invoke_trial_skill", "BOOLEAN NOT NULL DEFAULT 0"),
            ("pr_ref", "VARCHAR NOT NULL DEFAULT ''"),
            ("pr_base_ref", "VARCHAR NOT NULL DEFAULT ''"),
            # ADR-0119: every older task was a git folder under the local root.
            ("source_root", "VARCHAR NOT NULL DEFAULT 'local'"),
            ("snapshot", "BOOLEAN NOT NULL DEFAULT 0"),
        ):
            if adhoc_task_columns and column not in adhoc_task_columns:
                connection.execute(
                    text(f"ALTER TABLE adhoctask ADD COLUMN {column} {ddl}")
                )

        _migrate_staged_skills(connection)


def _migrate_staged_skills(connection) -> None:
    """Widen StagedSkill for multi-file trees and backfill legacy rows (ADR-0017).

    A skill that predates this migration has exactly one file — its SKILL.md,
    living in the ``content`` column. Insert it as a file row so every reader
    can assume the child table is complete, and so ``reconcile_all()`` can
    rebuild ``data/skills_staging/`` for old skills too.
    """
    rows = connection.execute(text("PRAGMA table_info('stagedskill')")).fetchall()
    columns = {row[1] for row in rows}
    if not columns:
        return

    for column in ("content_hash", "source_url", "source_ref", "source_kind"):
        if column not in columns:
            connection.execute(
                text(
                    f"ALTER TABLE stagedskill ADD COLUMN {column} "
                    "VARCHAR NOT NULL DEFAULT ''"
                )
            )
    if "imported_at" not in columns:
        connection.execute(
            text("ALTER TABLE stagedskill ADD COLUMN imported_at DATETIME")
        )

    # The child table normally exists (create_all runs first in init_db); bail out
    # rather than crash if this is called on its own against an older schema.
    child = connection.execute(text("PRAGMA table_info('stagedskillfile')")).fetchall()
    if not child:
        return

    # One-time backfill: only rows with no file at all, so re-running is a no-op
    # and a skill whose SKILL.md was later edited through the file API is safe.
    orphans = connection.execute(
        text(
            "SELECT s.id, s.content, s.created_at, s.updated_at FROM stagedskill AS s "
            "WHERE NOT EXISTS ("
            "  SELECT 1 FROM stagedskillfile AS f WHERE f.staged_skill_id = s.id"
            ")"
        )
    ).fetchall()
    for skill_id, content, created_at, updated_at in orphans:
        raw = (content or "").encode("utf-8")
        connection.execute(
            text(
                "INSERT INTO stagedskillfile "
                "  (staged_skill_id, path, content, encoding, sha256, size, "
                "   created_at, updated_at) "
                "VALUES (:id, 'SKILL.md', :content, 'utf-8', :sha, :size, "
                "        :created_at, :updated_at)"
            ),
            {
                "id": skill_id,
                "content": content or "",
                "sha": hashlib.sha256(raw).hexdigest(),
                "size": len(raw),
                "created_at": created_at,
                "updated_at": updated_at,
            },
        )


def get_session() -> Generator[Session, None, None]:
    with Session(engine) as session:
        yield session

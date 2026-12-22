"""System health and drift for the web backoffice (ADR-0018).

One row per check, each wrapped so a single failing probe never takes the panel
down — an operator looking at a broken lab needs *more* information, not a 500.

Two rules shape this module:

- **The API never touches the docker socket.** Docker facts come from the
  worker through a Celery control command (ADR-0002), so the api container can
  answer "is the runtime usable?" without ever being able to launch anything.
- **Healing is an allowlist, not a command runner.** ``heal()`` dispatches a
  fixed set of named actions; anything else is refused before any work happens.
"""

from __future__ import annotations

import contextlib
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlmodel import Session, select

from harness_lab_app.celery_app import celery_app
from harness_lab_app.config import get_settings, read_env_file_value
from harness_lab_app.models import Run, RunState

if TYPE_CHECKING:
    from datetime import datetime

# Statuses, worst-last: the panel sorts by this to put problems on top.
OK = "ok"
WARN = "warn"
ERROR = "error"
UNKNOWN = "unknown"

_SEVERITY = {OK: 0, UNKNOWN: 1, WARN: 2, ERROR: 3}

# Every heal action the API will dispatch. Adding a key here is a deliberate
# decision to let the browser trigger that work; there is no generic escape.
HEAL_ACTIONS = (
    "skills_sync",
    "materialize_staged_skills",
    "refresh_models",
    "reconcile_runs",
    "build_runner_image",
)

# A run that has been `running` longer than this without ending is almost
# certainly orphaned (worker killed, container gone). Not fatal — a very long
# benchmark is legitimate — so it is a warning with a heal button.
_ORPHAN_RUN_SECONDS = 6 * 60 * 60

_WORKER_REPLY_TIMEOUT = 3.0

# Worker facts cost a 3 s broadcast, and both the health panel and every run
# preflight want them. Docker state does not change on a shorter horizon than
# this, so serve repeat callers from the cache.
_FACTS_TTL_SECONDS = 30.0
_facts_cache: tuple[float, dict[str, Any]] | None = None


class HealthError(ValueError):
    """Raised when a heal action is not in the allowlist."""


@dataclass
class Check:
    id: str
    label: str
    status: str
    detail: str = ""
    latency_ms: int | None = None
    heal: str | None = None
    items: list[str] = field(default_factory=list)


def _timed(check_id: str, label: str, probe, heal: str | None = None) -> Check:
    """Run one probe, converting any failure into a reportable row.

    A probe returns ``(status, detail, items)``; raising is treated as
    ``unknown`` rather than propagating, because the panel's whole job is to
    keep reporting when parts of the lab are down.
    """
    started = time.monotonic()
    try:
        status, detail, items = probe()
    except Exception as exc:  # a failed probe is a datapoint, not an outage
        status, detail, items = UNKNOWN, f"{type(exc).__name__}: {exc}", []
    latency = int((time.monotonic() - started) * 1000)
    return Check(
        id=check_id,
        label=label,
        status=status,
        detail=detail,
        latency_ms=latency,
        heal=heal if status != OK else None,
        items=items,
    )


# -- individual probes -------------------------------------------------------


def _check_gateway() -> tuple[str, str, list[str]]:
    from harness_lab_app.executors import rewrite_localhost
    from harness_lab_app.gateway_models import list_gateway_models

    base = read_env_file_value("GATEWAY_BASE_URL")
    token = read_env_file_value("GATEWAY_TOKEN")
    if not base or not token:
        return (
            WARN,
            "GATEWAY_BASE_URL / GATEWAY_TOKEN are not configured. The opencode "
            "lane needs them; the lab's own LLM calls fall back to the Claude "
            "CLI (see the LLM transport row).",
            [],
        )
    if Path("/.dockerenv").exists():
        base = rewrite_localhost(base, get_settings().docker_host_alias)
    models = list_gateway_models(base_url=base, token=token)
    if not models:
        return ERROR, "The gateway returned no models (unreachable or bad token).", []
    return OK, f"{len(models)} models served.", []


def _check_llm_transport() -> tuple[str, str, list[str]]:
    """How the lab's own LLM calls — audits, judges, summaries — reach a model.

    This is a different question from whether the gateway is up: the audit and
    the trajectory judge run over a transport that prefers the gateway and falls
    back to the Claude Code CLI, so a subscription-only lab is healthy here even
    when the gateway row warns (ADR-0043).
    """
    from harness_lab_app import llm_transport

    transport = llm_transport.available_transport()
    if transport == "gateway":
        return OK, "Gateway: audits, judges and summaries use your models.", []
    if transport == "claude_cli":
        return (
            OK,
            f"Claude CLI: audits and judges run headless as "
            f"{llm_transport.default_audit_model('claude_cli')}.",
            [],
        )
    if llm_transport.claude_cli_credential() and not llm_transport.claude_cli_path():
        return (
            WARN,
            "A Claude credential is set but the `claude` CLI is not on PATH "
            "here; rebuild the api image (`make app-down && make app-up`).",
            [],
        )
    return (
        WARN,
        "No transport configured: set GATEWAY_BASE_URL + GATEWAY_TOKEN, or "
        "CLAUDE_CODE_OAUTH_TOKEN. Audits and LLM-judged scores are unavailable.",
        [],
    )


def _check_redis() -> tuple[str, str, list[str]]:
    connection = celery_app.connection()
    try:
        connection.ensure_connection(max_retries=0, timeout=2)
    finally:
        with contextlib.suppress(Exception):
            connection.release()
    return OK, "Broker reachable.", []


def _worker_facts() -> dict[str, Any]:
    """Ask the worker what it can see. Empty dict when no worker replies."""
    replies = celery_app.control.broadcast(
        "harness_facts", reply=True, timeout=_WORKER_REPLY_TIMEOUT
    )
    for reply in replies or []:
        for facts in reply.values():
            if isinstance(facts, dict):
                return facts
    return {}


def worker_facts(*, refresh: bool = False) -> dict[str, Any]:
    """Cached :func:`_worker_facts`, for callers outside the health panel.

    ``refresh=True`` bypasses the cache — use it right after a heal action that
    is supposed to have changed what the worker sees.
    """
    global _facts_cache
    now = time.monotonic()
    if not refresh and _facts_cache is not None:
        cached_at, facts = _facts_cache
        if now - cached_at < _FACTS_TTL_SECONDS:
            return facts
    try:
        facts = _worker_facts()
    except Exception:
        facts = {}
    _facts_cache = (now, facts)
    return facts


def queues_served(timeout: float = 2.0) -> set[str] | None:
    """The queues some live worker consumes, or None when nobody could be asked.

    ``harness_facts`` answers from whichever worker replies first, which says
    nothing about a second lane. A parallel launch (ADR-0082) has to know a
    worker is listening on ``runs-parallel`` before it sends half its runs
    there, or those runs sit ``pending`` with no error anywhere.
    """
    try:
        replies = celery_app.control.inspect(timeout=timeout).active_queues()
    except Exception:
        return None
    if replies is None:
        return set()
    return {
        str(queue.get("name"))
        for queues in replies.values()
        for queue in queues or []
        if isinstance(queue, dict) and queue.get("name")
    }


def _check_worker(facts: dict[str, Any]) -> tuple[str, str, list[str]]:
    if not facts:
        return ERROR, "No worker replied — runs will stay pending.", []
    return OK, f"Worker {facts.get('hostname', '?')} responding.", []


def _check_docker(facts: dict[str, Any]) -> tuple[str, str, list[str]]:
    """Docker health as *the worker* sees it; the API has no socket (ADR-0002)."""
    if not facts:
        return UNKNOWN, "No worker replied, so docker could not be inspected.", []
    if facts.get("backend") != "docker":
        return OK, f"Execution backend is {facts.get('backend')!r}; docker unused.", []
    if not facts.get("docker_ok"):
        return ERROR, facts.get("docker_error") or "Docker socket unusable.", []
    if not facts.get("runner_image_present"):
        return (
            WARN,
            f"Runner image {facts.get('runner_image')!r} is missing — "
            "runs cannot start. Use Build runner image to build it here.",
            [],
        )
    cli = str(facts.get("claude_cli_version") or "")
    stale = _claude_cli_floor(cli)
    if stale:
        return (
            WARN,
            f"Runner image has Claude Code {cli}; the current Claude models need "
            f"{stale} or newer, so claude runs on them are refused. Use Build "
            "runner image to rebuild it with the version Dockerfile.runner pins.",
            [],
        )
    suffix = f", Claude Code {cli}" if cli else ""
    return (
        OK,
        f"Docker {facts.get('docker_version', '?')}, runner image present{suffix}.",
        [],
    )


def _claude_cli_floor(cli_version: str) -> str | None:
    """The highest CLI floor among current Claude models that ``cli_version`` misses."""
    from harness_lab_app.native_models import NATIVE_MODELS, claude_cli_too_old

    floors = [
        required
        for model in NATIVE_MODELS["claude"]
        if model["generation"] == "current"
        and (required := claude_cli_too_old(model["id"], cli_version))
    ]
    return (
        max(floors, key=lambda v: tuple(int(p) for p in v.split(".")))
        if floors
        else None
    )


def _check_skills_drift() -> tuple[str, str, list[str]]:
    from ml_python_base.skills_sync.cli import check_drift
    from ml_python_base.skills_sync.config import load_registry

    root = get_settings().repo_root
    stale = check_drift(root, load_registry(root / "adapters" / "registry.toml"))
    if stale:
        return WARN, f"{len(stale)} generated artifact(s) are stale.", stale
    return OK, "Adapters, native views and agents are in sync.", []


def _check_git_tree() -> tuple[str, str, list[str]]:
    """A dirty harness tree after a run means an ablation did not restore."""
    from harness_lab_app.provenance import _harness_git_dirty

    dirty = _harness_git_dirty(get_settings().repo_root)
    if dirty is None:
        return UNKNOWN, "Not a git checkout, or git is unavailable.", []
    if dirty:
        return (
            WARN,
            "Governed skill/adapter files are modified — a run may have died "
            "mid-ablation without restoring them.",
            [],
        )
    return OK, "Governed files are unmodified.", []


def _check_staging(session: Session) -> tuple[str, str, list[str]]:
    from harness_lab_app.staged_skill_service import StagedSkillService

    service = StagedSkillService(session)
    problems = service.staging_drift() + [
        f"data/skills_staging/{name} (orphan)" for name in service.staging_orphans()
    ]
    if problems:
        return (
            WARN,
            f"{len(problems)} staged-skill path(s) disagree with the database.",
            problems,
        )
    return OK, "Staging tree matches the database.", []


def _check_overlay(session: Session) -> tuple[str, str, list[str]]:
    """Is the materialized opencode overlay current with the model catalog?

    The file is what ``bench_run`` reads at launch; the DB is what the Settings
    page edits. When they disagree, a model you enabled in the browser is not
    actually routable yet.
    """
    from harness_lab_app.gateway_catalog_service import GatewayCatalogService
    from harness_lab_app.opencode_overlay import CATALOG_FILE, read_catalog_models

    root = get_settings().repo_root
    wanted = GatewayCatalogService(session).overlay_models()
    if not wanted:
        return OK, "No models enabled beyond the tracked opencode.json.", []
    if not (root / CATALOG_FILE).is_file():
        return WARN, f"{CATALOG_FILE} has not been written yet.", []
    if read_catalog_models(root) != wanted:
        return WARN, f"{CATALOG_FILE} is stale relative to the model catalog.", []
    return OK, f"{len(wanted)} model(s) routed through the overlay.", []


def _naive_utc(value: datetime) -> datetime:
    """SQLite hands back naive datetimes while ``utc_now()`` is aware.

    Both are UTC, so dropping the tzinfo makes them comparable without
    pretending a stored value carries an offset it never had.
    """
    return value.replace(tzinfo=None)


def _check_orphan_runs(session: Session) -> tuple[str, str, list[str]]:
    from harness_lab_app.models import utc_now

    now = _naive_utc(utc_now())
    stuck: list[str] = []
    statement = select(Run).where(Run.state.in_([RunState.running, RunState.pending]))  # type: ignore[attr-defined]
    for run in session.exec(statement):
        if run.paused_at is not None:
            continue  # paused on purpose, for as long as it takes (ADR-0122)
        reference = run.started_at or run.created_at
        if (
            reference
            and (now - _naive_utc(reference)).total_seconds() - run.paused_seconds
            > _ORPHAN_RUN_SECONDS
        ):
            stuck.append(f"{run.run_id} ({run.state})")
    if stuck:
        return WARN, f"{len(stuck)} run(s) have been active for over 6h.", stuck
    return OK, "No stuck runs.", []


def _check_langfuse() -> tuple[str, str, list[str]]:
    """Tracing reachability. Off is a choice, not a problem: it reports `ok`.

    The only failure worth a warning is a lab that *asked* for tracing and is
    not getting it — bad keys, or a host that does not answer.
    """
    from harness_lab_app.observability.client import check_connection
    from harness_lab_app.observability.config import LangfuseConfig

    config = LangfuseConfig.from_env()
    if not config.enabled:
        if config.requested:
            return WARN, config.disabled_reason, []
        return OK, "Tracing is off; run traces stay in data/runs/.", []
    result = check_connection(config)
    if result.ok:
        mode = "auto-export on" if config.auto_export else "manual export only"
        return OK, f"{result.reason} ({mode}).", []
    return (ERROR if result.status in (401, 403) else WARN), result.reason, []


# -- native agent CLIs (ADR-0094) --------------------------------------------


def native_cli_status(facts: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """One row per native agent CLI: version, lane, session and billing.

    The lane decides where the CLI runs: ``docker`` (the runner image, version
    from its label) or ``host`` (the worker's PATH). Session state is read from
    the shape of the credential file the official CLI wrote, never from its
    value. Never raises.
    """
    import shutil
    import subprocess  # nosec B404 - fixed argv, no shell

    from harness_lab_app.native_auth import billing_mode, session_status
    from harness_lab_app.native_models import (
        MIN_NATIVE_CLI_VERSION,
        native_cli_too_old,
    )

    facts = facts if facts is not None else worker_facts()
    backend = get_settings().execution_backend
    lane = "host" if backend == "subprocess" else "docker"
    rows: list[dict[str, Any]] = []
    for harness in ("claude", "codex", "gemini"):
        version = ""
        installed: bool | None = None
        if lane == "docker":
            versions = (facts or {}).get("cli_versions") or {}
            version = str(versions.get(harness) or "")
            if harness == "claude":
                version = version or str((facts or {}).get("claude_cli_version") or "")
            installed = bool(version) if facts else None
        elif shutil.which(harness):
            installed = True
            with contextlib.suppress(Exception):
                result = subprocess.run(  # nosec B603
                    [harness, "--version"], capture_output=True, text=True, timeout=10
                )
                lines = (result.stdout or result.stderr or "").strip().splitlines()
                version = lines[-1].strip()[:80] if lines else ""
        else:
            installed = False
        row: dict[str, Any] = {
            "harness": harness,
            "lane": lane,
            "installed": installed,
            "version": version,
            "min_version": MIN_NATIVE_CLI_VERSION.get(harness),
            "too_old": native_cli_too_old(harness, version),
            "sandbox": (
                "container"
                if lane == "docker"
                else {"codex": "workspace-write", "gemini": "seatbelt"}.get(harness, "")
            ),
        }
        if harness == "claude":
            token = read_env_file_value("CLAUDE_CODE_OAUTH_TOKEN")
            api_key = read_env_file_value("ANTHROPIC_API_KEY")
            row["session"] = "connected" if (token or api_key) else "missing"
            row["billing_mode"] = billing_mode(
                "claude",
                {
                    "CLAUDE_CODE_OAUTH_TOKEN": token or "",
                    "ANTHROPIC_API_KEY": api_key or "",
                },
            )
        else:
            status = session_status(harness)
            row["session"] = status["state"]
            row["auth_kind"] = status["auth_kind"]
            row["billing_mode"] = (
                "api" if status["state"] == "api_key" else billing_mode(harness)
            )
        row.update(_connect_fields(harness))
        rows.append(row)
    rows.insert(0, _opencode_row())
    rows.append(_agy_row(lane, facts))
    return rows


def _agy_row(lane: str, facts: dict[str, Any] | None) -> dict[str, Any]:
    """The Antigravity CLI card: the Google sign-in, or a Gemini API key.

    Two credentials, one harness. The operator's own Google sign-in (ADR-0097)
    runs on their plan's quota; a Gemini API key (ADR-0096) is billed per
    token. When both exist the sign-in is used (``auth``). ``session`` is
    ``connected`` once either is stored — not proof it works, which only the
    connection test gives (``last_test``). No credential value is in the row:
    the key's last four characters and the account's email at most.
    """
    from harness_lab_app import native_connect
    from harness_lab_app.agy_account import AUTH_ACCOUNT, account_status, auth_mode
    from harness_lab_app.api_key_auth import HARNESS, key_status, untrusted_allowed
    from harness_lab_app.native_models import (
        AGY_TEST_MODEL,
        MIN_NATIVE_CLI_VERSION,
        native_cli_too_old,
    )

    version = ""
    installed: bool | None = None
    if lane == "docker":
        version = str(((facts or {}).get("cli_versions") or {}).get(HARNESS) or "")
        installed = bool(version) if facts else None
    key = key_status()
    account = account_status()
    mode = auth_mode(key_configured=bool(key["configured"]))
    on_account = mode == AUTH_ACCOUNT
    return {
        "harness": HARNESS,
        "lane": lane,
        # Docker only: agy's sandbox cannot start in the runner and nothing
        # contains it on the host (run_service._check_agy).
        "lane_supported": lane == "docker",
        "installed": installed,
        "version": version,
        "min_version": MIN_NATIVE_CLI_VERSION.get(HARNESS),
        "too_old": native_cli_too_old(HARNESS, version),
        "sandbox": "container",
        "session": "connected" if mode else "missing",
        "auth_kind": mode or None,
        "billing_mode": "subscription" if on_account else "api",
        # The card kind stays "api_key" (its own component); `agy_auth` says
        # which credential runs use.
        "auth": "api_key",
        "agy_auth": mode or None,
        "provider": "google_account" if on_account else "gemini_api",
        "connectable": True,
        "configurable": True,
        "unavailable": None,
        "testable": True,
        "account": account,
        "api_key": key,
        "key_op": native_connect.read_state(HARNESS, "key"),
        "login": native_connect.read_login(HARNESS),
        "last_test": native_connect.read_state(HARNESS, "test"),
        "models": native_connect.read_state(HARNESS, "models"),
        "untrusted_allowed": untrusted_allowed(),
        "default_test_model": "" if on_account else AGY_TEST_MODEL,
    }


def _check_agy(facts: dict[str, Any]) -> tuple[str, str, list[str]]:
    """Health of the Antigravity CLI harness: image, key, last real request."""
    row = _agy_row(
        "host" if get_settings().execution_backend == "subprocess" else "docker", facts
    )
    if not row["lane_supported"]:
        # Not applicable here, which is not a fault: an operator who never
        # uses agy must not see host-mode health stuck below OK because of it.
        return (
            OK,
            "Not applicable in host mode: antigravity_cli runs only in the Docker "
            "runner.",
            [],
        )
    if row["installed"] is None:
        return UNKNOWN, "No worker replied, so the runner image could not be read.", []
    if not row["installed"]:
        return (
            WARN,
            "agy is not in the runner image; antigravity_cli runs are refused. "
            "Rebuild the runner image.",
            [],
        )
    if row["too_old"]:
        return (
            WARN,
            f"agy {row['version']} is older than {row['too_old']}, the version the "
            "lab verified; rebuild the runner image.",
            [],
        )
    if row["session"] != "connected":
        return (
            OK,
            f"agy {row['version']} installed; not signed in and no Gemini API key "
            "(System → Agent CLIs).",
            [],
        )
    test = row["last_test"] or {}
    if test.get("state") == "failed":
        return (
            WARN,
            f"agy {row['version']}: the last connection test failed "
            f"({test.get('reason') or 'error'}): {str(test.get('error') or '')[:200]}",
            [],
        )
    verified = "verified" if test.get("state") == "ok" else "not tested yet"
    credential = (
        "Google sign-in (plan quota)"
        if row["agy_auth"] == "account"
        else f"Gemini API key {row['api_key']['hint']}"
    )
    return (
        OK,
        f"agy {row['version']} (docker, sandbox: container), {credential} — "
        f"{verified}.",
        [],
    )


def _connect_fields(harness: str) -> dict[str, Any]:
    """What the System page needs to draw a card: how to connect, and the last test."""
    from harness_lab_app import native_connect

    auth = {"claude": "token", "codex": "subscription", "gemini": "subscription"}
    fields: dict[str, Any] = {
        "auth": auth.get(harness, "unknown"),
        "connectable": harness in native_connect.CONNECTABLE,
        "unavailable": native_connect.UNAVAILABLE.get(harness),
        "testable": harness in {"codex", "gemini"},
    }
    if harness in {"codex", "gemini"}:
        fields["login"] = native_connect.read_login(harness)
        fields["last_test"] = native_connect.read_state(harness, "test")
    return fields


def _opencode_row() -> dict[str, Any]:
    """opencode routes through the lab's gateway: enabled when it is configured."""
    base = read_env_file_value("GATEWAY_BASE_URL")
    token = read_env_file_value("GATEWAY_TOKEN")
    configured = bool(base and token and token not in {"", "sk-local-change-me"})
    return {
        "harness": "opencode",
        "lane": "docker",
        "installed": True,
        "version": "",
        "min_version": None,
        "too_old": None,
        "sandbox": "container",
        "session": "connected" if configured else "missing",
        "billing_mode": "gateway",
        "auth": "gateway",
        "connectable": False,
        "unavailable": None,
        "testable": False,
    }


def _check_native_cli(
    harness: str, facts: dict[str, Any]
) -> tuple[str, str, list[str]]:
    """Health of one subscription-backed CLI: installed, current, signed in."""
    row = next(r for r in native_cli_status(facts) if r["harness"] == harness)
    login = f"make auth-{harness}"
    if row["installed"] is None:
        return UNKNOWN, "No worker replied, so the runner image could not be read.", []
    if not row["installed"]:
        where = "runner image" if row["lane"] == "docker" else "worker's PATH"
        return (
            WARN,
            f"{harness} CLI not in the {where}; {harness} runs are refused.",
            [],
        )
    if row["too_old"]:
        return (
            WARN,
            f"{harness} {row['version']} is older than {row['too_old']}, the version "
            "the lab verified; rebuild the runner image.",
            [],
        )
    if row["session"] == "api_key":
        return (
            WARN,
            f"{harness} session holds an API key (per-token billing), not a plan "
            f"sign-in. Run `{login}`.",
            [],
        )
    if row["session"] != "connected":
        return (
            WARN,
            f"{harness} {row['version']}: no subscription login. Run `{login}`.",
            [],
        )
    return (
        OK,
        f"{harness} {row['version']} ({row['lane']}, sandbox: {row['sandbox']}), "
        "signed in with a subscription.",
        [],
    )


# -- panel -------------------------------------------------------------------


def collect_health(session: Session) -> dict:
    """Every check, worst first. Never raises."""
    facts = worker_facts(refresh=True)

    checks = [
        _timed("gateway", "AI gateway", _check_gateway),
        _timed("llm_transport", "LLM transport", _check_llm_transport),
        _timed("redis", "Redis broker", _check_redis),
        _timed("worker", "Celery worker", lambda: _check_worker(facts)),
        _timed(
            "docker",
            "Docker runtime",
            lambda: _check_docker(facts),
            "build_runner_image",
        ),
        _timed("codex_cli", "Codex CLI", lambda: _check_native_cli("codex", facts)),
        _timed("gemini_cli", "Gemini CLI", lambda: _check_native_cli("gemini", facts)),
        _timed("antigravity_cli", "Antigravity CLI", lambda: _check_agy(facts)),
        _timed(
            "skills_drift", "Generated skill views", _check_skills_drift, "skills_sync"
        ),
        _timed("git_tree", "Governed git tree", _check_git_tree, "skills_sync"),
        _timed(
            "staging",
            "Staged-skill materialization",
            lambda: _check_staging(session),
            "materialize_staged_skills",
        ),
        _timed(
            "model_overlay",
            "Model routing overlay",
            lambda: _check_overlay(session),
            "refresh_models",
        ),
        _timed("langfuse", "Langfuse tracing", _check_langfuse),
        _timed(
            "orphan_runs",
            "Run queue",
            lambda: _check_orphan_runs(session),
            "reconcile_runs",
        ),
    ]
    checks.sort(key=lambda check: -_SEVERITY[check.status])
    worst = max((_SEVERITY[check.status] for check in checks), default=0)
    overall = next(name for name, value in _SEVERITY.items() if value == worst)
    return {"status": overall, "checks": [asdict(check) for check in checks]}


def heal(action: str, session: Session) -> dict:
    """Run one allowlisted repair. Anything else is refused, not attempted."""
    if action not in HEAL_ACTIONS:
        raise HealthError(f"Unknown heal action: {action!r}")

    if action == "skills_sync":
        from ml_python_base.skills_sync.cli import main as skills_main

        exit_code = skills_main(["sync", "--root", str(get_settings().repo_root)])
        return {"action": action, "ok": exit_code == 0, "detail": "skills_sync ran."}

    if action == "materialize_staged_skills":
        from harness_lab_app.staged_skill_service import StagedSkillService

        report = StagedSkillService(session).reconcile_all()
        return {"action": action, "ok": True, "detail": "Staging rebuilt.", **report}

    if action == "refresh_models":
        from harness_lab_app.gateway_catalog_service import GatewayCatalogService
        from harness_lab_app.gateway_models import list_gateway_models

        base = read_env_file_value("GATEWAY_BASE_URL")
        token = read_env_file_value("GATEWAY_TOKEN")
        if Path("/.dockerenv").exists():
            from harness_lab_app.executors import rewrite_localhost

            base = rewrite_localhost(base, get_settings().docker_host_alias)
        service = GatewayCatalogService(session)
        report = service.refresh(list_gateway_models(base_url=base, token=token))
        service.write_overlay_file()
        return {"action": action, "ok": True, "detail": "Catalog refreshed.", **report}

    if action == "build_runner_image":
        from harness_lab_app.celery_app import enqueue_build_runner_image

        enqueue_build_runner_image()
        # The build takes minutes; the panel re-checks the docker row rather
        # than holding the request open, so drop the stale "image missing".
        worker_facts(refresh=True)
        return {
            "action": action,
            "ok": True,
            "detail": (
                "Runner image build queued on the worker. It takes a few "
                "minutes; re-check this panel when it finishes."
            ),
        }

    # reconcile_runs: only the worker owns the docker socket, so the API asks
    # rather than acts (ADR-0002).
    from harness_lab_app.celery_app import enqueue_reconcile_runs

    enqueue_reconcile_runs()
    return {
        "action": action,
        "ok": True,
        "detail": "Reconciliation queued on the worker.",
    }

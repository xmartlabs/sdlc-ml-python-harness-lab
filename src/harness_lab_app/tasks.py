"""Celery tasks that execute benchmark runs, one Docker container per run."""

from __future__ import annotations

import ast
import contextlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from queue import Empty, Queue
from typing import TYPE_CHECKING, Any, NamedTuple
from urllib.parse import quote

from celery.signals import worker_ready
from celery.worker.control import control_command
from sqlmodel import Session, select

from harness_lab_app import llm_transport, run_failures
from harness_lab_app.adhoc_service import is_adhoc_id
from harness_lab_app.audit_service import AuditService
from harness_lab_app.case_language import resolve_language
from harness_lab_app.case_profile import (
    CaseProfileError,
    agent_hidden_for,
    play_command_for,
    play_web_for,
    run_timeout_for,
    runner_image_for,
    sandbox_image_for,
    slow_policy_for,
)
from harness_lab_app.case_service import CaseService, resolve_prompt_variant_text
from harness_lab_app.celery_app import (
    INTERACTIVE_QUEUE,
    RUN_QUEUE,
    RUN_QUEUES,
    celery_app,
)
from harness_lab_app.config import get_settings
from harness_lab_app.db import engine, init_db
from harness_lab_app.executors import (
    GOVERNANCE_MASK_ALL,
    GOVERNANCE_MASK_ANCESTORS,
    GOVERNANCE_MASK_NONE,
    build_run_environment,
    container_name_for_run,
    get_executor,
)
from harness_lab_app.models import (
    Case,
    CaseType,
    HarnessSource,
    Run,
    RunEvent,
    RunState,
    utc_now,
)
from harness_lab_app.phase_watch import (
    LivePhaseGrader,
    PhaseWatch,
    expected_seconds,
    phase_history,
)
from harness_lab_app.run_pause import HOST_SLEEP_SECONDS, PauseControl
from harness_lab_app.run_service import RunService, continuation_source_dir
from harness_lab_app.runner_adapter import BenchRunAdapter
from harness_lab_app.sandbox_service import VALID_KINDS, SandboxService
from harness_lab_app.schemas import RunConfigCreate
from harness_lab_app.share_capture import ShareCaptureError, install_share_page
from harness_lab_app.share_report import share_route
from harness_lab_app.shared_tree import (
    LEASE_SECONDS,
    PAUSED_LEASE_SECONDS,
    REFRESH_SECONDS,
    TreeLeases,
    redis_leases,
    rewrites_shared_tree,
)
from harness_lab_app.target_service import TargetError, TargetService, clone_source
from harness_lab_app.validation import (
    build_validation_spec,
    describe_objective_for_judge,
    failed_commands,
    spec_deadline_seconds,
)

logger = logging.getLogger(__name__)

# How often a run waiting for the shared tree asks again (ADR-0082).
SHARED_TREE_POLL_SECONDS = 15

_AUDIT_TIMEOUT_SECONDS = 300
# `play` is a desktop that starts the case's own game on boot (ADR-0078): the
# same noVNC port, a different first window. `web` is a static server for a
# browser game (ADR-0117).
_SANDBOX_PORTS = {
    "terminal": "7681/tcp",
    "desktop": "6080/tcp",
    "play": "6080/tcp",
    "web": "8080/tcp",
}

# The web sandbox serves files a model wrote to the operator's browser and does
# nothing else, so it gets nothing else: no capability, no writable disk, no way
# to gain privileges, and little memory. Its port is published on loopback only.
_WEB_SANDBOX_HARDENING: dict[str, Any] = {
    "read_only": True,
    "cap_drop": ["ALL"],
    "security_opt": ["no-new-privileges"],
    "mem_limit": "256m",
    "pids_limit": 128,
}

if TYPE_CHECKING:
    from collections.abc import Callable

    from sqlalchemy.engine import Engine

    from harness_lab_app.executors import RunExecutor, RunHandle
    from harness_lab_app.models import TargetRepository

_FAILURE_TAIL_LINES = 30


# A run's harness condition decides how much of the lab the container hides
# (ADR-0049). `lab_root` hides nothing — there the lab's harness *is* the
# treatment. The in-target pair hides what an agent could otherwise pick up from
# the workspace's ancestors, but keeps `.github/` because bench_run.py projects
# the injected harness from it. `bare` hides all of it.
GOVERNANCE_MASK_FOR_SOURCE = {
    HarnessSource.lab_root: GOVERNANCE_MASK_NONE,
    HarnessSource.native: GOVERNANCE_MASK_ANCESTORS,
    HarnessSource.injected: GOVERNANCE_MASK_ANCESTORS,
    HarnessSource.bare: GOVERNANCE_MASK_ALL,
}


def _config_payload(session: Session, run: Run) -> RunConfigCreate:
    service = RunService(session)
    config = service.get_run_config(run.run_config_id)
    return RunConfigCreate(
        case_id=config.case_id,
        prompt_variant=config.prompt_variant,
        harness=config.harness,
        planner_model=config.planner_model,
        executor_model=config.executor_model,
        executor_effort=config.executor_effort,
        case_language=config.case_language,
        score_mode=config.score_mode,
        max_steps=config.max_steps,
        resume=config.resume,
        resume_from_step=config.resume_from_step,
        dry_run=config.dry_run,
        continuation_prompt=config.continuation_prompt,
        skills_disabled=list(config.skills_disabled),
        skills_extra=list(config.skills_extra),
        skills_invoke=list(config.skills_invoke),
        target_repo_id=config.target_repo_id,
        target_ref=config.target_ref,
        harness_source=config.harness_source,
    )


def _target_spec(session: Session, run: Run) -> dict[str, Any] | None:
    """The target block for ``case_spec.json``, or None for a local run.

    The runner container has no database, so everything it needs to clone and
    set up the repository is staged here by the worker (the same channel
    ``case_spec.json`` already uses for cases, ADR-0009).

    The **commit** is what is shipped, never the ref: the ref was already
    resolved at run creation (ADR-0029), and re-resolving it in the runner would
    let a run execute against a commit its own provenance does not name.
    """
    config = RunService(session).get_run_config(run.run_config_id)
    if not config.target_repo_id:
        return None
    try:
        target = TargetService(session).get_target(config.target_repo_id)
    except TargetError:
        # An archived-then-deleted target must not silently downgrade the run to
        # a local one: the case would run in a bare workspace and look fine.
        raise RuntimeError(
            f"Run {run.run_id} targets unknown repository '{config.target_repo_id}'."
        ) from None
    # The operator's own checkout when there is one (ADR-0042). Both the worker
    # and the runner container mount the lab root at /app, so a path under
    # data/checkouts resolves identically on both sides and the clone inside the
    # container never touches the network — which is what makes a private
    # repository runnable without putting a credential in a container.
    source = clone_source(target)
    return {
        "target_id": target.target_id,
        "repo_url": source,
        # Kept alongside for provenance: which repository this was, independent
        # of where its bytes were read from on the day of the run.
        "remote_url": target.repository_url,
        "ref": config.target_ref or target.default_ref,
        "commit": config.target_commit,
        "setup": list(target.setup_commands),
        # Which harness the agent will see inside the clone (ADR-0031). The
        # runner acts on this: `injected` projects the lab harness into the
        # workspace, `native` deliberately leaves the repo as it is.
        "harness_source": str(config.harness_source),
    }


def _case_prompt_text(case: Case, prompt_variant: str) -> str:
    """The prompt body for a variant, whatever form the case stores it in.

    Delegates to :func:`case_service.resolve_prompt_variant_text`, which reads
    a ``task.yaml``-style path off disk. The runner falls back to the raw
    stored value (a path string, or "") when that resolution fails, so a
    misconfigured variant degrades to an odd prompt rather than an error.
    """
    resolved = resolve_prompt_variant_text(case, prompt_variant)
    if resolved is not None:
        return resolved
    return case.prompt_variants.get(prompt_variant, "")


def _phase_prompts_for_variant(case: Case, prompt_variant: str) -> list[str]:
    """A case's later-step prompts, carrying the harness when the run's variant does.

    Each step is a fresh agent session, so the harness preamble that opens the
    ``harness`` variant's step 1 would otherwise govern only the first phase of
    a phased case and leave every later phase to the bare task (ADR-0079). The
    preamble is the same file ``make prompts`` builds that variant from, so the
    two cannot drift.
    """
    phases = list(case.step_prompts)
    if not phases or prompt_variant != "harness":
        return phases
    preamble_path = get_settings().repo_root / "benchmarks" / "_harness_preamble.md"
    if not preamble_path.is_file():
        return phases
    preamble = preamble_path.read_text()
    return [f"{preamble}\n{phase}" for phase in phases]


def _stage_harness_adapters(
    run_id: str, harness_source: object, mask: str
) -> list[str]:
    """Copy the registry's adapter files where a masked runner can read them.

    The `injected` arm projects the lab's harness into the target clone, and
    the adapter file (`CLAUDE.md`, `AGENTS.md`, …) is the document that
    projection splices the generated skills region into. That same file is
    masked to an empty stub inside the runner (ADR-0049), because the agent's
    cwd sits under the lab root and would otherwise read it from an ancestor.
    Both are right, and together they used to abort provisioning with
    "Adapter file is missing the generated-skills sentinels".

    The worker is not masked, so it stages the real bytes into the run
    directory, which no mask covers. `bench_run.inject_harness` prefers that
    directory when it exists and falls back to the repo root, so a lane that
    never masks keeps working untouched.
    """
    if (
        str(harness_source) != str(HarnessSource.injected)
        or mask == GOVERNANCE_MASK_NONE
    ):
        return []
    from ml_python_base.skills_sync.config import DEFAULT_REGISTRY_PATH, load_registry

    settings = get_settings()
    staged: list[str] = []
    try:
        registry = load_registry(settings.repo_root / DEFAULT_REGISTRY_PATH)
        destination = settings.data_runs_dir / run_id / "harness_source"
        destination.mkdir(parents=True, exist_ok=True)
        for tool in registry.tools:
            relative = tool.adapter_file
            if not relative:
                continue
            source = settings.repo_root / relative
            if not source.is_file():
                continue
            target = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            staged.append(relative)
    except Exception as exc:  # provisioning reports the real failure itself
        logger.warning("Could not stage harness adapters for %s: %s", run_id, exc)
    return staged


def _write_case_spec(
    session: Session,
    run_id: str,
    case_id: str,
    prompt_variant: str,
    *,
    continuation_prompt: str = "",
    parent_run_id: str | None = None,
    target: dict[str, Any] | None = None,
    harness_source: str = "lab_root",
    case_language: str = "",
) -> None:
    """Stage the case, as the DB holds it, for the DB-blind runner container.

    The runner container has no DB access, so the worker (which does) writes
    case_spec.json into the run dir on the host; because the repo is
    bind-mounted at /app, bench_run.py reads it at data/runs/<id>/case_spec.json
    (ADR-0009).

    Written for *every* case type, not only SWE-bench: without it a case that
    exists only in the DB — anything created from the web UI — has no
    benchmarks/<id>/task.yaml for bench_run.py to load, and the run dies with
    "Unknown case". A non-empty ``repo`` (an ``owner/repo`` slug) is what marks
    a spec as needing workspace provisioning; the generic branch leaves it
    empty. NOTE: a case may carry a ``subject_repo`` for provenance that is NOT
    cloneable (Tetris says ``ml-python-base``), so type — not subject_repo — is
    the gate.
    """
    try:
        case = CaseService(session).get_case(case_id)
    except ValueError:
        # No case row: drop any spec left over from a prior run reusing this id
        # rather than letting the runner act on a stranger's provisioning data.
        (get_settings().data_runs_dir / run_id / "case_spec.json").unlink(
            missing_ok=True
        )
        return
    run_dir = get_settings().data_runs_dir / run_id
    stale_spec = run_dir / "case_spec.json"
    meta = case.metadata_json or {}
    spec: dict[str, Any]
    if case.type == CaseType.swe_pro_instance:
        # Pro lane (docs/design-swe-bench-pro-lane.md): docker-image
        # provisioning + containerized validation. NOTE: the gold patch is
        # deliberately absent — this file is agent-readable via the bind mount.
        spec = {
            "case_type": "swe_pro",
            "repo": case.subject_repo or "",
            "base_commit": case.base_commit or "",
            "dockerhub_image": meta.get("dockerhub_image", ""),
            "before_repo_set_cmd": meta.get("before_repo_set_cmd", ""),
            "run_script": meta.get("run_script", ""),
            "parser": meta.get("parser", ""),
            "fail_to_pass": json.loads(meta.get("fail_to_pass", "[]")),
            "pass_to_pass": json.loads(meta.get("pass_to_pass", "[]")),
            "selected_test_files_to_run": json.loads(
                meta.get("selected_test_files_to_run", "[]")
            ),
            "prompt_variant": prompt_variant,
            "prompt": _case_prompt_text(case, prompt_variant),
        }
    elif case.type == CaseType.swe_bench_instance:
        spec = {
            "case_type": str(case.type),
            "repo": case.subject_repo or "",
            "repo_url": meta.get("repo_url", ""),
            "base_commit": case.base_commit or "",
            "python": meta.get("python", "3.11"),
            "install_pins": json.loads(meta.get("install_pins", "[]")),
            "test_patch": meta.get("test_patch", ""),
            "apply_test_patch": True,
            "fail_to_pass": json.loads(meta.get("fail_to_pass", "[]")),
            "pass_to_pass": json.loads(meta.get("pass_to_pass", "[]")),
            "prompt_variant": prompt_variant,
            "prompt": _case_prompt_text(case, prompt_variant),
        }
    else:
        # Everything the DB is the sole source of truth for: single_prompt,
        # multi_step, build_from_scratch, bugfix, repo_task. `repo` stays empty
        # so the runner provisions nothing and works in a bare workspace.
        spec = {
            "case_type": str(case.type),
            "case_id": case.case_id,
            "repo": "",
            "base_commit": case.base_commit or "",
            "prompt_variant": prompt_variant,
            "prompt": _case_prompt_text(case, prompt_variant),
            "step_prompts": _phase_prompts_for_variant(case, prompt_variant),
            "max_steps": case.max_steps,
            "constraints": list(case.constraints),
            "success_criteria": dict(case.success_criteria),
            # The starter files a bug-fix case begins from (ADR-0068).
            "starter_dir": meta.get("starter_dir", ""),
            # What the prompt names as the entry point; main.py when unset.
            "entry_point": meta.get("entry_point", ""),
            # `report`: the run is one step, measured on what it hands in
            # (ADR-0087).
            "deliverable": meta.get("deliverable", ""),
        }
        # The interview language (ADR-0105): the one asked for, else the
        # case's default, with the starter of that language. The case's grader
        # reads `language` from this file to pick the persona. A case with one
        # language gets no key at all: this file is hashed as the run's case,
        # and a key every case gained would re-bin every arm in the lab.
        # Raises for a language the case no longer offers, which fails the run
        # rather than interviewing in a language nobody chose.
        language, language_dir = resolve_language(case, case_language)
        if language:
            spec["language"] = language
            spec["starter_dir"] = language_dir
    if target:
        # An external target repository (ADR-0029). Carried alongside the case
        # rather than inside it: the case describes the task, the target
        # describes where it runs, and the same case must be pairable with any
        # number of repositories. `source` is the explicit provisioning
        # discriminator (ADR-0030) — the runner selects a strategy from it
        # instead of inferring one from the shape of the data.
        spec["source"] = "git_target"
        spec["target"] = target
    # At the top level, because that is where bench_run.py reads it
    # (`case_spec.get("harness_source")`), and unconditionally, because a
    # targetless run has a condition too: `bare` lives entirely without a
    # repository (ADR-0049). Staging it only inside the target block silently
    # degraded every declared non-`lab_root` run to `lab_root` — the agent ran
    # from the lab root with the lab's own governance loaded, a control arm
    # quietly turned into a second treatment arm, and the audit then judged it
    # against documents the condition said it never had.
    #
    # The target block, when there is one, is built from the same config field,
    # so the two can only disagree if a caller omitted the argument — in which
    # case the target's value is the better answer, because degrading a
    # declared condition to `lab_root` is the failure being guarded against.
    spec["harness_source"] = (
        (target or {}).get("harness_source") or "lab_root"
        if harness_source == "lab_root"
        else harness_source
    )
    if continuation_prompt:
        # A continuation replaces the instruction, not the case (ADR-0026): the
        # SWE fields, constraints and success criteria still describe the task
        # being measured. The canned step prompts are dropped — they scripted
        # the original attempt, and replaying them would talk past the state the
        # workspace is actually in.
        spec["prompt"] = continuation_prompt
        spec["continues_run"] = parent_run_id or ""
        if "step_prompts" in spec:
            spec["step_prompts"] = []
    run_dir.mkdir(parents=True, exist_ok=True)
    stale_spec.write_text(json.dumps(spec, indent=2))


def _seed_continuation_workspace(
    run_id: str, parent_run_id: str, resume_from_step: int = 0
) -> None:
    """Copy the parent's final workspace into the child's, before it starts.

    This is what makes a continuation continue anything: the runner is launched
    with ``--resume``, so ``validate_workspace`` keeps whatever is already at
    ``workspace/<run_id>`` instead of resetting it, and ``provision_workspace``
    short-circuits on the existing ``.git`` rather than re-cloning over it.

    A run continued from a step (``resume_from_step`` > 1) is not seeded: the
    retry already put back the workspace that run's last finished step left,
    and the parent's copy would erase that step's work.

    ``symlinks=True`` matches what ``finalize_workspace`` archived with — a
    workspace can hold a dangling venv symlink, and following it would either
    explode or silently inline gigabytes of interpreter.

    Raises:
        RuntimeError: the parent has no workspace left, so there is nothing to
            continue from. Better a failed run with that sentence than a child
            that quietly starts from an empty directory.
    """
    if resume_from_step > 1:
        return
    source = continuation_source_dir(parent_run_id)
    if source is None:
        raise RuntimeError(
            f"Cannot continue run {parent_run_id}: its workspace is gone "
            "(deleted, or never created)."
        )
    dest = get_settings().workspace_dir / run_id
    if dest.exists():
        # A retry of a continuation re-enters here; the seed must be the
        # parent's state, not whatever the previous attempt left behind.
        shutil.rmtree(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, dest, symlinks=True, ignore_dangling_symlinks=True)


def _provision_pro_workspace(session: Session, run_id: str, case_id: str) -> None:
    """Pre-provision a SWE-bench Pro workspace (worker side — docker access).

    The DB-blind runner container has no docker socket, so the image-based
    provisioning must happen before it starts (docs/design-swe-bench-pro-lane.md).
    No-op for non-Pro cases; raises on failure so the run is marked failed with
    the reason instead of the runner dying on an unprovisioned workspace.
    """
    try:
        case = CaseService(session).get_case(case_id)
    except ValueError:
        return
    if case.type != CaseType.swe_pro_instance:
        return
    script = get_settings().repo_root / "scripts" / "swebench_pro_common.py"
    result = subprocess.run(
        [sys.executable, str(script), "--provision-run", run_id],
        capture_output=True,
        text=True,
        timeout=1800,
    )
    for line in (result.stdout + "\n" + result.stderr).splitlines():
        if line.strip():
            session.add(RunEvent(run_id=run_id, message=line[:500]))
    session.commit()
    if result.returncode != 0:
        raise RuntimeError(
            f"SWE-bench Pro provisioning failed (rc={result.returncode})"
        )


def _cancel_requested(session: Session, run_id: str) -> bool:
    return _run_controls(session, run_id)[0]


def _run_controls(session: Session, run_id: str) -> tuple[bool, int]:
    """``(cancel_requested, extra_wait_seconds)``: what a person asked of the run."""
    session.expire_all()
    run = session.exec(select(Run).where(Run.run_id == run_id)).first()
    if run is None:
        return False, 0
    return bool(run.cancel_requested), int(run.extra_wait_seconds or 0)


# `--- Step 3/5 ---`: bench_run's marker for the start of a step.
_STEP_MARKER_RE = re.compile(r"---\s*Step\s+(\d+)/(\d+)\s*---")


def _wall_clock() -> float:
    """Seconds since the epoch: the clock every run budget is measured on.

    A function rather than a bare ``time.time`` so tests can drive it.
    """
    return time.time()


def _monotonic() -> float:
    """The kernel's monotonic clock, which stands still while the host sleeps."""
    return time.monotonic()


def _redact_api_key(run_id: str, key: str, since: float = 0.0) -> int:
    """Scrub an antigravity_cli run's Gemini API key from everything it wrote.

    Covers the run directory and the agent's workspace (what diffs, the judge,
    the audit and an ad hoc patch read), and any other file in the lab tree
    modified since the run started: the container mounts the whole lab
    read-write, so an agent (or code it ran) can write the key anywhere in it,
    where the next container of any harness would read it. A hit is logged,
    recorded in ``metadata.json`` as ``secret_exposed``, and means the key
    should be rotated. Exact-value matching only: an encoded or compressed copy
    is not caught (documented in ADR-0096). Never raises.
    """
    from harness_lab_app.api_key_auth import redact_file, redact_tree

    if not key:
        return 0
    settings = get_settings()
    hits = 0
    with contextlib.suppress(Exception):
        hits += redact_tree(settings.data_runs_dir / run_id, key)
        hits += redact_tree(settings.workspace_dir / run_id, key)
        if since:
            for path in _lab_files_changed_since(settings.repo_root, since):
                hits += redact_file(path, key)
    if hits:
        logger.warning(
            "antigravity_cli run %s: the Gemini API key appeared %d time(s) in "
            "files and was redacted; rotate the key",
            run_id,
            hits,
        )
        metadata = settings.data_runs_dir / run_id / "metadata.json"
        with contextlib.suppress(Exception):
            data = json.loads(metadata.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data["secret_exposed"] = {
                    "credential": "GEMINI_API_KEY",
                    "hits": hits,
                }
                metadata.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return hits


#: Trees skipped when looking for files a run changed outside its own folders:
#: the run's own directories are scrubbed whole, and these are large, other
#: runs' (scrubbed by their own pass) or not text.
_SCRUB_SKIP = (
    ".git",
    "node_modules",
    ".venv",
    "data/runs",
    "workspace",
    "data/pnpm-store",
)


def _lab_files_changed_since(root: Path, since: float) -> list[Path]:
    """Regular files under the lab root modified after ``since`` (bounded)."""
    found: list[Path] = []
    skip = {root / part for part in _SCRUB_SKIP}
    for dirpath, dirnames, filenames in os.walk(root):
        current = Path(dirpath)
        dirnames[:] = [d for d in dirnames if current / d not in skip]
        for name in filenames:
            path = current / name
            try:
                if path.is_symlink() or path.stat().st_mtime < since:
                    continue
            except OSError:
                continue
            found.append(path)
            if len(found) >= 5000:
                return found
    return found


def _drain(handle: RunHandle, lines: Queue[tuple[str, str] | None]) -> None:
    try:
        for item in handle.iter_lines():
            lines.put(item)
    finally:
        lines.put(None)


@dataclass
class StreamOutcome:
    """Why streaming ended, and what the run last said before it did."""

    # None when the process ended on its own; otherwise "cancelled", "timeout",
    # "stalled", "model_silent", "endpoint", "slow_phase" or "lease_lost". At
    # most one applies — the loop stops the handle on the first one it sees.
    stop_reason: str | None
    tail: deque[str]
    # Seconds of silence when the run was stopped. Only meaningful for the two
    # silence verdicts, where it is the whole evidence, so it goes in the
    # failure message.
    silent_seconds: float = 0.0
    # Provider requests that failed back-to-back with no progress in between,
    # and the last one's text. The evidence behind an "endpoint" verdict.
    stream_errors: int = 0
    last_error: str = ""
    # Lifetime totals, never reset: requests handed to the provider (retries
    # included) and how many failed. `failed_requests >= model_requests > 0`
    # means the model was never heard from at all — the evidence behind
    # voiding a run that otherwise ended cleanly (see `_never_answered_failure`).
    model_requests: int = 0
    failed_requests: int = 0


def _stream_run(
    session: Session,
    run_id: str,
    handle: RunHandle,
    timeout_seconds: int,
    stall_seconds: int = 0,
    model_wait_seconds: int = 0,
    max_stream_errors: int = 0,
    harness: str = "",
    phase_watch: PhaseWatch | None = None,
    live_grader: LivePhaseGrader | None = None,
    lease_lost: threading.Event | None = None,
    pause: PauseControl | None = None,
) -> StreamOutcome:
    """Persist run output as RunEvents; watch for the four ways a run goes bad.

    ``pause`` freezes and thaws the run when a person asks (ADR-0122). A paused
    run is judged by nobody, and the time it was stopped (or the host slept)
    moves every deadline: none of it was the agent's.

    ``lease_lost`` is set by the shared-tree lease keeper (ADR-0082) when the
    run no longer holds the tree; the run is then stopped (``lease_lost``).

    ``phase_watch`` adds a fifth, per phase rather than per run: a phase past
    its expected time is flagged for a person to decide on, and stopped only
    when nobody does (``slow_phase``). ``live_grader`` grades each phase as it
    finishes. Both are optional, so a single-step case is watched as before.

    ``stall_seconds`` catches the failure ``timeout_seconds`` structurally
    cannot: a run that is not slow but *stuck*, producing nothing while its
    total budget ticks away. The two are indistinguishable from outside the
    process, so they need separate clocks — one since the start, one since the
    last byte of output.

    A single silence clock, though, cannot tell a wedged agent from a model
    that has simply not answered yet, and the two deserve opposite verdicts.
    opencode announces the moment it hands a request to the provider, so the
    budget applied to a silence is chosen by what the run was doing when it
    went quiet: ``stall_seconds`` for a tool call, ``model_wait_seconds`` for a
    request in flight. ``max_stream_errors`` covers the third case, where the
    provider is answering — with failures — and opencode would retry until the
    budget ran out. Zero disables any of the three.

    ``harness`` selects whose words those are. The markers used to be
    opencode's, applied to every run, so a ``claude`` run never once looked
    like it was waiting on a model and every quiet gateway was charged to the
    agent as a stall. A harness :mod:`harness_lab_app.run_failures` does not
    know resolves the ambiguity the safe way: unattributable silence is a lab
    failure, never an agent one.
    """
    lines: Queue[tuple[str, str] | None] = Queue()
    reader = threading.Thread(target=_drain, args=(handle, lines), daemon=True)
    reader.start()

    tail: deque[str] = deque(maxlen=_FAILURE_TAIL_LINES)
    stop_reason: str | None = None
    silent_seconds = 0.0
    stream_errors = 0
    last_error = ""
    model_requests = 0
    failed_requests = 0
    awaiting_model = False
    stopped = False
    step: int | None = None
    step_started: float | None = None
    extra_wait = 0
    # Wall-clock time, not `time.monotonic()`: the worker runs in Docker
    # Desktop's VM, whose monotonic clock stops while the host sleeps. A run
    # that spanned three hours of a laptop's sleep was measured at 28% of its
    # real length and outlived its two-hour budget by three hours
    # (racing3d-v1-K-001). Sleeping time is seen, recorded and then excluded
    # by ``pause`` (ADR-0122), instead of silently missing from the clock.
    started = _wall_clock()
    last_output = started
    last_cancel_check = 0.0
    while True:
        # Read together: a gap between the two clocks is the host sleeping.
        now, mono = _wall_clock(), _monotonic()
        if stop_reason is None:
            if now - last_cancel_check >= 1.0:
                last_cancel_check = now
                cancelled, extra_wait = _run_controls(session, run_id)
                if pause is not None:
                    moved = pause.tick(now, mono, cancelled=cancelled)
                    if moved > 0:
                        started += moved
                        last_output = min(now, last_output + moved)
                        if step_started is not None:
                            step_started = min(now, step_started + moved)
                        if phase_watch is not None:
                            phase_watch.shift(moved)
                if cancelled:
                    stop_reason = "cancelled"
                elif pause is not None and pause.paused:
                    pass  # frozen: nothing it does or does not do is its own
                elif lease_lost is not None and lease_lost.is_set():
                    stop_reason = "lease_lost"
                elif phase_watch is not None:
                    stop_reason = phase_watch.tick(step, step_started, extra_wait, now)
                if live_grader is not None and not (pause and pause.paused):
                    live_grader.poll()
            watched = not (pause and pause.paused)
            if watched and stop_reason is None and now - started >= timeout_seconds:
                stop_reason = "timeout"
            if watched and stop_reason is None:
                # Which silence this is decides both the budget and the
                # verdict. A local model is quiet for as long as it takes to
                # process the prompt before the first token — measured at 318s
                # for 24k tokens on the box that runs qwen3.6-35b — so the two
                # budgets are orders of magnitude apart, and charging a run the
                # wrong one is how a healthy model gets recorded as stuck.
                budget = model_wait_seconds if awaiting_model else stall_seconds
                quiet = now - last_output
                if budget > 0 and quiet >= budget:
                    stop_reason = "model_silent" if awaiting_model else "stalled"
                    silent_seconds = quiet
        if stop_reason is not None and not stopped:
            # Stopping the handle is what unblocks the reader thread: it kills
            # the container, the log stream hits EOF, `_drain` posts its
            # sentinel and this loop leaves through the `break` below.
            stopped = True
            handle.stop()
        try:
            item = lines.get(timeout=0.2)
        except Empty:
            continue
        if item is None:
            break
        # Any output at all resets the stall clock, including the blank lines
        # dropped just below — a run that is talking is a run that is alive.
        last_output = _wall_clock()
        level, message = item
        if not message:
            continue
        session.add(RunEvent(run_id=run_id, level=level, message=message))
        session.commit()
        tail.append(message)
        marker = _STEP_MARKER_RE.search(message)
        if marker is not None:
            step, step_started = int(marker.group(1)), last_output
        awaiting_model = run_failures.awaits_model_response(message, harness)
        if run_failures.is_model_request(message, harness):
            model_requests += 1
        if run_failures.is_stream_error(message, harness):
            stream_errors += 1
            failed_requests += 1
            last_error = message
            if stop_reason is None and 0 < max_stream_errors <= stream_errors:
                stop_reason = "endpoint"
        elif not run_failures.is_retry_noise(message, harness):
            # Real work happened, so whatever failed before was survivable.
            stream_errors = 0
    if pause is not None:
        pause.close(_wall_clock(), _monotonic())
    return StreamOutcome(
        stop_reason,
        tail,
        silent_seconds,
        stream_errors,
        last_error,
        model_requests,
        failed_requests,
    )


def _with_tail(message: str, tail: str, heading: str) -> str:
    """Attach the evidence to a verdict, so nobody has to go dig for it."""
    return f"{message}\n\n{heading}\n{tail}" if tail else message


def _stall_failure(outcome: StreamOutcome, tail: str) -> str:
    """The verdict for a run that went quiet with no model request in flight.

    Which means the agent's own last act is what it is stuck inside, and the
    tail is that act — the single most useful thing to read next, so it ships
    with the verdict.
    """
    minutes = round(outcome.silent_seconds / 60)
    message = (
        f"Run stalled: no output for {minutes} minutes and no model request was "
        "in flight, so the run was stopped rather than left to burn its "
        "remaining time budget. The agent is blocked in a tool call that will "
        "never return (a shell command holding its stdout pipe open, a process "
        "that ignores SIGTERM). Retry, or run it again with a narrower step."
    )
    return _with_tail(message, tail, "Last output before the stall:")


def _model_silence_failure(outcome: StreamOutcome, tail: str, budget: int) -> str:
    """The verdict for a run stopped while the model still owed it a first token.

    Deliberately not called a stall: the run did nothing wrong, a budget the
    lab chose ran out. Naming the knob in the message is the point — the
    operator reading this is the one who can tell "too slow to be worth it"
    from "too slow for a threshold set too low", and only they should decide.
    """
    minutes = round(outcome.silent_seconds / 60)
    message = (
        "No model response: the endpoint accepted the request and sent nothing "
        f"back for {minutes} minutes, so the run was stopped. Nothing was "
        "learned about the model here, so this does not count as an attempt. "
        "On a local model this silence is prompt-processing time before the "
        "first token and it grows with the prompt — if the model is merely "
        f"slow, raise run_model_wait_seconds (currently {budget}s). Otherwise "
        "the endpoint is wedged: check that the model is loaded and that its "
        "context window fits the prompt (docs/local-model-runtime-config.md)."
    )
    return _with_tail(message, tail, "Last output before the silence:")


def _endpoint_failure(outcome: StreamOutcome, tail: str) -> str:
    """The verdict for a run that spent itself retrying a provider that refused."""
    message = (
        f"Model endpoint failing: {outcome.stream_errors} provider requests "
        "failed back-to-back with no progress in between, so the run was "
        "stopped instead of retrying until its time budget ran out. Nothing "
        "was learned about the model, so this does not count as an attempt. "
        "Check that the endpoint is reachable from the runner container and "
        "that the model id and context window are configured "
        "(docs/local-model-runtime-config.md)."
    )
    error = outcome.last_error.strip()
    if error:
        return _with_tail(message, error[-600:], "Last error:")
    return _with_tail(message, tail, "Last output:")


def _model_never_answered(outcome: StreamOutcome) -> bool:
    """True when the run made model requests and not one of them was answered."""
    return 0 < outcome.model_requests <= outcome.failed_requests


def _never_answered_failure(outcome: StreamOutcome, tail: str) -> str:
    """The verdict for a run that ended on its own without one model response.

    The watchdog verdicts all require the run to still be alive when the
    threshold trips. Run instance_qutebrowser…-K-003 slipped past every one of
    them: both provider requests died in two seconds on a gateway config error
    (`max_tokens` above the model's completion cap) — fewer errors than
    `run_max_stream_errors` — opencode gave up, and the harness script carried
    on to scoring, archived an empty diff and exited 0. Recorded as
    `completed`, score 0, it read as "the model attempted the case and
    resolved nothing" on the leaderboard, when the model was never heard from.
    Sharing the `Model endpoint failing:` prefix keeps the taxonomy in
    :mod:`harness_lab_app.run_failures` a closed set.
    """
    message = (
        f"Model endpoint failing: all {outcome.model_requests} provider "
        "requests made by this run failed, so it ended without a single model "
        "response. The harness may still have exited cleanly and archived an "
        "empty result, but nothing was learned about the model, so this does "
        "not count as an attempt. The request itself is being rejected — "
        "check the model id, context window and completion-token cap at the "
        "gateway (docs/local-model-runtime-config.md)."
    )
    error = outcome.last_error.strip()
    if error:
        return _with_tail(message, error[-600:], "Last error:")
    return _with_tail(message, tail, "Last output:")


def _wait_bounded(
    handle: RunHandle, deadline_seconds: float, grace_seconds: float = 30.0
) -> int:
    """Join the run's process, but never for longer than the deadline.

    The watchdog decides *why* a run must end; this guarantees the worker gets
    to act on that decision. `handle.wait()` on its own is unbounded — a
    container that ignores SIGTERM, or a docker daemon that stops answering,
    parks the worker thread on a run that is already over and no verdict is
    ever written. The validation lane has had a deadline on its wait since
    ADR-0048; the agent lane did not, which is the whole of this gap.
    """
    result: list[int] = []

    def _join() -> None:
        with contextlib.suppress(Exception):
            result.append(handle.wait())

    joiner = threading.Thread(target=_join, daemon=True)
    joiner.start()
    joiner.join(timeout=max(1.0, deadline_seconds))
    if result:
        return result[0]
    # Still running past its own timeout plus a grace period: ask once more,
    # then stop waiting. `grace_seconds` is how long a stopped process is given
    # to report its real exit code; after that, -1 — the lab's "no exit code
    # was observed", which is not the same as "it exited cleanly".
    with contextlib.suppress(Exception):
        handle.stop()
    joiner.join(timeout=max(0.0, grace_seconds))
    return result[0] if result else -1


def _watchdog_failure(outcome: StreamOutcome, settings: Any, tail: str) -> str:
    """The failure reason for a run the watchdog stopped.

    Each branch names a different culprit — the agent, the endpoint, the clock
    — and :mod:`harness_lab_app.run_failures` reads these prefixes back to
    decide which of them measured anything. The two must move together.
    """
    if outcome.stop_reason == "stalled":
        return _stall_failure(outcome, tail)
    if outcome.stop_reason == "model_silent":
        return _model_silence_failure(
            outcome, tail, getattr(settings, "run_model_wait_seconds", 0)
        )
    if outcome.stop_reason == "endpoint":
        return _endpoint_failure(outcome, tail)
    if outcome.stop_reason == "lease_lost":
        return _with_tail(
            "Shared-tree lease lost: the lab could not keep its hold on the skill "
            "catalog (ADR-0082), so another run may have rewritten it under this "
            "one. Stopped rather than measured; retry it.",
            tail,
            "Last output:",
        )
    if outcome.stop_reason == "slow_phase":
        return _with_tail(
            "Phase too slow: it ran past its expected time, nobody chose to keep "
            "waiting within the grace period, and the case's policy is to stop. "
            "The work it left was graded. Raise the case's phase_budget_minutes, "
            "or keep waiting from the run page next time.",
            tail,
            "Last output:",
        )
    return f"Run timed out after {settings.run_timeout_seconds}s"


def _case_agent_machine(session: Session, case_id: str) -> tuple[str, list[str]]:
    """The image a case's agent runs in and the grading it must not read.

    The image is the case's own (ADR-0078) or ``""``; the hidden paths are the
    case's ``agent_hidden`` (ADR-0079), to which the executor adds the lab-wide
    calibration references. A case naming something the lab refuses fails the
    run here, before a container starts, with the reason — never a silent fall
    back, which would grade a Godot case in a runner that has no Godot, or let
    an agent read the grader it was told was hidden.
    """
    try:
        case = CaseService(session).get_case(case_id)
    except ValueError:
        # No case row. The runner can still load the case from its
        # `task.yaml`, so a case that declares its own machine there must not
        # fall back to the shared one: that would run a Godot case without
        # Godot, and leave its grader readable (fail closed, not open).
        if _task_declares_own_machine(case_id):
            raise RuntimeError(
                f"Case {case_id} declares its own image or hidden grading in "
                "task.yaml but is not in the database; import it (restart the "
                "API, or POST /api/cases/seed) before running it."
            ) from None
        return "", []
    try:
        return runner_image_for(case), agent_hidden_for(case)
    except CaseProfileError as exc:
        raise RuntimeError(f"Case {case_id}: {exc}") from exc


def _task_declares_own_machine(case_id: str) -> bool:
    """Whether ``benchmarks/<case_id>/task.yaml`` names an image or hidden paths."""
    import yaml

    benchmarks = getattr(get_settings(), "benchmarks_dir", None)
    if benchmarks is None:
        return False
    task = Path(benchmarks) / case_id / "task.yaml"
    if not task.is_file():
        return False
    try:
        raw = yaml.safe_load(task.read_text()) or {}
    except (OSError, yaml.YAMLError):
        # Unreadable: the runner will not load it either, so nothing leaks.
        return False
    return isinstance(raw, dict) and bool(
        raw.get("runner_image") or raw.get("agent_hidden")
    )


def _execute_run_body(
    run_id: str,
    executor: RunExecutor,
    db_engine: Engine | None = None,
    *,
    lane: str = RUN_QUEUE,
    leases: TreeLeases | None = None,
) -> None:
    with Session(db_engine if db_engine is not None else engine) as session:
        run = session.exec(select(Run).where(Run.run_id == run_id)).first()
        if run is None:
            return
        if run.state != RunState.pending:
            # acks_late redelivery or duplicate enqueue: never re-execute.
            session.add(
                RunEvent(
                    run_id=run_id,
                    message=f"Skipping execution: run state is {run.state}",
                )
            )
            session.commit()
            return
        if leases is None:
            _execute_pending_run(session, run, executor, lane)
            return
        exclusive = rewrites_shared_tree(_config_payload(session, run))
        if not _wait_for_shared_tree(session, run_id, leases, exclusive):
            # Cancelled while waiting: give back the waiting place, or new
            # shared runs stay blocked behind a run that will never start.
            with contextlib.suppress(Exception):
                leases.release(run_id, exclusive)
            return
        stop = threading.Event()
        lost = threading.Event()
        paused = threading.Event()

        def hold(on: bool) -> None:
            """A paused run's lease must outlive the host's sleep (ADR-0122)."""
            if on:
                paused.set()
            else:
                paused.clear()
            # Now, not at the keeper's next turn: the lid may close at once.
            # When it fails, the keeper sets it right within a refresh.
            with contextlib.suppress(Exception):
                leases.refresh(run_id, exclusive, seconds=_lease_seconds(paused))

        keeper = threading.Thread(
            target=_keep_lease,
            args=(leases, run_id, exclusive, stop, lost, paused),
            name=f"lease-{run_id}",
            daemon=True,
        )
        keeper.start()
        try:
            _execute_pending_run(
                session, run, executor, lane, lease_lost=lost, hold_lease=hold
            )
        finally:
            stop.set()
            if exclusive:
                _heal_ablated_tree(session, run_id)
            with contextlib.suppress(Exception):
                leases.release(run_id, exclusive)


def _restore_skill_views() -> None:
    """Every native skill view back to the full governed set (`make sync-skills`)."""
    from ml_python_base.skills_sync.cli import main as skills_sync_main

    code = skills_sync_main(["--root", str(get_settings().repo_root), "sync"])
    if code != 0:
        raise RuntimeError(f"skills_sync sync exited {code}")


def _heal_ablated_tree(session: Session, run_id: str) -> None:
    """Undo a skill ablation the runner could not, before the tree is shared again.

    ``bench_run.py`` restores the lab's skill views from ``atexit``, which does
    not run when the runner is killed (a stalled run ends in SIGKILL, exit
    137). The views then stayed ablated until the next run started: the tree
    showed ~30 deleted skill files and trimmed CLAUDE.md/AGENTS.md, and a
    commit made in between carried them (2026-11-23). Idempotent after a clean
    exit. Never raises: the lease must still be given back.
    """
    try:
        _restore_skill_views()
    except Exception as exc:
        with contextlib.suppress(Exception):
            session.rollback()
            session.add(
                RunEvent(
                    run_id=run_id,
                    level="warning",
                    message="The run's skill ablation could not be undone, so the "
                    "lab's skill views may still be ablated. Run `make "
                    f"sync-skills` before committing: {exc!r}",
                )
            )
            session.commit()


def _execute_pending_run(
    session: Session,
    run: Run,
    executor: RunExecutor,
    lane: str,
    lease_lost: threading.Event | None = None,
    hold_lease: Callable[[bool], None] | None = None,
) -> None:
    settings = get_settings()
    run_id = run.run_id
    service = RunService(session)
    claimed = service.claim_pending(run_id, lane=lane)
    if claimed is None:
        # Cancelled (or taken by another delivery) since the worker read it.
        # Nothing has started, so there is nothing to stop or to record.
        session.expire_all()
        return
    run = claimed
    # The key an antigravity_cli run is given, read once at its start: the
    # scrub after it must look for *this* key even if the operator rotates or
    # removes it mid-run, and it must run whatever way the run ends.
    agy_key = ""
    started_at = time.time()
    try:
        # Rebuild the command at execution time; the stored Run.command is
        # only a preview and may predate config/adapter changes.
        config_payload = _config_payload(session, run)
        if config_payload.harness == "antigravity_cli":
            from harness_lab_app.api_key_auth import read_key

            agy_key = read_key()
        command = BenchRunAdapter().build_command(run_id, config_payload)
        run.command = command
        session.add(run)
        session.commit()

        # A continuation starts from its parent's final state, so seed the
        # workspace before anything else touches it (ADR-0026).
        if run.parent_run_id:
            _seed_continuation_workspace(
                run_id, run.parent_run_id, config_payload.resume_from_step
            )

        # Stage repo-task provisioning data for the container (no-op for
        # non-repo cases like Tetris).
        _write_case_spec(
            session,
            run_id,
            config_payload.case_id,
            config_payload.prompt_variant,
            continuation_prompt=config_payload.continuation_prompt,
            parent_run_id=run.parent_run_id,
            target=_target_spec(session, run),
            harness_source=str(config_payload.harness_source),
            case_language=config_payload.case_language,
        )
        # Pro lane only: image-based provisioning needs docker, which the
        # runner lacks — do it here before the container starts. Skipped for
        # a continuation: the workspace it would build is the one we just
        # seeded, and rebuilding it would discard the parent's work.
        if not run.parent_run_id:
            _provision_pro_workspace(session, run_id, config_payload.case_id)

        # How much of the lab's own governance the container hides
        # (ADR-0049). The keyword is passed only when there is something to
        # hide, so an unmasked run reaches the executor exactly as before.
        mask = GOVERNANCE_MASK_FOR_SOURCE.get(
            config_payload.harness_source, GOVERNANCE_MASK_NONE
        )
        # An injected arm has to read the very adapter files that mask
        # hides, so the worker — which is not masked — stages them where
        # the runner can still reach them.
        _stage_harness_adapters(run_id, config_payload.harness_source, mask)
        # The mask and the image are passed only when there is something to
        # pass; `hidden` always is, because the agent's container is the one
        # container the calibration references must never reach.
        options: dict[str, Any] = {}
        if mask != GOVERNANCE_MASK_NONE:
            options["governance_mask"] = mask
        # The harness decides which skill mirror stays visible in the runner
        # and, for codex/gemini, which provider session is mounted (ADR-0094).
        # Passed only when set, so every existing call shape is unchanged.
        if config_payload.harness:
            options["harness"] = config_payload.harness
        image, hidden = _case_agent_machine(session, config_payload.case_id)
        if image:
            options["image"] = image
        # Always passed for the agent's container — even empty, the lab's
        # calibration references are masked out of it (ADR-0079).
        options["hidden"] = hidden
        # Its own folder, read-only, when the case is an authored benchmark
        # (ADR-0087).
        benchmarks = getattr(settings, "benchmarks_dir", None)
        if (
            benchmarks is not None
            and (Path(benchmarks) / config_payload.case_id / "task.yaml").is_file()
        ):
            options["case_dir"] = f"benchmarks/{config_payload.case_id}"
        handle = executor.start(run_id, command, **options)
        phase_watch, live_grader = _phase_supervision(
            session,
            run_id,
            config_payload.case_id,
            config_payload.max_steps,
            settings,
        )
        # A paced case may need more than the lab's default total: its
        # phases are watched one by one, and this is only the ceiling.
        run_timeout = settings.run_timeout_seconds
        with contextlib.suppress(ValueError):
            run_timeout = run_timeout_for(
                CaseService(session).get_case(config_payload.case_id), run_timeout
            )
        try:
            outcome = _stream_run(
                session,
                run_id,
                handle,
                run_timeout,
                getattr(settings, "run_stall_seconds", 0),
                getattr(settings, "run_model_wait_seconds", 0),
                getattr(settings, "run_max_stream_errors", 0),
                harness=str(config_payload.harness or ""),
                phase_watch=phase_watch,
                live_grader=live_grader,
                lease_lost=lease_lost,
                pause=PauseControl(
                    session,
                    run_id,
                    settings.data_runs_dir / run_id,
                    handle,
                    now=_wall_clock(),
                    mono=_monotonic(),
                    hold=hold_lease,
                ),
            )
        finally:
            if phase_watch is not None:
                phase_watch.close()
            if live_grader is not None:
                # A grade in flight finishes before the final validation,
                # which reinstalls the same dependency folder and regrades
                # the same snapshots. Bounded by the longest a pass can
                # take (every command at its own deadline), so it waits
                # out a slow Godot harvest yet never holds the run forever.
                deadline = _live_grade_deadline(session, run_id, config_payload.case_id)
                if not live_grader.join(timeout=deadline):
                    logger.warning(
                        "Live grade of %s still running after %ss; final "
                        "validation starts anyway",
                        run_id,
                        deadline,
                    )
        live = live_grader.measured() if live_grader is not None else None
        exit_code = _wait_bounded(handle, run_timeout + 60)
        if agy_key:
            # Before anything reads, grades, indexes or exports the run: code
            # the agent ran could read the Gemini API key (api_key_auth), and
            # a file it wrote may hold it even though every line the runner
            # streamed was already redacted.
            _redact_api_key(run_id, agy_key, since=started_at)
        if outcome.stop_reason == "cancelled":
            service.mark_cancelled(run_id, exit_code)
            if _cut_measures_the_agent(outcome.stop_reason):
                _grade_what_was_left(session, run_id, "cancelled", live)
        elif outcome.stop_reason is not None:
            service.mark_finished(
                run_id,
                exit_code if exit_code != 0 else -1,
                _watchdog_failure(outcome, settings, "\n".join(outcome.tail)[-600:]),
            )
            # A run cut for time still built something, and the work it
            # left is graded rather than thrown away. A run cut because the
            # model never answered measured nothing and is not graded.
            if _cut_measures_the_agent(outcome.stop_reason):
                _grade_what_was_left(session, run_id, outcome.stop_reason, live)
        else:
            failure = None
            if _model_never_answered(outcome):
                # Checked before the exit code: a clean exit earned by
                # archiving an empty result is still not a measurement.
                failure = _never_answered_failure(
                    outcome, "\n".join(outcome.tail)[-600:]
                )
            elif exit_code != 0:
                failure = "\n".join(outcome.tail)[-1000:] or "Run failed with no output"
            service.mark_finished(
                run_id,
                exit_code if failure is None or exit_code != 0 else -1,
                failure,
            )
            if failure is None:
                _run_objective_validation(session, run_id)
                # An ad hoc run (ADR-0095) is judged by the operator, not by a
                # rubric, and has no phased checks to grade per step.
                if not is_adhoc_id(run_id):
                    _autoscore_run(session, run_id)
                    _run_step_validation(session, run_id, live)
        # Attribution is useful for any run that produced step logs
        # (including cancelled/failed), so index it regardless of outcome.
        _index_attribution(session, run_id)
        _index_artifacts(session, run_id)
        _check_harness_provenance(session, run_id)
        # Scored for every terminal run, not only successful ones: a run
        # that failed still spent tokens and produced a diff, and excluding
        # it would make cost aggregates describe only the runs that worked.
        _record_scores(session, run_id)
        # Every terminal run, whatever its verdict: an experiment closes on
        # its last run stopping, not on its last run succeeding.
        _close_experiment_for_run(session, run_id)
        # Last, and outside every branch: a failed run is exactly the one
        # an operator wants to open in Langfuse.
        _export_langfuse_traces(session, run_id)
        _finalize_adhoc_run(session, run_id)
    except Exception as exc:
        service.mark_finished(run_id, -1, f"Executor error: {exc!r}")
    finally:
        if agy_key:
            # Again on every way out (an executor error skips the pass above);
            # idempotent: a scrubbed file has nothing left to match.
            _redact_api_key(run_id, agy_key, since=started_at)


def _phase_supervision(
    session: Session, run_id: str, case_id: str, max_steps: int, settings: Any
) -> tuple[PhaseWatch | None, LivePhaseGrader | None]:
    """The phase watch and the live grader for a multi-step run, or ``(None, None)``.

    A single-step run has no phases to watch: its total and silence budgets
    are the whole supervision, as before.
    """
    if int(max_steps or 1) <= 1:
        return None, None
    run_dir = settings.data_runs_dir / run_id
    floor = int(getattr(settings, "run_phase_floor_seconds", 0) or 0)
    budget_minutes: int | None = None
    on_slow = "stop"
    with contextlib.suppress(ValueError, CaseProfileError):
        budget_minutes, on_slow = slow_policy_for(
            CaseService(session).get_case(case_id)
        )
    watch: PhaseWatch | None = None
    if floor > 0 or budget_minutes:
        history = phase_history(settings.data_runs_dir, case_id, run_id)

        def budget_for(step: int) -> int:
            return expected_seconds(
                step,
                case_budget_minutes=budget_minutes,
                history=history,
                floor_seconds=floor,
            )

        def flag(message: str) -> None:
            # Its own session: the watchdog's is mid-loop and must stay clean.
            with Session(session.get_bind()) as own:
                own.add(RunEvent(run_id=run_id, level="warning", message=message))
                own.commit()

        watch = PhaseWatch(
            run_dir=run_dir,
            budget_for=budget_for,
            grace_seconds=int(getattr(settings, "run_slow_grace_seconds", 900) or 0),
            on_slow=on_slow,
            on_flag=flag,
        )

    def grade(step: int, first: bool) -> dict[str, Any] | None:
        from harness_lab_app.validation_service import ValidationService

        # A thread of its own needs a session of its own.
        with Session(session.get_bind()) as own:
            return ValidationService(own).grade_step_live(
                run_id, step, install_deps=first
            )

    return watch, LivePhaseGrader(run_dir, grade)


# What a live grade is waited for when the case cannot be read: the default
# deadline of one command, the floor below which no grade can finish.
_LIVE_GRADE_FALLBACK_SECONDS = 900


def _live_grade_deadline(session: Session, run_id: str, case_id: str) -> int:
    """How long the final validation waits for a live grade still in flight.

    A live grade is one pass over the case's validation spec (setup included,
    the first time), so its longest possible run is the sum of its commands'
    deadlines. A shorter fixed wait let the final validation start beside a
    Godot harvest allowed 900 seconds, on the same dependency folder.
    """
    try:
        case = CaseService(session).get_case(case_id)
        return max(
            _LIVE_GRADE_FALLBACK_SECONDS,
            spec_deadline_seconds(build_validation_spec(case, run_id)),
        )
    except Exception:  # a wait bound must never fail the run
        return _LIVE_GRADE_FALLBACK_SECONDS


# Cuts after which the agent's work is still evidence about the agent: it was
# working, and was stopped for taking too long or by a person. The other two
# watchdog verdicts — the model never answered, the endpoint kept refusing —
# measured nothing, so there is nothing of the agent's to grade.
_GRADED_CUTS = frozenset({"timeout", "stalled", "slow_phase", "cancelled"})


def _cut_measures_the_agent(stop_reason: str | None) -> bool:
    return stop_reason in _GRADED_CUTS


def _archive_cut_workspace(run_id: str) -> bool:
    """Archive a stopped run's live workspace where validation looks for it.

    ``bench_run`` archives the workspace in its last phase, which a stopped
    container never reaches: the work stays in ``workspace/<run_id>/``. Copying
    it to ``data/runs/<run_id>/workspace`` gives the cut run the same archive a
    finished one has, so its grade, its Play tab and a continuation all find it.
    The live copy is left in place; the next managed run resets it.
    """
    settings = get_settings()
    live = settings.workspace_dir / run_id
    archived = settings.data_runs_dir / run_id / "workspace"
    if not live.is_dir() or not any(live.iterdir()):
        # Nothing live: whatever was archived (a run that finished cleanly)
        # is the work, and is graded as it is.
        return archived.is_dir()
    # The live tree is the run's latest state and replaces any archive. A
    # retry resumes on the same workspace while the archive still holds the
    # attempt before it: racing3d-v1-K-001's retry built a full game over
    # five phases, and its archive was the two files the first attempt left
    # when the network dropped. Copied to a sibling first, so a failed copy
    # never leaves the run with no archive at all.
    archived.parent.mkdir(parents=True, exist_ok=True)
    staging = archived.with_name("workspace.cut-tmp")
    if staging.exists():
        shutil.rmtree(staging)
    shutil.copytree(live, staging, symlinks=True, ignore_dangling_symlinks=True)
    if archived.exists():
        shutil.rmtree(archived)
    staging.rename(archived)
    return True


def _grade_what_was_left(
    session: Session,
    run_id: str,
    reason: str,
    live: dict[int, dict[str, Any]] | None = None,
) -> None:
    """Grade a run that was cut short on the work it had done (best-effort).

    The verdict stays the cut — the run is ``failed`` with its reason — and the
    grade sits beside it, so a run stopped at phase 4 of 5 shows what phases 1
    to 3 achieved instead of nothing at all.
    """
    try:
        if not _archive_cut_workspace(run_id):
            return
        session.add(
            RunEvent(
                run_id=run_id,
                level="info",
                message=f"Run cut ({reason}): grading the work it left.",
            )
        )
        session.commit()
    except Exception as exc:  # grading a cut run must never fail the run
        session.rollback()
        session.add(
            RunEvent(
                run_id=run_id,
                level="warning",
                message=f"Could not archive the cut run's workspace: {exc!r}",
            )
        )
        session.commit()
        return
    _run_objective_validation(session, run_id)
    _run_step_validation(session, run_id, live)


def _index_artifacts(session: Session, run_id: str) -> None:
    """Best-effort artifact indexing so the UI can read metadata.json et al."""
    from harness_lab_app.artifact_service import ArtifactService

    try:
        ArtifactService(session).index_run(run_id)
    except Exception as exc:  # indexing must never fail the run
        session.add(
            RunEvent(
                run_id=run_id,
                level="error",
                message=f"Artifact indexing failed: {exc!r}",
            )
        )
        session.commit()


def _check_harness_provenance(session: Session, run_id: str) -> None:
    """Warn when metadata.json names a different harness than the run config.

    The config is what the operator asked for; metadata.json is what the runner
    actually executed. They diverged silently once — a runs.yaml cell out-voted
    the ``--harness`` flag — and the corpus carried runs filed under a CLI that
    never touched them, which is the one error a comparison cannot recover
    from, since every arm looks well-formed. Recording the mismatch on the run
    makes it visible where it matters instead of only to whoever opens the
    JSON. Best-effort: a missing or unreadable file says nothing.
    """
    try:
        run_service = RunService(session)
        run = run_service.get_run(run_id)
        config = run_service.get_run_config(run.run_config_id)
        path = get_settings().data_runs_dir / run_id / "metadata.json"
        executed = str(json.loads(path.read_text(encoding="utf-8")).get("harness", ""))
        if not executed or not config.harness or executed == config.harness:
            return
        session.add(
            RunEvent(
                run_id=run_id,
                level="error",
                message=(
                    f"Harness provenance mismatch: configured "
                    f"'{config.harness}', executed '{executed}'. Do not pool "
                    "this run with either harness until it is resolved."
                ),
            )
        )
        session.commit()
    except Exception:  # a provenance check must never fail the run
        return


def _close_experiment_for_run(session: Session, run_id: str) -> None:
    """Complete the run's experiment once every one of its runs has stopped.

    Nothing used to close an experiment: `ExperimentStatus.complete` was in the
    enum and assigned nowhere, so `running` outlived the last run by however
    long nobody looked. Completion also queues the reading, which was manual —
    and therefore, in practice, often never done.

    Best-effort: a run's own outcome never depends on this.
    """
    from harness_lab_app.experiment_service import ExperimentService

    try:
        run = RunService(session).get_run(run_id)
        experiment_id = str(run.experiment_id or "")
        if not experiment_id:
            return
        if ExperimentService(session).try_complete(experiment_id) is None:
            return  # not this run's doing, or already closed
        session.add(
            RunEvent(
                run_id=run_id,
                message=f"Experiment {experiment_id} complete: every run has stopped",
            )
        )
        session.commit()
        # Only when there is something to call: without a transport the audit
        # would queue, fail and record an error that says nothing about the
        # experiment.
        if llm_transport.available_transport() != "none":
            from harness_lab_app.celery_app import enqueue_experiment_audit

            enqueue_experiment_audit(experiment_id, None)
    except Exception as exc:  # closing an experiment must never fail a run
        with contextlib.suppress(Exception):
            session.add(
                RunEvent(
                    run_id=run_id,
                    level="error",
                    message=f"Could not close the experiment: {exc!r}",
                )
            )
            session.commit()


def _index_attribution(session: Session, run_id: str) -> None:
    """Best-effort structured harness attribution from the run's logs."""
    from harness_lab_app.attribution_service import AttributionService

    try:
        AttributionService(session).index_run(run_id)
    except Exception as exc:  # attribution must never fail the run
        session.add(
            RunEvent(
                run_id=run_id,
                level="error",
                message=f"Attribution indexing failed: {exc!r}",
            )
        )
        session.commit()


def _autoscore_run(
    session: Session,
    run_id: str,
    *,
    gateway: Callable[[str, str, str], str] | None = None,
) -> None:
    """Score a parked run automatically when its case gives a scale to use.

    Two scales exist, and which one applies is a property of the case:

    - **An objective verdict.** SWE-bench's official score is binary and fully
      automatic: resolved iff all FAIL_TO_PASS pass and no PASS_TO_PASS
      regresses — exactly what objective validation already computed. Where
      that verdict is conclusive it *is* the score (resolved → 10, else 0), and
      no model opinion is invited on top of a fact.
    - **A written rubric.** Every other case type carries the rubric its author
      wrote (``case.scoring_rubric``), and the audit LLM grades the run against
      it. Parking these in ``awaiting_manual_score`` was the lab's largest
      blind spot: an experiment can only compare what has been scored, and a
      smoke check that asks "does it start" cannot move once both arms start.
      A judged rubric score is an opinion and is recorded as one — provenance
      ``llm_judge`` — but an opinion on the record beats a blank a human never
      gets around to filling in, and a human can still overwrite it.

    Best-effort throughout: any trouble leaves the run awaiting a manual score
    and never fails it. ``gateway`` is injectable for tests.
    """
    from harness_lab_app.models import Validation

    try:
        run_service = RunService(session)
        run = run_service.get_run(run_id)
        validation = session.exec(
            select(Validation).where(Validation.run_id == run_id)
        ).first()
        previous_source = ((validation.subjective if validation else None) or {}).get(
            "score_source"
        )
        # A run waiting for its score is scored. A run already scored by the
        # judge or by an objective verdict is scored *again* when validation is
        # re-run: the checks are its evidence, so a corrected check must reach
        # the score (four tetris-v2 runs sat at 2/10 with 12/12 checks passed
        # because the judge never looked twice). A human's score is never
        # overwritten — that is a different kind of judgement.
        rescorable = run.state == RunState.completed and previous_source in (
            "llm_judge",
            "objective",
        )
        if run.state != RunState.awaiting_manual_score and not rescorable:
            return
        config = run_service.get_run_config(run.run_config_id)
        case = CaseService(session).get_case(config.case_id)
        objective = (validation.objective if validation else None) or {}
        passed = objective.get("passed")
        summary = objective.get("summary", "")
        # The judge gets the checks, not the headline: "0/1 checks passed" reads
        # the same whether the smoke command timed out or an assertion returned
        # the wrong number, and those are different facts about the agent.
        evidence = describe_objective_for_judge(objective)

        if case.type in (CaseType.swe_bench_instance, CaseType.swe_pro_instance):
            if passed is not None:
                label = (
                    "SWE-bench Pro"
                    if case.type == CaseType.swe_pro_instance
                    else "SWE-bench"
                )
                score = 10 if passed else 0
                notes = f"auto-scored ({label} objective): {summary}".strip()
                _record_autoscore(
                    session, run_service, run_id, score, notes, source="objective"
                )
                return
            # No conclusive objective verdict.
            if case.type == CaseType.swe_bench_instance:
                return  # bare SWE-bench without a verdict → manual fallback
            _llm_judge_swe_pro(session, run_service, run_id, evidence, gateway)
            return

        _llm_judge_rubric(
            session,
            run_service,
            run_id,
            case,
            evidence,
            gateway,
            failed=failed_commands(objective),
        )
    except Exception as exc:  # auto-scoring must never fail the run
        session.add(
            RunEvent(
                run_id=run_id,
                level="error",
                message=f"Auto-score failed (score manually): {exc!r}",
            )
        )
        session.commit()


def _record_autoscore(
    session: Session,
    run_service: RunService,
    run_id: str,
    score: int,
    notes: str,
    *,
    source: str,
) -> None:
    """Apply an automatic score (objective or LLM judge) and complete the run."""
    from harness_lab_app.validation_service import ValidationService

    ValidationService(session).apply_subjective(
        run_id, score, 0, {}, notes, score_source=source
    )
    run_service.score_run(run_id, score, 0, notes)
    session.add(RunEvent(run_id=run_id, message=f"Auto-scored {score}/10 ({source})"))
    session.commit()


def _llm_judge_swe_pro(
    session: Session,
    run_service: RunService,
    run_id: str,
    objective_summary: str,
    gateway: Callable[[str, str, str], str] | None,
) -> None:
    """Grade a SWE-bench Pro run's diff with the audit LLM when tests can't."""
    from harness_lab_app.harness_lifecycle import judge

    run_dir = get_settings().data_runs_dir / run_id
    problem = _read_run_text(run_dir / "prompt.md")
    diff = _read_run_text(run_dir / "diff.patch")
    report = _read_run_text(run_dir / "report.md")
    if not diff and not problem:
        return  # nothing to grade → manual fallback
    # The sentinel "No objective validation defined" is noise, not a test summary.
    test_summary = objective_summary if "F2P" in objective_summary else ""
    gateway = gateway or _worker_gateway(run_id)
    model = os.environ.get("AUDITOR_MODEL") or llm_transport.default_audit_model()
    result = judge.judge_functional_score(
        problem_statement=problem,
        diff=diff,
        objective_summary=test_summary,
        report=report,
        gateway=gateway,
        model=model,
    )
    rationale = result["rationale"]
    notes = f"LLM-judged ({model}): {rationale}".strip()
    _record_autoscore(
        session, run_service, run_id, result["score"], notes, source="llm_judge"
    )


def _rubric_text(case: Case) -> str:
    """The case's rubric, whether it is stored inline or as a repo path.

    ``scoring_rubric`` holds a path for benchmark cases synced from disk
    (``benchmarks/tetris-v2/scoring.md``) and inline markdown for cases created in
    the UI. Both are legitimate; the judge needs the text either way.
    """
    raw = (case.scoring_rubric or "").strip()
    if not raw or "\n" in raw:
        return raw
    candidate = Path(raw)
    if not candidate.is_absolute():
        candidate = get_settings().repo_root / candidate
    try:
        return candidate.read_text(encoding="utf-8")
    except OSError:
        # A path that no longer resolves is not a rubric; better to skip
        # auto-scoring than to grade against a filename.
        return ""


def _llm_judge_rubric(
    session: Session,
    run_service: RunService,
    run_id: str,
    case: Case,
    objective_summary: str,
    gateway: Callable[[str, str, str], str] | None,
    *,
    failed: list[str],
) -> None:
    """Grade a run against its case's written rubric with the audit LLM."""
    from harness_lab_app.harness_lifecycle import judge

    rubric = _rubric_text(case)
    if not rubric:
        # Recorded, not silent. Both talos cases carried an empty rubric, so
        # all four of their runs parked in `awaiting_manual_score` with no
        # trace of why — which read as a scoring backlog when it was a case
        # defect. `case_service` now refuses to create such a case; this is
        # the backstop for the ones already in the database.
        session.add(
            RunEvent(
                run_id=run_id,
                level="error",
                message=(
                    f"Not auto-scored: case {case.case_id} has no scoring "
                    "rubric, so there is no scale to grade against. Score it "
                    "manually, or give the case a rubric and re-validate."
                ),
            )
        )
        session.commit()
        return
    run_dir = get_settings().data_runs_dir / run_id
    task = _read_run_text(run_dir / "prompt.md") or case.description
    diff = _read_run_text(run_dir / "diff.patch")
    report = _read_run_text(run_dir / "report.md")
    if not diff and not report:
        return  # nothing to grade → manual fallback
    gateway = gateway or _worker_gateway(run_id)
    model = os.environ.get("AUDITOR_MODEL") or llm_transport.default_audit_model()
    result = judge.judge_rubric_score(
        task=task,
        rubric=rubric,
        diff=diff,
        objective_summary=objective_summary,
        report=report,
        files_modified=_files_modified_for_judge(run_dir, run_id),
        failed_commands=failed,
        gateway=gateway,
        model=model,
    )
    notes = f"LLM-judged against {case.case_id} rubric ({model}): {result['rationale']}"
    _record_autoscore(
        session, run_service, run_id, result["score"], notes.strip(), source="llm_judge"
    )


def _files_modified_for_judge(run_dir: Path, run_id: str) -> list[str]:
    """The paths the run's tool log says the agent wrote, workspace-relative.

    A second witness beside the diff: the two talos arms each created a test
    file the diff did not show, and the judge concluded from the diff alone
    that no test had been added. Relative so no local filesystem path reaches
    the model. Best-effort — a run without ``usage.json`` has no list.
    """
    try:
        usage = json.loads((run_dir / "usage.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    marker = f"/workspace/{run_id}/"
    out: list[str] = []
    for raw in usage.get("files_modified") or []:
        path = str(raw)
        if marker in path:
            path = path.split(marker, 1)[1]
        if path and path not in out:
            out.append(path)
    return out


def _read_run_text(path: Path) -> str:
    """Read a run artifact, or '' if it is missing/unreadable (best-effort)."""
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def _worker_gateway(run_id: str = "") -> Callable[[str, str, str], str]:
    """An in-process LLM caller for the worker.

    Thin adapter over :mod:`harness_lab_app.llm_transport`: the judges take an
    injectable ``(model, system, user) -> str`` callable so they stay testable
    without a network call. Raising on a missing transport or a bad response is
    the contract — the best-effort caller catches it and falls back to manual
    scoring, because an ungraded run is not a run that scored zero.

    ``run_id`` only travels to Langfuse as trace metadata: a judgement is the
    one score nobody can re-derive from the artifacts, so being able to open
    the prompt that produced it is worth the label.
    """

    def _call(model: str, system: str, user: str) -> str:
        return llm_transport.chat(
            model,
            system,
            user,
            timeout=120,
            temperature=0.2,
            trace_kind="judge",
            trace_metadata={"run_id": run_id} if run_id else None,
        )

    return _call


def _export_langfuse_traces(session: Session, run_id: str) -> None:
    """Best-effort Langfuse export once a run reaches a terminal state.

    A no-op unless LANGFUSE_ENABLED and LANGFUSE_AUTO_EXPORT are both on. The
    exporter reads `data/runs/<id>/`, so re-running it later (or after a
    re-validation) rebuilds the same traces under the same ids.
    """
    from harness_lab_app.observability_service import export_run_traces

    try:
        export_run_traces(session, run_id)
    except Exception as exc:  # observability must never fail the run
        session.add(
            RunEvent(
                run_id=run_id,
                level="warn",
                message=f"Langfuse export failed: {exc!r}",
            )
        )
        session.commit()


def _finalize_adhoc_run(session: Session, run_id: str) -> None:
    """Clean patch, metrics and trimmed files for an ad hoc run (ADR-0095).

    After every other post-run step, because validation and the cost capture
    read the archived workspace this deletes. Best-effort: a missing patch is
    rebuilt on the next read while the archive still exists.
    """
    if not is_adhoc_id(run_id):
        return
    from harness_lab_app.adhoc_service import AdhocService

    try:
        AdhocService(session).finalize_run(run_id)
        # Which skills the agent opened: indexed from steps/, which the run
        # keeps until the operator decides.
        _index_attribution(session, run_id)
    except Exception as exc:  # never fail a run over its cleanup
        session.rollback()
        session.add(
            RunEvent(
                run_id=run_id,
                level="error",
                message=f"Ad hoc finalization failed: {exc!r}",
            )
        )
        session.commit()


def _record_scores(session: Session, run_id: str) -> None:
    """Score the run against the registry, right after validation.

    Scoring used to be on demand, which made the registry effectively
    write-only: nothing aggregates a metric no run has recorded, so every
    dashboard and comparison silently fell back to the older `Validation`
    fields. Running it here is what makes the score corpus exist at all.

    Best-effort, like validation and the trace export around it: a missing
    score is a gap in a chart, never a reason to fail a run that worked.
    """
    from harness_lab_app.score_service import ScoreService

    try:
        scores = ScoreService(session).evaluate_run(run_id)
        session.add(
            RunEvent(
                run_id=run_id,
                level="info",
                message=f"Recorded {len(scores)} score(s) against the registry.",
            )
        )
        session.commit()
    except Exception as exc:  # scoring must never fail the run
        session.add(
            RunEvent(
                run_id=run_id,
                level="error",
                message=f"Scoring could not run: {exc!r}",
            )
        )
        session.commit()


def _run_objective_validation(session: Session, run_id: str) -> None:
    """Best-effort objective validation after a successful run."""
    from harness_lab_app.validation_service import ValidationService

    try:
        ValidationService(session).validate_run(run_id)
    except Exception as exc:  # validation must never fail the run
        session.add(
            RunEvent(
                run_id=run_id,
                level="error",
                message=f"Objective validation could not run: {exc!r}",
            )
        )
        session.commit()


def _run_step_validation(
    session: Session, run_id: str, live: dict[int, dict[str, Any]] | None = None
) -> None:
    """Grade every step's snapshot with the case's checks (ADR-0076).

    After the final validation, which installed the graders' dependencies the
    per-step pass reuses, and before scoring, which reads the trajectory. A step
    graded while the run went on (``live``) keeps that grade (ADR-0123).
    Best-effort like every post-run step: a run with no reward curve is a run
    with a gap in a chart, never a failed run.
    """
    from harness_lab_app.validation_service import ValidationService

    try:
        ValidationService(session).validate_steps(run_id, live)
    except Exception as exc:  # the step reward must never fail the run
        session.rollback()
        session.add(
            RunEvent(
                run_id=run_id,
                level="warning",
                message=f"Per-step reward could not be computed: {exc!r}",
            )
        )
        session.commit()


@celery_app.task(name="harness_lab_app.tasks.execute_run", acks_late=True, bind=True)
def execute_run(self: Any, run_id: str) -> None:
    init_db()
    lane = str((self.request.delivery_info or {}).get("routing_key") or RUN_QUEUE)
    leases: TreeLeases
    try:
        leases = redis_leases(get_settings().redis_url)
    except Exception as exc:
        # Fail closed (ADR-0082): a store that cannot even be built is an
        # outage, and the run waits `pending` like it would for a Redis that
        # does not answer, rather than running with no lease at all.
        leases = _UnavailableLeases(exc)
    _execute_run_body(run_id, get_executor(), lane=lane, leases=leases)


class _UnavailableLeases:
    """A lease store that could not be built: every call is the outage."""

    def __init__(self, cause: Exception) -> None:
        self._cause = cause

    def try_acquire(self, run_id: str, exclusive: bool) -> str | None:  # noqa: ARG002
        raise ConnectionError(f"lease store unavailable: {self._cause!r}")

    def refresh(
        self,
        run_id: str,  # noqa: ARG002
        exclusive: bool,  # noqa: ARG002
        seconds: int = LEASE_SECONDS,  # noqa: ARG002
    ) -> bool:
        raise ConnectionError(f"lease store unavailable: {self._cause!r}")

    def reclaim(self, run_id: str, exclusive: bool) -> bool:  # noqa: ARG002
        raise ConnectionError(f"lease store unavailable: {self._cause!r}")

    def release(self, run_id: str, exclusive: bool) -> None:  # noqa: ARG002
        return None


def _wait_for_shared_tree(
    session: Session, run_id: str, leases: TreeLeases, exclusive: bool
) -> bool:
    """Hold the run until it may use the lab's shared tree (ADR-0082).

    The run stays ``pending`` while it waits, so it reads as queued and can be
    cancelled. False when it was cancelled meanwhile. A lease store that fails
    is waited out the same way: running without the lease is exactly what lets
    an ablation rewrite the catalog under a model comparison on the other lane,
    and a measurement that may be corrupt is worse than one that starts late.
    """
    announced = False
    store_down = False
    seen = (_wall_clock(), _monotonic())
    while True:
        try:
            holder = leases.try_acquire(run_id, exclusive)
        except Exception as exc:
            if not store_down:
                session.add(
                    RunEvent(
                        run_id=run_id,
                        level="warning",
                        message="Shared-tree lease store unavailable, so the run "
                        f"waits until it answers: {exc!r}",
                    )
                )
                session.commit()
                store_down = True
            holder = ""
        else:
            store_down = False
        if holder is None:
            return True
        if holder and not announced:
            what = (
                "This run changes the skill catalog, so it waits for"
                if exclusive
                else "A run that changes the skill catalog is using or waiting for"
            )
            session.add(
                RunEvent(
                    run_id=run_id,
                    message=f"{what} the lab's shared tree ({holder}); "
                    "it starts when that is free.",
                )
            )
            session.commit()
            announced = True
        time.sleep(SHARED_TREE_POLL_SECONDS)
        last, seen = seen, (_wall_clock(), _monotonic())
        if (seen[0] - last[0]) - (seen[1] - last[1]) >= HOST_SLEEP_SECONDS:
            # The host slept, so the holder's lease lapsed with nobody at
            # fault. It takes it back at its next refresh: let it go first.
            time.sleep(REFRESH_SECONDS + SHARED_TREE_POLL_SECONDS)
        session.expire_all()
        run = session.exec(select(Run).where(Run.run_id == run_id)).first()
        if run is None or run.state != RunState.pending:
            return False


def _lease_seconds(paused: threading.Event | None) -> int:
    held = paused is not None and paused.is_set()
    return PAUSED_LEASE_SECONDS if held else LEASE_SECONDS


def _keep_lease(
    leases: TreeLeases,
    run_id: str,
    exclusive: bool,
    stop: threading.Event,
    lost: threading.Event,
    paused: threading.Event | None = None,
) -> None:
    """Refresh the run's lease until it ends; a killed worker's lease lapses.

    A lease that lapsed is first asked back: the host may have slept, and if no
    other run was granted the tree meanwhile it is as this run left it.

    Sets ``lost`` when the lease can no longer be vouched for: the store says
    it is gone, or no refresh has succeeded for a lease period less one refresh
    period. Redis expires the lease a full period after the last refresh it
    saw, so giving it up one refresh early stops the run before another can
    take the tree. One missed refresh is tolerated, so a blip does not kill a
    run. The supervision loop stops a run whose lease is lost.
    """
    last_ok = time.monotonic()
    while not stop.wait(REFRESH_SECONDS):
        try:
            held = leases.refresh(
                run_id, exclusive, seconds=_lease_seconds(paused)
            ) or leases.reclaim(run_id, exclusive)
        except Exception:
            if time.monotonic() - last_ok < LEASE_SECONDS - REFRESH_SECONDS:
                continue
            held = False
        if not held:
            lost.set()
            return
        last_ok = time.monotonic()


@celery_app.task(name="harness_lab_app.tasks.judge_adhoc_run", acks_late=True)
def judge_adhoc_run(run_id: str) -> None:
    """Grade an ad hoc run with the LLM judge against the generic rubric."""
    init_db()
    with Session(engine) as session:
        _autoscore_run(session, run_id)


@celery_app.task(name="harness_lab_app.tasks.validate_run", acks_late=True)
def validate_run(run_id: str) -> None:
    """Objective validation on demand (runs in the worker, which has docker)."""
    init_db()
    with Session(engine) as session:
        _run_objective_validation(session, run_id)
        # Re-validate also completes SWE-bench runs that were parked awaiting a
        # manual score before auto-scoring existed (or whose validation ran late).
        _autoscore_run(session, run_id)
        # The per-step reward re-grades the snapshots too, so a re-validate
        # after a grader fix refreshes the curve along with the verdict.
        _run_step_validation(session, run_id)
        # Scores come after validation because they read its verdict, cost and
        # effort; re-scoring overwrites in place, so a re-validate refreshes
        # them rather than accumulating contradictions.
        _record_scores(session, run_id)
        # A re-validate is often what finally scores the run an experiment was
        # waiting on, so this is the second place an experiment can close.
        _close_experiment_for_run(session, run_id)
        # Re-export so the validation verdict and the new score reach the trace
        # too; deterministic ids mean this updates rather than duplicates.
        _export_langfuse_traces(session, run_id)


@celery_app.task(name="harness_lab_app.tasks.gate_check_target", acks_late=True)
def gate_check_target(gate_check_id: str) -> None:
    """Run a repository's own gate at its pinned commit, with no agent.

    The control measurement of an audit (ADR-0042): it separates "the agent
    failed" from "this repository does not build in the runner image", which
    are indistinguishable in a failed run and mean opposite things.

    Stops at the first failing command on purpose — a test suite run in a
    workspace whose setup failed measures the setup.
    """
    from harness_lab_app.gate_check_service import build_gate_check_spec, summarize
    from harness_lab_app.models import GateCheck

    init_db()
    with Session(engine) as session:
        row = session.exec(
            select(GateCheck).where(GateCheck.gate_check_id == gate_check_id)
        ).first()
        if row is None:
            return
        try:
            target = TargetService(session).get_target(row.target_id)
            spec = build_gate_check_spec(target)
        except Exception as exc:
            row.status = "failed"
            row.error = str(exc)
            row.updated_at = utc_now()
            session.add(row)
            session.commit()
            return

        results = _run_spec_commands(get_executor(), gate_check_id, spec["commands"])
        verdict = summarize(results)
        row.status = "done"
        row.passed = verdict["passed"]
        row.failed_phase = verdict["failed_phase"]
        row.checks_json = verdict["checks"]
        row.updated_at = utc_now()
        session.add(row)
        session.commit()


def _run_spec_commands(
    executor: RunExecutor,
    prefix: str,
    commands: list[dict[str, Any]],
    *,
    stop_on_failed_check: bool = True,
) -> list[dict[str, Any]]:
    """Run a provision/setup/validate spec, stopping at the first failure.

    Shared by the gate check and the case dry run: both ask "what does this
    repository do with no agent involved?", and a check run in a workspace
    whose setup failed measures the setup — so provisioning and setup always
    stop the sequence.

    The two differ on a failed *check*. The gate check stops, because after one
    red gate the rest is not interesting. A dry run keeps going, because its
    question is whether **any** of the case's checks can fail on the clean
    tree, and stopping at the first answer would leave the others unasked.
    """
    results: list[dict[str, Any]] = []
    for index, command in enumerate(commands):
        try:
            # Untrusted repository code with no agent and no model: the
            # hardened lane, so no lab secrets and no network past provisioning.
            handle = executor.start(
                f"{prefix}-{index}",
                command["argv"],
                hardened=True,
                phase=command["phase"],
            )
            output = "\n".join(message for _level, message in handle.iter_lines())
            exit_code = handle.wait()
        except Exception as exc:  # an executor failure is a result, not a crash
            results.append(
                {
                    "phase": command["phase"],
                    "command": command["label"],
                    "exit_code": -1,
                    "output": f"executor error: {exc!r}",
                }
            )
            break
        results.append(
            {
                "phase": command["phase"],
                "command": command["label"],
                "exit_code": exit_code,
                "output": output,
            }
        )
        if exit_code != 0 and (stop_on_failed_check or command["phase"] != "validate"):
            break
    return results


def _dry_run_case_body(
    session: Session, case_id: str, executor: RunExecutor
) -> dict[str, Any]:
    """Run a case's own checks against its target's clean, pinned tree.

    The empirical half of case formation: a check that passes here passed
    before the agent started, so its green says nothing about the agent. Two
    talos cases were exactly that, and both reported numbers about themselves.

    Stored on the case rather than in a table of its own — there is no Alembic
    here, and a verdict about a case belongs to that case.
    """
    from harness_lab_app.gate_check_service import (
        GateCheckError,
        build_case_dry_run_spec,
        dry_run_verdict,
        workspace_for,
    )

    case = CaseService(session).get_case(case_id)
    target_id = (case.origin_target_id or case.subject_repo or "").strip()
    record: dict[str, Any] = {
        "at": utc_now().isoformat(),
        "case_id": case_id,
        "target_id": target_id,
    }
    try:
        if not target_id:
            raise GateCheckError(
                "This case names no repository, so there is no clean tree to "
                "run its checks against."
            )
        target = TargetService(session).get_target(target_id)
        spec = build_case_dry_run_spec(
            case, target, f"{workspace_for(target_id)}-dry-{case_id}"
        )
    except Exception as exc:
        record.update(verdict="inconclusive", error=str(exc), checks=[])
        _store_dry_run(session, case_id, record)
        return record

    results = _run_spec_commands(
        executor, f"dry-{case_id}", spec["commands"], stop_on_failed_check=False
    )
    record.update(commit=spec["commit"], **dry_run_verdict(results))
    _store_dry_run(session, case_id, record)
    return record


def _store_dry_run(session: Session, case_id: str, record: dict[str, Any]) -> None:
    """Persist a dry-run verdict on the case, as JSON in `metadata_json`."""
    case = CaseService(session).get_case(case_id)
    metadata = dict(case.metadata_json or {})
    metadata["dry_run"] = json.dumps(record, default=str)
    case.metadata_json = metadata
    case.updated_at = utc_now()
    session.add(case)
    session.commit()


@celery_app.task(name="harness_lab_app.tasks.dry_run_case", acks_late=True)
def dry_run_case(case_id: str) -> None:
    """Run one case's checks against the clean tree (worker-side: needs docker)."""
    init_db()
    with Session(engine) as session:
        _dry_run_case_body(session, case_id, get_executor())


@celery_app.task(name="harness_lab_app.tasks.audit_run", acks_late=True)
def audit_run(run_id: str, auditor_model: str | None = None) -> None:
    """Run the qualitative LLM audit for a run (worker-side).

    The audit is an LLM HTTP call to the gateway (no container). We shell out to
    the existing scripts/bench_audit.py so the CLI stays the single source of
    truth, with build_run_environment() so localhost gateway URLs are rewritten
    to the docker host alias (the worker is a container). The result (audit.md)
    is read back and stored on the Audit row for the frontend to poll.
    """
    init_db()
    settings = get_settings()
    with Session(engine) as session:
        service = AuditService(session)
        service.mark_running(run_id, auditor_model or "")

    python = settings.runner_python or "python"
    command = [python, "scripts/bench_audit.py", "--run", run_id]
    if auditor_model:
        command += ["--auditor-model", auditor_model]
    env = {**os.environ, **build_run_environment()}
    # Not a runner container: the marker only belongs to the agent lane.
    env.pop("HARNESS_LAB_IN_RUNNER", None)

    try:
        result = subprocess.run(
            command,
            cwd=str(settings.repo_root),
            env=env,
            capture_output=True,
            text=True,
            timeout=_AUDIT_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        with Session(engine) as session:
            AuditService(session).store_error(
                run_id, f"Audit timed out after {_AUDIT_TIMEOUT_SECONDS}s"
            )
        return

    with Session(engine) as session:
        service = AuditService(session)
        if result.returncode == 0:
            markdown = service.read_audit_markdown(run_id)
            if markdown:
                service.store_result(
                    run_id,
                    markdown,
                    findings=service.read_audit_findings(run_id),
                    governance=service.read_audit_governance(run_id),
                )
            else:
                service.store_error(run_id, "Audit finished but wrote no audit.md")
        else:
            tail = (result.stderr or result.stdout or "").strip()[-1500:]
            service.store_error(run_id, tail or "Audit failed (no output)")


def _audit_experiment_body(
    session: Session,
    experiment_id: str,
    auditor_model: str | None = None,
    gateway: Callable[[str, str, str], str] | None = None,
    sleep: Callable[[float], None] | None = None,
) -> None:
    """Read a finished experiment back as prose; store text and evidence.

    Separated from the Celery task so a test can inject the gateway (and the
    retry's sleep). Failure is recorded on the row, never raised: an experiment
    without a reading is still an experiment, and the page falls back to the
    cards.
    """
    from harness_lab_app.experiment_audit_service import (
        EXPERIMENT_AUDIT_SYSTEM_PROMPT,
        ExperimentAuditService,
        build_evidence,
        call_with_retry,
        render_audit_prompt,
    )

    service = ExperimentAuditService(session)
    model = (
        auditor_model
        or os.environ.get("AUDITOR_MODEL")
        or (llm_transport.default_audit_model())
    )
    service.mark_running(experiment_id, model)
    try:
        evidence = build_evidence(session, experiment_id)
        call = gateway or (
            lambda m, sys_, user: llm_transport.chat(
                m,
                sys_,
                user,
                timeout=_AUDIT_TIMEOUT_SECONDS,
                temperature=0.2,
                trace_kind="experiment_audit",
                trace_metadata={"experiment_id": experiment_id},
            )
        )
        prompt = render_audit_prompt(evidence)
        # Retried, because a transport error is a fact about the network and
        # not about the experiment. The `audit-talos` reading died on one and
        # was never asked again.
        attempt = lambda: call(  # noqa: E731 - one expression, named for retry
            model, EXPERIMENT_AUDIT_SYSTEM_PROMPT, prompt
        )
        markdown = (
            call_with_retry(attempt, sleep=sleep)
            if sleep is not None
            else call_with_retry(attempt)
        ).strip()
        if not markdown:
            raise RuntimeError("the auditor returned an empty reading")
        service.store_result(experiment_id, markdown, evidence, model)
    except Exception as exc:  # the reading is optional; the record says why
        service.store_error(experiment_id, f"{type(exc).__name__}: {exc}")


@celery_app.task(name="harness_lab_app.tasks.audit_experiment", acks_late=True)
def audit_experiment(experiment_id: str, auditor_model: str | None = None) -> None:
    """The LLM reading of a finished experiment (worker-side, one gateway call)."""
    init_db()
    with Session(engine) as session:
        _audit_experiment_body(session, experiment_id, auditor_model)


def _audit_comparison_body(
    session: Session,
    run_ids: list[str],
    auditor_model: str | None = None,
    gateway: Callable[[str, str, str], str] | None = None,
    sleep: Callable[[float], None] | None = None,
) -> None:
    """Read an ad-hoc comparison back as prose; store text and evidence.

    Separated from the Celery task so a test can inject the gateway (and the
    retry's sleep). Failure is recorded on the row, never raised: a comparison
    without a reading is still a comparison, and the page falls back to the
    table.
    """
    from harness_lab_app.compare_audit_service import (
        COMPARE_AUDIT_SYSTEM_PROMPT,
        CompareAuditService,
        build_evidence,
        comparison_key,
        render_audit_prompt,
    )
    from harness_lab_app.experiment_audit_service import call_with_retry

    service = CompareAuditService(session)
    key = comparison_key(run_ids)
    model = (
        auditor_model
        or os.environ.get("AUDITOR_MODEL")
        or (llm_transport.default_audit_model())
    )
    service.mark_running(key, run_ids, model)
    try:
        evidence = build_evidence(session, run_ids)
        call = gateway or (
            lambda m, sys_, user: llm_transport.chat(
                m,
                sys_,
                user,
                timeout=_AUDIT_TIMEOUT_SECONDS,
                temperature=0.2,
                trace_kind="compare_audit",
                trace_metadata={"comparison_key": key},
            )
        )
        prompt = render_audit_prompt(evidence)
        attempt = lambda: call(  # noqa: E731 - one expression, named for retry
            model, COMPARE_AUDIT_SYSTEM_PROMPT, prompt
        )
        markdown = (
            call_with_retry(attempt, sleep=sleep)
            if sleep is not None
            else call_with_retry(attempt)
        ).strip()
        if not markdown:
            raise RuntimeError("the auditor returned an empty reading")
        service.store_result(key, run_ids, markdown, evidence, model)
    except Exception as exc:  # the reading is optional; the record says why
        service.store_error(key, run_ids, f"{type(exc).__name__}: {exc}")


@celery_app.task(name="harness_lab_app.tasks.audit_comparison", acks_late=True)
def audit_comparison(run_ids: list[str], auditor_model: str | None = None) -> None:
    """The LLM reading of a hand-picked run comparison (worker-side, one call)."""
    init_db()
    with Session(engine) as session:
        _audit_comparison_body(session, run_ids, auditor_model)


def _audit_repository_body(
    session: Session,
    target_id: str,
    auditor_model: str | None = None,
    gateway: Callable[[str, str, str], str] | None = None,
    health: dict[str, Any] | None = None,
) -> None:
    """Read a pinned repository's harness and store the auditor's reading.

    Two model passes with the lab's facts between them (ADR-0058): the first
    maps every harness component to what it claims; the lab annotates which
    are evaluable here and which counterparts exist; the second theorises
    cases from that map, and the lab derives the experiment arms.

    Separated from the Celery task so a test can inject the gateway and the
    health verdict. Failure is recorded on the row, never raised: a
    repository without a reading is still a repository, and the wizard says
    the audit failed instead of hanging on "running".
    """
    from harness_lab_app.audit_contract import (
        annotate_cases,
        annotate_map,
        parse_case_proposals,
        parse_component_map,
    )
    from harness_lab_app.repository_audit_service import (
        CASE_PROPOSALS_PROMPT,
        COMPONENT_MAP_PROMPT,
        RepositoryAuditService,
        apply_case_plan,
        evidence_chars,
        gather_evidence,
        plan_cases,
        render_audit_prompt,
        render_case_prompt,
        render_markdown,
    )
    from harness_lab_app.runner_capabilities import (
        capabilities_from_dicts,
        runner_capabilities,
        service_capabilities,
    )

    service = RepositoryAuditService(session)
    model = (
        auditor_model
        or os.environ.get("AUDITOR_MODEL")
        or (llm_transport.default_audit_model())
    )
    service.mark_running(target_id, model)
    try:
        target = TargetService(session).get_target(target_id)
        health_verdict = health if health is not None else _health_at_pin(target)
        evidence = gather_evidence(target, health_at_pin=health_verdict)
        _log_audit_event(
            session,
            target_id,
            f"Evidence: {evidence_chars(evidence)} chars; suite at pin: "
            f"{evidence.get('health_at_pin', {}).get('status', 'unmeasured')}",
        )

        # What actually served each pass. The Claude CLI ignores the requested
        # temperature and answers a model name it cannot serve with its own
        # default, so the request alone is not a record of the instrument.
        served: list[llm_transport.ChatReply] = []

        def call(m: str, sys_: str, user: str, *, pass_number: int) -> str:
            if gateway is not None:
                return gateway(m, sys_, user)
            reply = llm_transport.chat_reply(
                m,
                sys_,
                user,
                timeout=_AUDIT_TIMEOUT_SECONDS,
                temperature=0.2,
                trace_kind="repository_audit",
                trace_metadata={
                    "target_id": target_id,
                    "commit": evidence["commit"],
                    "pass": pass_number,
                },
            )
            served.append(reply)
            return reply.text

        raw_map = call(
            model, COMPONENT_MAP_PROMPT, render_audit_prompt(evidence), pass_number=1
        )
        if not (raw_map or "").strip():
            raise RuntimeError("the auditor returned an empty reading")
        findings = parse_component_map(raw_map)
        raw = raw_map
        services = service_capabilities()
        evidence["services"] = services
        if "parse_error" not in findings:
            findings = annotate_map(
                findings,
                lab_skill_names=[
                    row["name"]
                    for row in evidence.get("lab_harness", {}).get("skills", [])
                ],
                services=services,
                installer_paths=list(evidence.get("installers") or {}),
            )
            raw_cases = call(
                model,
                CASE_PROPOSALS_PROMPT,
                render_case_prompt(evidence, findings),
                pass_number=2,
            )
            raw = f"{raw_map}\n\n---\n\n{raw_cases}"
            proposals = parse_case_proposals(raw_cases)
            if "parse_error" in proposals:
                findings["cases"] = []
                findings["warnings"].append(f"cases: {proposals['parse_error']}")
            else:
                proposals = annotate_cases(proposals, findings)
                findings["cases"] = proposals["cases"]
                findings["warnings"].extend(proposals.get("warnings") or [])
        # The kept cases, matched against the runner as every case is: the
        # capability match decides whether the hint can be settled, per case.
        capabilities = (
            capabilities_from_dicts(evidence.get("runtime", {}).get("capabilities"))
            or runner_capabilities()
        )
        kept = [
            {
                "title": case["title"],
                "why": case.get("observable", ""),
                "validation_hint": case.get("validation_hint", ""),
                "required_runtime_version": case.get("required_runtime_version", ""),
            }
            for case in findings.get("cases") or []
            if not case.get("dropped_reason")
        ]
        plan = plan_cases(kept, capabilities)
        evidence = apply_case_plan(evidence, plan)
        _log_case_plan(session, target_id, evidence, plan)
        recorded_model = _served_model(model, served)
        if served:
            evidence["llm"] = [reply.provenance() for reply in served]
        markdown = render_markdown(findings, evidence, model=recorded_model, raw=raw)
        service.store_result(
            target_id,
            markdown=markdown,
            findings=findings,
            evidence=evidence,
            model=recorded_model,
        )
    except Exception as exc:  # the reading is optional; the record says why
        service.store_error(target_id, f"{type(exc).__name__}: {exc}")


def _served_model(requested: str, served: list[llm_transport.ChatReply]) -> str:
    """The model to file an audit under: what answered, not what was asked.

    The requested name when nothing else is known (an injected gateway in a
    test) or when it is what answered. When the transport substituted another
    model, the record names it and keeps the request beside it, so an audit
    filed as `gpt-5.4-mini` cannot turn out to have been read by Sonnet. When
    a pass reached a model that reported nothing (a CLI too old to report
    usage, sent a name it cannot serve), that is said too: the request is the
    one model it certainly was not.
    """
    if not served:
        return requested
    effective = sorted({reply.model for reply in served if reply.model})
    if any(not reply.model for reply in served):
        effective.append("unknown")
    if effective == [requested]:
        return requested
    return f"{', '.join(effective)} (requested {requested})"


def _health_at_pin(target: TargetRepository) -> dict[str, Any]:
    """The repository's own suite at the pin, through the hardened lane.

    Never raises: an audit whose health check could not run is an audit with
    ``unmeasured`` health, which is a fact about the lab, not a reason to
    have no reading at all.
    """
    from harness_lab_app.gate_check_service import build_health_spec, health_at_pin

    try:
        spec = build_health_spec(target)
        if not spec["commands"]:
            return health_at_pin([], measured=False)
        results = _run_spec_commands(
            get_executor(), f"audit-health-{target.target_id}", spec["commands"]
        )
        return health_at_pin(results, measured=True)
    except Exception as exc:
        return {
            "status": "unmeasured",
            "reason": f"health check could not run: {type(exc).__name__}: {exc}",
            "checks": [],
        }


def _log_audit_event(session: Session, target_id: str, message: str) -> None:
    from harness_lab_app.models import RunEvent

    try:
        session.add(
            RunEvent(run_id=f"audit-{target_id}", level="info", message=message[:500])
        )
        session.commit()
    except Exception:  # observability never breaks the thing it observes
        session.rollback()


def _log_case_plan(
    session: Session, target_id: str, evidence: dict, plan: dict
) -> None:
    """Record the match as run events: what the runner had, what each case needed.

    Observability here is the same shape it is everywhere else in this repo —
    `RunEvent` rows and Langfuse traces rebuilt from artifacts, not a metrics
    layer this project does not have. Never raises: a missing log line must not
    cost the audit its reading.
    """
    from harness_lab_app.models import RunEvent

    try:
        runtime = evidence.get("runtime") or {}
        offered = ", ".join(
            f"{item.get('runtime')}{' ' + str(item.get('version')) if item.get('version') else ''}"
            for item in runtime.get("capabilities") or []
            if item.get("available")
        )
        session.add(
            RunEvent(
                run_id=f"audit-{target_id}",
                level="info",
                message=(
                    f"Runner capabilities: {offered or 'unknown'}; "
                    f"execution coverage {plan['coverage']} "
                    f"({plan['runnable']} runnable, {plan['static']} static, "
                    f"{plan['blocked']} blocked)"
                ),
            )
        )
        for case in plan.get("cases") or []:
            session.add(
                RunEvent(
                    run_id=f"audit-{target_id}",
                    level="warning" if case["status"] == "blocked" else "info",
                    message=(
                        f"Case [{case['status']}] runtime="
                        f"{case['runtime'] or 'none'} "
                        f"version={case['runtime_version'] or 'unknown'} "
                        f"required={case['required_runtime_version'] or 'any'} "
                        f"compatibility={case['compatibility']}: {case['title']}"
                    ),
                )
            )
        session.commit()
    except Exception:  # observability never breaks the thing it observes
        session.rollback()


@celery_app.task(name="harness_lab_app.tasks.audit_repository", acks_late=True)
def audit_repository(target_id: str, auditor_model: str | None = None) -> None:
    """The LLM harness audit of a pinned repository (worker-side, one call)."""
    init_db()
    with Session(engine) as session:
        _audit_repository_body(session, target_id, auditor_model)


@celery_app.task(name="harness_lab_app.tasks.improve_run", acks_late=True)
def improve_run(
    run_id: str, model: str | None = None, strictness: str | None = None
) -> None:
    """Synthesize improvement proposals from a run's audit (worker-side).

    Shells out to scripts/lab_improve.py in generate/dry-run mode (the CLI
    stays the single source of truth): reads audit.md + audit_findings.json,
    runs the LLM synthesis via the gateway, and writes
    data/runs/<id>/improvements.json (+ .md preview). Filing the GitHub issues
    stays a host-side step (`make improve RUN=<id> CREATE=1` — `gh` auth lives
    on the host, not in the worker). Progress lands in RunEvents; the frontend
    polls GET /api/runs/<id>/improvements for the artifact.
    """
    init_db()
    settings = get_settings()

    def _event(message: str, level: str = "info") -> None:
        with Session(engine) as session:
            session.add(RunEvent(run_id=run_id, level=level, message=message[:500]))
            session.commit()

    _event(f"Improvement synthesis started (model {model or 'auditor default'})")
    python = settings.runner_python or "python"
    command = [python, "scripts/lab_improve.py", "--run", run_id]
    if model:
        command += ["--model", model]
    if strictness:
        command += ["--strictness", strictness]
    env = {**os.environ, **build_run_environment()}
    # Not a runner container: the marker only belongs to the agent lane.
    env.pop("HARNESS_LAB_IN_RUNNER", None)

    try:
        result = subprocess.run(
            command,
            cwd=str(settings.repo_root),
            env=env,
            capture_output=True,
            text=True,
            timeout=_AUDIT_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        _event(
            f"Improvement synthesis timed out after {_AUDIT_TIMEOUT_SECONDS}s",
            level="error",
        )
        return

    if result.returncode == 0:
        _event("Improvement proposals ready (improvements.json)")
    else:
        tail = (result.stderr or result.stdout or "").strip()[-500:]
        _event(f"Improvement synthesis failed: {tail}", level="error")


# Which lab copy launched a sandbox. Two copies of the repo can share one docker
# host (the compose file lets the API port move), and container names do not
# say whose a sandbox is; reconcile only removes its own.
SANDBOX_INSTANCE_LABEL = "harness-lab.instance"


def _lab_instance() -> str:
    """This lab copy's identity on the docker host: its host repo path."""
    settings = get_settings()
    return settings.host_repo_root or str(settings.repo_root)


def _sandbox_container_name(run_id: str, kind: str) -> str:
    safe = "".join(c if (c.isalnum() or c in "-_.") else "-" for c in run_id)
    return f"harness-sandbox-{kind}-{safe}"


class SandboxProfile(NamedTuple):
    """What a run's case asks of its sandbox; empty strings mean "nothing"."""

    image: str = ""
    play_command: str = ""
    play_web: str = ""
    # The case's film route (ADR-0124): a file of the lab's, not of the run's.
    share_route: str = ""


def _sandbox_profile(run_id: str) -> SandboxProfile:
    """The run's case's sandbox image and how its game starts (ADR-0078, 0117).

    Read from the database by the run's config, so the same run always opens
    in the image its case names now. Empty strings mean the shared image and
    no game to launch.
    """
    with Session(engine) as session:
        service = RunService(session)
        try:
            config = service.get_run_config(service.get_run(run_id).run_config_id)
            case = CaseService(session).get_case(config.case_id)
        except ValueError:
            return SandboxProfile()
        return SandboxProfile(
            sandbox_image_for(case),
            play_command_for(case),
            play_web_for(case),
            str(share_route(config.case_id) or ""),
        )


def _launch_sandbox(
    client: Any,
    run_id: str,
    kind: str,
    profile: tuple[str, ...] = (),
) -> tuple[str, int, str]:
    """Copy the run's workspace and launch a sandbox container (worker-side).

    Returns (container_name, host_port, url). The bind mount uses the HOST path
    (docker-out-of-docker), and the port is docker-assigned then read back.

    ``profile`` is the case's ``(sandbox_image, play_command, play_web, share_route)`` as
    :func:`_sandbox_profile` resolved it; empty strings mean the shared image
    and no game. Passed in rather than read here, so this stays a Docker-only
    function that needs no database (ADR-0078).
    """
    settings = get_settings()
    image, play_command, play_web, route = SandboxProfile(*profile)
    image = image or settings.sandbox_image
    if kind == "play" and not play_command:
        raise RuntimeError(
            "This case declares no play_command, so there is no game to launch."
        )
    if kind == "web" and not play_web:
        raise RuntimeError(
            "This case declares no play_web, so there is no page to serve."
        )
    host_repo_root = settings.host_repo_root or str(settings.repo_root)
    workspace = settings.data_runs_dir / run_id / "workspace"
    if not workspace.exists():
        raise RuntimeError(f"No workspace to sandbox at {workspace}")

    sandbox_dir = settings.sandbox_dir(run_id, kind)
    if sandbox_dir.exists():
        shutil.rmtree(sandbox_dir)
    # A link in a workspace a model wrote may point at a file of the worker's.
    # The other kinds copy what it points at, as they always have. The web copy
    # is read by a page in a browser, so there a link stays a link, and the
    # server refuses one that leaves the workspace (ADR-0117).
    shutil.copytree(workspace, sandbox_dir, symlinks=kind == "web")
    if kind == "web" and route:
        # Beside the game, never instead of it: a game that cannot be filmed can
        # still be played.
        with contextlib.suppress(OSError, ShareCaptureError):
            install_share_page(sandbox_dir, play_web, Path(route))
    host_sandbox = os.path.join(
        host_repo_root, "data", "runs", run_id, f"sandbox-{kind}"
    )

    name = _sandbox_container_name(run_id, kind)
    with contextlib.suppress(Exception):
        client.containers.get(name).remove(force=True)

    port_key = _SANDBOX_PORTS[kind]
    environment = {"MODE": "desktop" if kind == "play" else kind}
    if kind == "play":
        # Launched by the entrypoint once the desktop is up (sandbox_entrypoint.sh).
        environment["PLAY_COMMAND"] = play_command
    options: dict[str, Any] = {
        "volumes": {host_sandbox: {"bind": "/work", "mode": "rw"}},
        "ports": {port_key: None},
    }
    if kind == "web":
        options = {
            "volumes": {host_sandbox: {"bind": "/work", "mode": "ro"}},
            "ports": {port_key: ("127.0.0.1", None)},
            **_WEB_SANDBOX_HARDENING,
        }
    container = client.containers.run(
        image=image,
        detach=True,
        name=name,
        environment=environment,
        labels={
            "harness-lab.sandbox": run_id,
            "harness-lab.sandbox-kind": kind,
            SANDBOX_INSTANCE_LABEL: _lab_instance(),
        },
        **options,
    )
    # The host port mapping may take a moment to appear; poll briefly.
    host_port = 0
    for _ in range(20):
        container.reload()
        mapping = (container.ports or {}).get(port_key) or []
        if mapping and mapping[0].get("HostPort"):
            host_port = int(mapping[0]["HostPort"])
            break
        time.sleep(0.25)
    if not host_port:
        raise RuntimeError("Sandbox container did not expose a host port")

    if kind == "web":
        path = "/" + quote(play_web)
    elif kind in ("desktop", "play"):
        path = "/vnc.html?autoconnect=1&resize=remote"
    else:
        path = "/"
    return name, host_port, f"http://localhost:{host_port}{path}"


@celery_app.task(name="harness_lab_app.tasks.start_sandbox", acks_late=True)
def start_sandbox(run_id: str, kind: str) -> None:
    """Launch a sandbox of any kind for a run (worker-side)."""
    init_db()
    settings = get_settings()
    if settings.execution_backend != "docker":
        with Session(engine) as session:
            SandboxService(session).mark_error(
                run_id, kind, "Sandboxes require the docker execution backend."
            )
        return
    import docker  # local import: only the worker needs the socket

    client = docker.from_env()
    with Session(engine) as session:
        service = SandboxService(session)
        try:
            profile = _sandbox_profile(run_id)
        except CaseProfileError as exc:
            service.mark_error(run_id, kind, str(exc))
            return
        image = profile.image or settings.sandbox_image
        try:
            client.images.get(image)
        except Exception:
            build = (
                "`make sandbox-build`"
                if image == settings.sandbox_image
                else "`make images-3d` (this case has its own image)"
            )
            service.mark_error(
                run_id, kind, f"Sandbox image {image} not found. Build it with {build}."
            )
            return
        try:
            name, port, url = _launch_sandbox(client, run_id, kind, profile)
            service.mark_running(run_id, kind, name, port, url)
        except Exception as exc:
            service.mark_error(run_id, kind, repr(exc)[:800])


@celery_app.task(name="harness_lab_app.tasks.stop_sandbox", acks_late=True)
def stop_sandbox(run_id: str, kind: str) -> None:
    """Stop + remove a sandbox container and its ephemeral workspace copy."""
    init_db()
    settings = get_settings()
    if settings.execution_backend == "docker":
        with contextlib.suppress(Exception):
            import docker

            client = docker.from_env()
            container = client.containers.get(_sandbox_container_name(run_id, kind))
            with contextlib.suppress(Exception):
                container.stop(timeout=5)
            container.remove(force=True)
    with contextlib.suppress(Exception):
        shutil.rmtree(settings.sandbox_dir(run_id, kind))
    with Session(engine) as session:
        SandboxService(session).mark_stopped(run_id, kind)


# A sandbox whose start was queued a moment ago has no container yet.
SANDBOX_START_GRACE = timedelta(minutes=3)


def reconcile_sandbox_rows(
    client: Any, session: Session, now: datetime | None = None
) -> dict[str, int]:
    """Match the sandbox rows to the containers docker actually has.

    A row the lab still counts as up, with no running container, is marked
    stopped: the container died or was removed outside the lab, and the row
    would otherwise show as up forever. A ``harness-sandbox-`` container that
    this lab copy launched (``SANDBOX_INSTANCE_LABEL``) and no active row
    expects is removed, since nothing in the lab would ever stop it. Another
    copy's sandboxes, and unlabelled ones from before the label, are never
    removed: they still count as up for a row of the same name. A row still
    starting within ``SANDBOX_START_GRACE`` is left alone.
    """
    now = now or datetime.now(UTC)
    instance = _lab_instance()
    containers = {
        container.name: container
        for container in client.containers.list(
            all=True, filters={"name": "harness-sandbox-"}
        )
    }

    def owner(container: Any) -> str | None:
        return (getattr(container, "labels", None) or {}).get(SANDBOX_INSTANCE_LABEL)

    up = {
        name
        for name, item in containers.items()
        if item.status == "running" and owner(item) in (instance, None)
    }
    service = SandboxService(session)
    expected: set[str] = set()
    cleared = 0
    for row in service.list_active():
        name = _sandbox_container_name(row.run_id, row.kind)
        updated = row.updated_at
        if updated.tzinfo is None:
            updated = updated.replace(tzinfo=UTC)
        if name in up or (
            row.status == "starting" and now - updated < SANDBOX_START_GRACE
        ):
            expected.add(name)
            continue
        service.mark_stopped(row.run_id, row.kind)
        with contextlib.suppress(Exception):
            shutil.rmtree(get_settings().sandbox_dir(row.run_id, row.kind))
        cleared += 1
    removed = 0
    for name, container in containers.items():
        if name in expected or owner(container) != instance:
            continue
        with contextlib.suppress(Exception):
            container.remove(force=True)
            removed += 1
    return {"cleared": cleared, "removed": removed}


@celery_app.task(name="harness_lab_app.tasks.reconcile_sandboxes", acks_late=True)
def reconcile_sandboxes() -> dict[str, int]:
    """System → Active now's check: sandbox rows against real containers."""
    init_db()
    if get_settings().execution_backend != "docker":
        return {"cleared": 0, "removed": 0}
    import docker  # local import: only the worker needs the socket

    client = docker.from_env()
    with Session(engine) as session:
        return reconcile_sandbox_rows(client, session)


@celery_app.task(name="harness_lab_app.tasks.cleanup_run_container", acks_late=True)
def cleanup_run_container(run_id: str) -> None:
    """Best-effort teardown of a deleted run's leftover container.

    The API cannot touch the docker socket (ADR-0002), so run deletion enqueues
    this task to the worker to stop/remove any container the run left behind.
    """
    settings = get_settings()
    if settings.execution_backend != "docker":
        return
    import docker  # local import: only the worker needs the socket

    client = docker.from_env()
    _stop_orphan_container(client, run_id)
    # Also tear down any validation sandboxes the run left running.
    for kind in VALID_KINDS:
        with contextlib.suppress(Exception):
            container = client.containers.get(_sandbox_container_name(run_id, kind))
            with contextlib.suppress(Exception):
                container.stop(timeout=5)
            container.remove(force=True)
        with contextlib.suppress(Exception):
            shutil.rmtree(settings.sandbox_dir(run_id, kind))


def _stop_orphan_container(client: Any, run_id: str) -> None:
    """Stop/remove a leftover run container that no task is attached to."""
    try:
        container = client.containers.get(container_name_for_run(run_id))
    except Exception:
        return
    # Stop/remove are best-effort; the container may already be gone.
    with contextlib.suppress(Exception):
        container.stop(timeout=10)
    with contextlib.suppress(Exception):
        container.remove(force=True)


def _run_id_of(task: dict[str, Any]) -> str | None:
    """The run id an active ``execute_run`` task carries.

    Celery reports a task's ``args`` as a list on this version, but as their
    ``repr`` string (``"['chess3d-v1-K-020']"``) on others; both are read.
    """
    args = task.get("args")
    if isinstance(args, str):
        try:
            args = ast.literal_eval(args)
        except (ValueError, SyntaxError):
            return None
    if isinstance(args, (list, tuple)) and args:
        return str(args[0])
    return None


@dataclass(frozen=True)
class InFlight:
    """What the workers that answered say they are executing.

    ``lanes`` are the run queues those workers consume. A worker that did not
    answer in time is simply absent, so a run on its lane cannot be told from an
    orphan: the reply is read as complete only for the lanes that are in it.
    """

    run_ids: frozenset[str]
    lanes: frozenset[str]


def runs_in_flight(timeout: float = 2.0) -> InFlight | None:
    """Runs some live worker is executing, and the lanes that answered.

    ``None`` when nobody could be asked at all.
    """
    try:
        inspector = celery_app.control.inspect(timeout=timeout)
        replies = inspector.active()
        queues = inspector.active_queues()
    except Exception:
        return None
    if replies is None and queues is None:
        return None
    live: set[str] = set()
    for tasks_on_worker in (replies or {}).values():
        for task in tasks_on_worker or []:
            if not isinstance(task, dict):
                continue
            if task.get("name") != "harness_lab_app.tasks.execute_run":
                continue
            run_id = _run_id_of(task)
            if run_id:
                live.add(run_id)
    # A worker counts for a lane only when both answers came back from it: its
    # active list says what it runs, its queues say which lane that covers.
    answered = set(replies or {}) & set(queues or {})
    lanes = {
        str(queue.get("name"))
        for node in answered
        for queue in (queues or {}).get(node) or []
        if isinstance(queue, dict) and queue.get("name") in RUN_QUEUES
    }
    return InFlight(frozenset(live), frozenset(lanes))


def _own_lanes(sender: Any) -> frozenset[str]:
    """The run lanes the worker that is booting consumes.

    It answers for its own lanes even when the inspection, sent while it is
    still starting, gets no reply from it — that is what lets a lone worker
    (the host mode) recover its own orphans on restart.
    """
    try:
        names = set(sender.app.amqp.queues.consume_from)
    except Exception:
        return frozenset()
    return frozenset(names & set(RUN_QUEUES))


def _consumes(sender: Any, queue: str) -> bool:
    """Whether the booting worker consumes ``queue`` (any queue, not only runs)."""
    try:
        return queue in set(sender.app.amqp.queues.consume_from)
    except Exception:
        return False


def _release_lease(run_id: str) -> None:
    """Give back a dead run's lease: a paused one would hold it for days."""
    with contextlib.suppress(Exception):
        leases = redis_leases(get_settings().redis_url)
        for exclusive in (True, False):
            leases.release(run_id, exclusive)


def reconcile_stale_runs(
    client: Any | None = None,
    db_engine: Engine | None = None,
    in_flight: InFlight | None = None,
    own_lanes: frozenset[str] = frozenset(),
) -> int:
    """Fail `running` runs left over from a worker crash/restart.

    After a restart no task is attached to those runs anymore (redelivered
    tasks skip non-pending runs), so any leftover container is stopped and
    the run is failed; retry re-runs it with --resume.

    Only runs on a lane whose worker answered are judged (ADR-0082): with two
    run lanes and an interactive worker, every worker reconciles on boot, and
    a restart of one must not fail — or stop the container of — a run another
    still drives, or one on a lane that merely did not answer in time.
    ``own_lanes`` are the booting worker's lanes, which it answers for itself;
    a run with no recorded lane predates the second one and ran on ``runs``.
    """
    settings = get_settings()
    if client is None and settings.execution_backend == "docker":
        import docker  # local import: only the worker needs the socket

        client = docker.from_env()
    reply = runs_in_flight() if in_flight is None else in_flight
    live = reply.run_ids if reply is not None else frozenset()
    judged = (reply.lanes if reply is not None else frozenset()) | own_lanes
    if not judged:
        # Fail closed: with no lane answering there is no telling a run another
        # lane drives from an orphan. The health panel's heal button reconciles
        # once the workers answer again.
        logger.warning(
            "Skipping run reconciliation: no run lane answered the active-task "
            "inspection, so in-flight runs cannot be told from orphans."
        )
        return 0
    reconciled = 0
    with Session(db_engine if db_engine is not None else engine) as session:
        service = RunService(session)
        stale = [
            run
            for run in session.exec(select(Run).where(Run.state == RunState.running))
            if (run.lane or RUN_QUEUE) in judged and run.run_id not in live
        ]
        for run in stale:
            if client is not None:
                _stop_orphan_container(client, run.run_id)
            was_paused = run.paused_at is not None
            service.mark_finished(
                run.run_id,
                -1,
                "Worker restarted while the run was paused, so it lost the step it "
                "was in; continue it from the last step it finished"
                if was_paused
                else "Worker restarted while the run was in flight; retry to resume",
            )
            if was_paused:
                _release_lease(run.run_id)
            reconciled += 1
    return reconciled


@celery_app.task(name="harness_lab_app.tasks.reconcile_runs", acks_late=True)
def reconcile_runs() -> int:
    """The health panel's heal button for stuck runs.

    Same body the worker runs on boot, exposed on demand: the API cannot do
    this itself because stopping a leftover container needs the docker socket,
    which only the worker holds (ADR-0002).
    """
    init_db()
    return reconcile_stale_runs()


@celery_app.task(name="harness_lab_app.tasks.build_runner_image", acks_late=True)
def build_runner_image() -> dict[str, Any]:
    """The health panel's heal button for a missing runner image.

    Runs on the worker because building needs the docker socket, which only the
    worker holds (ADR-0002). The build context is the worker's own ``/app`` bind
    mount of the repo, so no host-path translation is involved. Takes minutes;
    the health panel re-checks the docker row afterwards rather than waiting.
    """
    settings = get_settings()
    if settings.execution_backend != "docker":
        return {"ok": True, "detail": "Execution backend is not docker; nothing to do."}
    try:
        import docker  # local import: only the worker needs the socket

        client = docker.from_env()
        _, logs = client.images.build(
            path=str(settings.repo_root),
            dockerfile="Dockerfile.runner",
            tag=settings.runner_image,
            rm=True,
        )
        for entry in logs:
            line = str(entry.get("stream", "")).rstrip()
            if line:
                logger.info("build_runner_image: %s", line)
    except Exception as exc:
        detail = f"{type(exc).__name__}: {exc}"
        logger.error("build_runner_image failed: %s", detail)
        return {"ok": False, "detail": detail}
    return {"ok": True, "detail": f"Built {settings.runner_image}"}


def _run_cli_container(harness: str, label: str, command: list[str]) -> Any:
    """A runner container for a native CLI, with its private session mounted.

    Goes through :class:`DockerRunExecutor`, so the connection flows get exactly
    a run's isolation: only this provider's session (a private copy), the
    scrubbed environment, an empty HOME, and the credential copied back to the
    store on ``wait()`` only when it is a well-formed subscription login.
    """
    from harness_lab_app.executors import DockerRunExecutor

    return DockerRunExecutor().start(
        f"connect-{harness}-{label}", command, harness=harness, hidden=[]
    )


#: How often a device login re-checks its deadline and whether a newer attempt
#: superseded it, while the CLI prints nothing (it is silent once the code is
#: shown, until the operator approves it).
_LOGIN_POLL_SECONDS = 1.0


def _sweep_login_leftovers(harness: str, keep: str, older_than: float) -> None:
    """Remove login containers and session copies a dead worker left behind.

    A live attempt cleans up after itself, including a superseded one (it
    stops within a second and may still be copying back a credential approved
    just before the new code was asked for), so only what is older than any
    live attempt can be is touched: ``older_than`` seconds, the longest an
    attempt runs. That is what a worker restarted mid-login leaves: a CLI
    still waiting on a code no one sees, and its copy under ``data/runs``.
    Best-effort; ``keep`` is the run id of the attempt that is starting.
    """
    import datetime as dt

    prefix = f"connect-{harness}-login"
    cutoff = _wall_clock() - older_than
    with contextlib.suppress(Exception):
        import docker  # local import: only the worker needs the socket

        client = docker.from_env()
        name_prefix = container_name_for_run(prefix)
        listed = client.containers.list(all=True, filters={"name": name_prefix})
        for container in listed:
            name = str(container.name)
            if name == container_name_for_run(keep) or not name.startswith(name_prefix):
                continue
            created = str(container.attrs.get("Created", ""))[:26].rstrip("Z")
            with contextlib.suppress(ValueError):
                born = dt.datetime.fromisoformat(created).replace(tzinfo=dt.UTC)
                if born.timestamp() > cutoff:
                    continue  # a live attempt's: it stops itself
                with contextlib.suppress(Exception):
                    container.stop(timeout=5)
                with contextlib.suppress(Exception):
                    container.remove(force=True)
    with contextlib.suppress(OSError):
        for leftover in get_settings().data_runs_dir.glob(f"{prefix}*"):
            if (
                leftover.name != keep
                and leftover.is_dir()
                and leftover.stat().st_mtime < cutoff
            ):
                shutil.rmtree(leftover, ignore_errors=True)


@celery_app.task(name="harness_lab_app.tasks.connect_native_cli", acks_late=False)
def connect_native_cli(harness: str, attempt: str = "") -> dict[str, Any]:
    """Drive a CLI's device login for the UI (System → Agent CLIs, ADR-0094).

    Publishes the URL and the one-time code the CLI prints, then waits for the
    operator to approve it in their browser. The CLI writes its own credential;
    the executor moves it into the store on exit. Runs on the interactive lane:
    the wait can last the code's whole lifetime and must not hold a run lane.

    ``attempt`` is the id the API gave this login. The task writes only its
    own attempt's record, re-checks once a second that it is still the current
    attempt, and stops its container the moment a newer one replaced it.
    Deadlines are wall-clock (the Docker Desktop VM's monotonic clock stops
    while the host sleeps), checked even while the CLI prints nothing, and
    every way out writes a final state: the record never stays ``waiting``.
    """
    from harness_lab_app import native_connect
    from harness_lab_app.native_auth import ensure_session_dir, session_status

    if harness == "antigravity_cli":
        return _connect_agy_account(attempt)
    spec = native_connect.CONNECTABLE.get(harness)
    if spec is None:
        return native_connect.write_state(
            harness,
            "login",
            {"state": "failed", "reason": "error", "error": "not connectable"},
        )
    if not attempt:  # a message queued before attempts existed
        attempt = str(native_connect.begin_login(harness)["attempt"])
    if not native_connect.is_current(harness, attempt):
        return {"harness": harness, "attempt": attempt, "state": "superseded"}

    def finish(state: dict[str, Any]) -> dict[str, Any]:
        if not native_connect.is_current(harness, attempt):
            return {**state, "harness": harness, "state": "superseded"}
        return native_connect.write_login(harness, attempt, state)

    label = native_connect.login_label(attempt)
    run_id = f"connect-{harness}-{label}"
    code_wait = int(spec["code_wait_seconds"])
    ensure_session_dir(harness)
    _sweep_login_leftovers(
        harness,
        keep=run_id,
        older_than=code_wait
        + int(spec["code_lifetime_seconds"])
        + int(spec["grace_seconds"])
        + 5 * 60,
    )
    # Taken before the container starts, so before the CLI asks for its code:
    # a countdown from here can only end early, never after the provider's.
    anchor = _wall_clock()
    native_connect.write_login(
        harness,
        attempt,
        {"state": "starting", "worker_deadline": anchor + code_wait + 60},
    )
    try:
        handle = _run_cli_container(harness, label, list(spec["login"]))
    except Exception as exc:  # docker down, image missing: the UI says so
        return finish(
            {
                "state": "failed",
                "reason": "error",
                "error": f"{type(exc).__name__}: {exc}"[:400],
            }
        )

    lines: Queue[tuple[str, str] | None] = Queue()
    threading.Thread(target=_drain, args=(handle, lines), daemon=True).start()
    output: list[str] = []
    published = False
    superseded = False
    stop_reason: str | None = None
    failure: dict[str, Any] | None = None
    deadline = anchor + code_wait
    try:
        while True:
            try:
                item = lines.get(timeout=_LOGIN_POLL_SECONDS)
            except Empty:
                item = ("", "")
            if item is None:  # the CLI exited (or its log stream ended)
                break
            if item[1]:
                output.append(item[1])
            if item[1] and not published:
                text = "\n".join(output)
                prompt = native_connect.parse_device_prompt(text)
                if prompt:
                    lifetime = native_connect.printed_lifetime(text) or int(
                        spec["code_lifetime_seconds"]
                    )
                    deadline = anchor + lifetime + int(spec["grace_seconds"])
                    native_connect.write_login(
                        harness,
                        attempt,
                        {
                            "state": "waiting",
                            **prompt,
                            "issued_at": anchor,
                            "expires_at": anchor + lifetime,
                            "worker_deadline": deadline,
                        },
                    )
                    published = True
            # Once per line or per second of silence (the `get` above): a
            # tiny JSON read, and the CLI prints a handful of lines in all.
            if not native_connect.is_current(harness, attempt):
                superseded = True
                break
            if _wall_clock() >= deadline:
                stop_reason = "deadline" if published else "no_code"
                break
    except Exception as exc:  # never leave the record on "waiting"
        failure = {
            "state": "failed",
            "reason": "error",
            "error": f"{type(exc).__name__}: {exc}"[:400],
        }
    finally:
        # Always stop: a no-op for a CLI that exited (docker keeps its exit
        # code), and the only way out for one still running — the deadline
        # passed, a newer attempt took over, or the log stream broke while
        # the CLI kept waiting on its code.
        with contextlib.suppress(Exception):
            handle.stop()
        try:
            exit_code = handle.wait()  # copies a fresh credential to the store
        except Exception:
            exit_code = -1
        shutil.rmtree(get_settings().data_runs_dir / run_id, ignore_errors=True)

    if superseded:
        return {"harness": harness, "attempt": attempt, "state": "superseded"}
    if failure is not None:
        return finish(failure)
    connected = session_status(harness)["state"] == "connected"
    return finish(
        native_connect.login_outcome(
            "\n".join(output),
            exit_code,
            connected=connected,
            published=published,
            stop_reason=stop_reason,
        )
    )


def _connect_agy_account(attempt: str) -> dict[str, Any]:
    """The Antigravity CLI's own Google sign-in, driven for the UI (ADR-0097).

    The container runs ``scripts/agy_login.py``, which starts ``agy`` on a
    pseudo-terminal, picks "Google OAuth" and reports the sign-in URL. The
    operator signs in in their browser and pastes the code Google shows into
    the card; the API drops it (0600) under ``native-connect`` and this task
    moves it into the container's exchange directory, where the helper types
    it into agy. When agy has written its token, only the sign-in's files are
    kept (:func:`agy_account.save_account`); the container and its home go.

    The code never crosses the broker, and neither the token nor agy's screen
    reaches a log: the helper prints only its own one-line records.
    """
    from harness_lab_app import agy_account, native_connect
    from harness_lab_app.executors import AGY_LOGIN_PREFIX

    harness = "antigravity_cli"
    if not attempt:
        attempt = str(native_connect.begin_login(harness)["attempt"])
    if not native_connect.is_current(harness, attempt):
        return {"harness": harness, "attempt": attempt, "state": "superseded"}

    def finish(state: dict[str, Any]) -> dict[str, Any]:
        if not native_connect.is_current(harness, attempt):
            return {**state, "harness": harness, "state": "superseded"}
        return native_connect.write_login(harness, attempt, state)

    label = native_connect.login_label(attempt)
    run_id = f"connect-{harness}-{label}"
    run_dir = get_settings().data_runs_dir / run_id
    lifetime = agy_account.CODE_LIFETIME_SECONDS
    url_wait = agy_account.URL_WAIT_SECONDS
    _sweep_login_leftovers(
        harness,
        keep=run_id,
        older_than=url_wait + lifetime + agy_account.GRACE_SECONDS + 5 * 60,
    )
    native_connect.purge_code_drops(harness)
    anchor = _wall_clock()
    native_connect.write_login(
        harness,
        attempt,
        {"state": "starting", "worker_deadline": anchor + url_wait + 60},
    )
    assert run_id.startswith(AGY_LOGIN_PREFIX)  # nosec B101 - executor contract
    try:
        handle = _run_cli_container(
            harness, label, ["python3", "/app/scripts/agy_login.py"]
        )
    except Exception as exc:  # docker down, image missing: the UI says so
        shutil.rmtree(run_dir, ignore_errors=True)
        return finish(
            {
                "state": "failed",
                "reason": "error",
                "error": f"{type(exc).__name__}: {exc}"[:400],
            }
        )

    lines: Queue[tuple[str, str] | None] = Queue()
    threading.Thread(target=_drain, args=(handle, lines), daemon=True).start()
    exchange = run_dir / "agy-exchange"
    deadline = anchor + url_wait
    final: dict[str, Any] | None = None
    published = False
    superseded = False
    try:
        while True:
            try:
                item = lines.get(timeout=_LOGIN_POLL_SECONDS)
            except Empty:
                item = ("", "")
            if item is None:
                break
            record = agy_account.parse_helper_line(item[1]) if item[1] else None
            if record:
                state = str(record.get("state") or "")
                if state == "waiting" and record.get("url"):
                    expires = _wall_clock() + float(
                        record.get("expires_in") or lifetime
                    )
                    deadline = expires + agy_account.GRACE_SECONDS
                    native_connect.write_login(
                        harness,
                        attempt,
                        {
                            "state": "waiting",
                            "flow": "paste_code",
                            "url": str(record["url"]),
                            "issued_at": anchor,
                            "expires_at": expires,
                            "worker_deadline": deadline,
                        },
                    )
                    published = True
                elif state == "exchanging":
                    current = native_connect.read_login(harness)
                    native_connect.write_login(
                        harness,
                        attempt,
                        {
                            **{
                                k: current[k]
                                for k in ("url", "issued_at", "expires_at", "flow")
                                if k in current
                            },
                            "state": "waiting",
                            "exchanging": True,
                            "worker_deadline": deadline,
                        },
                    )
                elif state in {"connected", "failed", "expired"}:
                    final = record
            if published and final is None:
                code = native_connect.take_code_drop(harness, attempt)
                if code:
                    exchange.mkdir(parents=True, exist_ok=True)
                    target = exchange / "code"
                    temporary = exchange / ".code.tmp"
                    temporary.write_text(code, encoding="utf-8")
                    temporary.chmod(0o600)
                    temporary.replace(target)
            if not native_connect.is_current(harness, attempt):
                superseded = True
                break
            if _wall_clock() >= deadline:
                final = final or (
                    {
                        "state": "expired",
                        "error": "The sign-in was not completed in time.",
                    }
                    if published
                    else {
                        "state": "failed",
                        "reason": "timeout",
                        "error": "agy printed no sign-in URL in time.",
                    }
                )
                break
    except Exception as exc:  # never leave the record on "waiting"
        final = {
            "state": "failed",
            "reason": "error",
            "error": f"{type(exc).__name__}: {exc}"[:400],
        }
    finally:
        with contextlib.suppress(Exception):
            handle.stop()
        with contextlib.suppress(Exception):
            handle.wait()
        native_connect.purge_code_drops(harness)

    try:
        if superseded:
            return {"harness": harness, "attempt": attempt, "state": "superseded"}
        if final and final.get("state") == "connected":
            try:
                status = agy_account.save_account(
                    run_dir / "agy-home", email=str(final.get("email") or "")
                )
            except (ValueError, OSError) as exc:
                return finish({"state": "failed", "reason": "error", "error": str(exc)})
            # A new sign-in invalidates what the last test and listing proved.
            native_connect.write_state(harness, "test", {"state": "idle"})
            native_connect.write_state(harness, "models", {"state": "idle"})
            return finish({"state": "connected", "email": status.get("email") or ""})
        record = dict(final or {})
        record.setdefault("state", "failed")
        if record["state"] == "failed":
            record.setdefault("reason", "error")
            record.setdefault("error", "The sign-in did not complete.")
        return finish(
            {k: record[k] for k in ("state", "reason", "error") if k in record}
        )
    finally:
        shutil.rmtree(run_dir, ignore_errors=True)


@celery_app.task(name="harness_lab_app.tasks.test_native_cli", acks_late=False)
def test_native_cli(harness: str, model: str = "") -> dict[str, Any]:
    """Send one minimal prompt with a run's exact credential and environment.

    The only honest "connected": the provider answered, through the same
    container, session copy and scrubbed env a run uses. Spends one request of
    the plan's quota.
    """
    from harness_lab_app import native_connect

    agy = harness == "antigravity_cli"
    agy_auth = ""
    if agy:
        from harness_lab_app.agy_account import AUTH_ACCOUNT, auth_mode
        from harness_lab_app.native_models import AGY_TEST_MODEL

        agy_auth = auth_mode()
        # On the Google sign-in the plan decides the models: with no model
        # picked, agy answers on its default and the stream names it.
        model = model or ("" if agy_auth == AUTH_ACCOUNT else AGY_TEST_MODEL)
        if not agy_auth:
            return native_connect.write_state(
                harness,
                "test",
                {
                    "state": "failed",
                    "reason": "no_key",
                    "requested_model": model,
                    "error": "Sign in with Google or configure a Gemini API key first.",
                },
            )
    native_connect.write_state(harness, "test", {"state": "running", "model": model})
    started = time.monotonic()
    try:
        handle = _run_cli_container(
            harness, "test", native_connect.test_command(harness, model)
        )
        output = [line for _level, line in handle.iter_lines()]
        exit_code = handle.wait()
    except Exception as exc:
        record: dict[str, Any] = {
            "state": "failed",
            "error": f"{type(exc).__name__}: {exc}"[:500],
            "requested_model": model,
        }
        if agy:
            record["reason"] = (
                "not_installed" if "ImageNotFound" in type(exc).__name__ else "error"
            )
        return native_connect.write_state(harness, "test", record)
    if agy:
        summary = native_connect.summarize_agy_test("\n".join(output), exit_code, model)
        summary["cli_version"] = _agy_image_version()
        summary["auth"] = agy_auth
        if exit_code == 127 or "agy: not found" in "\n".join(output[-5:]):
            summary.update(state="failed", reason="not_installed")
    else:
        summary = native_connect.summarize_test(harness, "\n".join(output), exit_code)
    summary["seconds"] = round(time.monotonic() - started, 1)
    summary["requested_model"] = model
    return native_connect.write_state(harness, "test", summary)


def _agy_image_version() -> str:
    """The agy version the runner image is labelled with, or ``""``."""
    from harness_lab_app.native_models import CLI_VERSION_LABELS

    with contextlib.suppress(Exception):
        import docker  # local import: only the worker needs the socket

        image = docker.from_env().images.get(get_settings().runner_image)
        labels = image.labels or {}
        return str(labels.get(CLI_VERSION_LABELS["antigravity_cli"], ""))
    return ""


@celery_app.task(
    name="harness_lab_app.tasks.save_cli_api_key", acks_late=False, ignore_result=True
)
def save_cli_api_key(harness: str, drop: str = "") -> dict[str, Any]:
    """Move an API-key harness's key from the API's drop into the store.

    Worker-only: the API mounts the store read-only. The task's message holds
    only the drop file's name (:func:`api_key_auth.write_drop`), so no worker
    log, task event or "unregistered task" dump can show the key.
    """
    from harness_lab_app import native_connect
    from harness_lab_app.api_key_auth import HARNESS, save_key, take_drop

    if harness != HARNESS:
        return native_connect.write_state(
            harness, "key", {"state": "failed", "error": "not an API-key harness"}
        )
    api_key = take_drop(drop, native_connect.state_dir())
    if not api_key:
        return native_connect.write_state(
            harness,
            "key",
            {
                "state": "failed",
                "error": "The key did not reach the worker (expired or missing); "
                "save it again.",
            },
        )
    try:
        status = save_key(api_key)
    except (ValueError, OSError) as exc:
        return native_connect.write_state(
            harness, "key", {"state": "failed", "error": str(exc)[:300]}
        )
    # A new key invalidates what the old one proved and what it listed.
    native_connect.write_state(harness, "test", {"state": "idle"})
    return native_connect.write_state(
        harness,
        "key",
        {"state": "saved", "key_hint": status["hint"], "saved_at": status["saved_at"]},
    )


@celery_app.task(name="harness_lab_app.tasks.remove_cli_api_key", acks_late=False)
def remove_cli_api_key(harness: str) -> dict[str, Any]:
    """Forget an API-key harness's key, its last test and its model list."""
    from harness_lab_app import native_connect
    from harness_lab_app.api_key_auth import HARNESS, remove_key

    if harness == HARNESS:
        remove_key()
    native_connect.write_state(harness, "test", {"state": "idle"})
    native_connect.write_state(harness, "models", {"state": "idle"})
    return native_connect.write_state(harness, "key", {"state": "removed"})


@celery_app.task(name="harness_lab_app.tasks.refresh_cli_models", acks_late=False)
def refresh_cli_models(harness: str) -> dict[str, Any]:
    """``agy models`` in a run's exact container, env and key.

    agy 1.5.14 does not consult the API for this listing, so it is the slugs
    this CLI version offers the Gemini API provider, not a proof that the key
    is entitled to each one: the connection test is that proof.
    """
    from harness_lab_app import native_connect
    from harness_lab_app.agy_account import AUTH_ACCOUNT, auth_mode
    from harness_lab_app.api_key_auth import HARNESS, settings_json
    from harness_lab_app.native_models import parse_agy_models

    if harness != HARNESS:
        return native_connect.write_state(
            harness, "models", {"state": "failed", "error": "not supported"}
        )
    mode = auth_mode()
    if not mode:
        return native_connect.write_state(
            harness,
            "models",
            {
                "state": "failed",
                "error": "Sign in with Google or configure a Gemini API key first.",
            },
        )
    native_connect.write_state(harness, "models", {"state": "running"})
    # On the Google sign-in agy asks the service which models the plan offers;
    # on a key it lists the slugs this version offers the Gemini API.
    command = (
        ["agy", "models"]
        if mode == AUTH_ACCOUNT
        else ["agy", "--settings", settings_json(), "models"]
    )
    try:
        handle = _run_cli_container(harness, "models", command)
        output = [line for _level, line in handle.iter_lines()]
        exit_code = handle.wait()
    except Exception as exc:
        return native_connect.write_state(
            harness,
            "models",
            {"state": "failed", "error": f"{type(exc).__name__}: {exc}"[:400]},
        )
    rows = parse_agy_models("\n".join(output))
    if exit_code != 0 or not rows:
        return native_connect.write_state(
            harness,
            "models",
            {
                "state": "failed",
                "error": ("\n".join(output[-4:]) or f"agy models exited {exit_code}")[
                    :400
                ],
            },
        )
    return native_connect.write_state(
        harness,
        "models",
        {
            "state": "ok",
            "models": rows,
            "refreshed_at": time.time(),
            "cli_version": _agy_image_version(),
            "auth": mode,
            "source": (
                "agy models (Google sign-in)"
                if mode == AUTH_ACCOUNT
                else "agy models (Gemini API provider)"
            ),
        },
    )


@celery_app.task(name="harness_lab_app.tasks.disconnect_native_cli", acks_late=False)
def disconnect_native_cli(harness: str) -> dict[str, Any]:
    """Forget a provider's login in the lab store (never the operator's own)."""
    from harness_lab_app import native_connect
    from harness_lab_app.native_auth import (
        NATIVE_SESSION_HARNESSES,
        credential_file,
    )

    if harness in NATIVE_SESSION_HARNESSES:
        credential_file(harness).unlink(missing_ok=True)
    if harness == "antigravity_cli":
        from harness_lab_app.agy_account import remove_account

        # The lab's copy of the Google sign-in only; the API key, if any,
        # stays (it has its own Remove).
        remove_account()
        native_connect.write_state(harness, "models", {"state": "idle"})
    native_connect.write_state(harness, "test", {"state": "idle"})
    # Drops every attempt too: a login still running stops itself.
    return native_connect.clear_login(harness)


@control_command()
def harness_facts(_state: Any) -> dict[str, Any]:
    """Answer "is the run runtime usable?" for the health panel (ADR-0018).

    Registered as a Celery *control* command rather than a task so the API gets
    a synchronous reply from whichever worker is alive, without a result
    backend and without ever touching the docker socket itself.
    """
    settings = get_settings()
    facts: dict[str, Any] = {
        "hostname": os.environ.get("HOSTNAME", ""),
        "backend": settings.execution_backend,
        "runner_image": settings.runner_image,
        "docker_ok": False,
        "runner_image_present": False,
        # From the image's label, so no container is started to ask (ADR-0070
        # erratum: an unpinned CLI install stayed on a cached old version).
        "claude_cli_version": "",
        # Every native CLI's pinned version, by harness (ADR-0094), from the
        # same image labels.
        "cli_versions": {},
        "docker_version": "",
        "docker_error": "",
        # The lab's own images a case may name (ADR-0078), e.g. the Godot
        # runner of the 3D cases: `make app-up` builds only the shared one, so
        # the run preflight asks which case images exist before queueing.
        "case_images_present": [],
    }
    if settings.execution_backend != "docker":
        return facts
    try:
        import docker  # local import: only the worker needs the socket

        client = docker.from_env()
        facts["docker_version"] = client.version().get("Version", "")
        facts["docker_ok"] = True
        with contextlib.suppress(Exception):
            from harness_lab_app.case_profile import image_is_allowed
            from harness_lab_app.native_models import CLI_VERSION_LABELS

            listed = client.images.list(name="harness-lab-*")
            facts["case_images_present"] = sorted(
                tag
                for image in listed
                for tag in (getattr(image, "tags", None) or [])
                if image_is_allowed(tag)
            )
            # Each case image's CLI versions, from its labels: a case image is
            # built FROM the shared runner and inherits them, so one built
            # before a CLI was added has no label for it (opencity3d-v1-K-003,
            # 2026-11-23: the Godot image predated agy).
            facts["case_image_cli_versions"] = {
                tag: {
                    harness: str(
                        ((image.labels or {}) if hasattr(image, "labels") else {}).get(
                            label, ""
                        )
                    )
                    for harness, label in CLI_VERSION_LABELS.items()
                }
                for image in listed
                for tag in (getattr(image, "tags", None) or [])
                if image_is_allowed(tag)
            }
        with contextlib.suppress(Exception):
            image = client.images.get(settings.runner_image)
            facts["runner_image_present"] = True
            labels = (image.labels or {}) if hasattr(image, "labels") else {}
            facts["claude_cli_version"] = str(labels.get("claude-code.version", ""))
            from harness_lab_app.native_models import CLI_VERSION_LABELS

            facts["cli_versions"] = {
                harness: str(labels.get(label, ""))
                for harness, label in CLI_VERSION_LABELS.items()
            }
    except Exception as exc:  # the failure *is* the answer this command reports
        facts["docker_error"] = f"{type(exc).__name__}: {exc}"
    return facts


# acks_late=False: a lost apply is a button pressed again; a redelivered one
# would write to the operator's folder twice.
@celery_app.task(name="harness_lab_app.tasks.apply_adhoc_change", acks_late=False)
def apply_adhoc_change(run_id: str, undo: bool = False) -> None:
    """Write (or reverse) an approved ad hoc change in the operator's folder.

    The API already moved the row to ``applying``/``undoing``; this task always
    moves it out again, whatever happens, so a crash cannot leave the folder
    looking busy forever.
    """
    from harness_lab_app.adhoc_apply import ApplyRefused, perform
    from harness_lab_app.adhoc_service import AdhocService

    init_db()
    expected_state = "undoing" if undo else "applying"
    with Session(engine) as session:
        service = AdhocService(session)
        try:
            row = service.get_adhoc_run(run_id)
        except Exception:
            return
        # Compare-and-set: a redelivered message, or one whose row a restart
        # already released, must not write to the folder a second time.
        if row.apply_state != expected_state:
            return
        hashes: dict[str, str] = {}
        try:
            result = perform(service, run_id, undo)
            ok = bool(result.get("can_apply"))
            hashes = dict(result.get("applied_hashes") or {})
            error = "" if ok else "; ".join(result.get("blockers") or ["Refused."])
        except (ApplyRefused, Exception) as exc:  # always leave applying/undoing
            ok, error = False, str(exc)
        service.finish_apply(
            run_id, undo=undo, ok=ok, error=error, applied_hashes=hashes
        )


def _sweep_expired_adhoc_files() -> None:
    """Delete ad hoc run files past their retention (ADR-0095). Best-effort."""
    from harness_lab_app.storage_service import StorageService

    with contextlib.suppress(Exception), Session(engine) as session:
        StorageService(session).purge("adhoc_expired")


def _release_stuck_adhoc_applies() -> None:
    """An apply interrupted by a restart must not hold its folder forever."""
    from harness_lab_app.models import AdhocRun

    with contextlib.suppress(Exception), Session(engine) as session:
        for row in session.exec(select(AdhocRun)).all():
            if row.apply_state in ("applying", "undoing"):
                row.apply_state = (
                    "applied" if row.apply_state == "undoing" else "failed"
                )
                row.apply_error = (
                    "Interrupted by a worker restart. Check the files the change "
                    "touches (with `git status` if the folder has git) before "
                    "trying again."
                )
                session.add(row)
        session.commit()


@worker_ready.connect
def _on_worker_ready(sender: Any = None, **_kwargs: Any) -> None:
    init_db()
    reconcile_stale_runs(own_lanes=_own_lanes(sender))
    # Housekeeping belongs to one worker: the interactive one owns the ad hoc
    # apply tasks, so it is the one that may reset them.
    if _consumes(sender, INTERACTIVE_QUEUE):
        _release_stuck_adhoc_applies()
        _sweep_expired_adhoc_files()

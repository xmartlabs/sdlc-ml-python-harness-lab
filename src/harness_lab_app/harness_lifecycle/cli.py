"""Command-line entry point for the harness lifecycle (Phase 3: proposals).

Two subcommands:

* ``proposal --run <id>`` — synthesize a versioned HEP proposal draft from a run's
  audit, write it under ``data/harness-proposals/``, and print a sanitized public
  issue preview. ``--dry-run`` writes nothing.
* ``proposal-issue --proposal <id>`` — render the sanitized issue and, with
  ``--create``, file it in the template repo idempotently, linking it back.

The LLM synthesis and ``gh`` calls are the only infrastructure edges here; the
domain logic lives in :mod:`.proposals` and :mod:`.sanitizer`. All subprocess and
``gh`` calls pass argument arrays (never a shell string).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from harness_lab_app import run_failures
from harness_lab_app.config import get_settings
from harness_lab_app.harness_lifecycle import (
    drafting,
    errors,
    improvement_memory,
    locking,
    manifests,
    outcomes,
    proposals,
    releases,
    reproduction,
    sanitizer,
    sync,
)
from harness_lab_app.harness_lifecycle.models import (
    CandidateManifest,
    ProposalSource,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
RUNS_DIR = REPO_ROOT / "data" / "runs"
DEFAULT_MODEL = "gpt-5.4-mini"
# The experiment is read over HTTP: the stack owns the database and the host
# must never open it while the stack runs.
DEFAULT_API = os.environ.get("HARNESS_LAB_API_URL", "http://localhost:8009")


def lab_repository() -> str:
    """Slug of the lab repo itself — where proposals record their evidence."""
    return get_settings().lab_repository


def template_repository() -> str:
    """Slug of the governance template — where improvement issues are filed."""
    return get_settings().template_repository


EXIT_OK = 0
EXIT_INVALID = 2
EXIT_PRECONDITION = 3
EXIT_SANITIZATION = 5
EXIT_MISSING = 7


def _utc_now() -> datetime:
    return datetime.now(UTC)


def cmd_proposal(args: argparse.Namespace, fetch: Any = None) -> int:
    fetch = fetch or _fetch_json
    run_dir = RUNS_DIR / args.run
    if not (run_dir / "audit.md").is_file():
        print(
            f"❌ No audit for '{args.run}'. Run `make bench-audit RUN={args.run}` first."
        )
        return EXIT_PRECONDITION
    evidence = proposals.extract_run_evidence(run_dir)
    metadata = json.loads((run_dir / "metadata.json").read_text(encoding="utf-8"))
    case_id = str(metadata.get("case") or args.run.rsplit("-K-", 1)[0])
    api = str(args.api).rstrip("/")
    check_reproduction = not args.skip_reproduction
    # Gate before the LLM call: a problem seen once is not a problem yet
    # (ADR-0109). Only FINISHED siblings count: a sibling that is still running
    # has written its metadata but measured nothing yet. The symptom check
    # itself needs the draft's criteria and runs after drafting.
    siblings = reproduction.sibling_run_ids(RUNS_DIR, args.run)
    sibling_records: list[outcomes.RunRecord] = []
    if check_reproduction:
        if len(siblings) < reproduction.MIN_SIBLINGS:
            print(
                f"❌ '{args.run}' has {len(siblings)} other run(s) under its "
                "condition; confirm the problem repeats first: make "
                f"harness-reproduce RUN={args.run} "
                f"REPS={reproduction.MIN_SIBLINGS - len(siblings)} "
                "(or SKIP_REPRODUCTION=1)."
            )
            return EXIT_PRECONDITION
        try:
            sibling_records = _records_for(siblings, api, fetch)
        except (urllib.error.URLError, OSError) as exc:
            print(f"❌ Could not read the sibling runs from {api}: {exc}")
            return EXIT_PRECONDITION
        if len(sibling_records) < reproduction.MIN_SIBLINGS:
            print(
                f"⏳ {len(sibling_records)} of {len(siblings)} other run(s) under "
                f"this condition have finished; {reproduction.MIN_SIBLINGS} are "
                "needed. Wait for them to finish and run this again."
            )
            return EXIT_PRECONDITION
    # The proposer reads every earlier attempt, grouped by problem (ADR-0108),
    # and the evidence's recorded values, to set thresholds against (ADR-0109).
    known = proposals.load_all_proposals(REPO_ROOT)
    memory = improvement_memory.render_memory(improvement_memory.build_ledger(known))
    listing = drafting.template_listing()
    try:
        evidence_record = _records_for([args.run], api, fetch)
    except (urllib.error.URLError, OSError):
        evidence_record = []  # the lab is down: draft without the values
    evidence_block = drafting.render_evidence_block(
        case_id,
        metadata.get("max_steps"),
        evidence_record[0].metrics if evidence_record else {},
    )
    try:
        draft = drafting.synthesize_draft(
            run_dir,
            args.model,
            drafting.load_gateway(),
            listing,
            memory,
            evidence_block,
        )
    except (ImportError, ValueError, json.JSONDecodeError) as exc:
        print(f"❌ Could not synthesize proposal draft: {exc}")
        return EXIT_MISSING
    draft, notes = drafting.normalize_draft(draft, case_id)
    for note in notes:
        print(f"   ⚠️  {note}")
    created_at = _utc_now()
    source = ProposalSource(repository=lab_repository(), runs=[evidence])
    problem_id, problem_name = improvement_memory.resolve_problem(
        draft, known, created_at.year
    )
    proposal_id = (
        f"HEP-{created_at.year}-000"
        if args.dry_run
        else proposals.allocate_proposal_id(REPO_ROOT, created_at.year)
    )
    try:
        proposal = drafting.draft_to_proposal(
            draft,
            proposal_id=proposal_id,
            created_at=created_at,
            source=source,
            allowed_artifacts=listing,
            problem_id=problem_id,
            problem_name=problem_name,
        )
    except ValueError as exc:  # includes UnknownArtifactError (hallucinated path)
        print(f"❌ The drafted proposal is invalid: {exc}")
        return EXIT_INVALID
    if check_reproduction:
        record = reproduction.check(
            proposal.validation.success_criteria,
            sibling_records,
            condition_hash=evidence.condition_hash,
            checked_at=created_at,
        )
        proposal.reproduction = record
        print(
            f"🔁 Reproduction: symptom in {len(record.symptom_runs)}/"
            f"{len(record.runs)} other run(s) under the same condition "
            f"({', '.join(record.runs) or 'none finished'})."
        )
        if not record.reproduces and not args.force:
            print(
                "❌ The problem does not reproduce: the baseline would likely meet "
                "this prediction already, and the experiment could only say "
                "inconclusive. Pick other evidence, or FORCE=1 to write it anyway."
            )
            return EXIT_PRECONDITION
    if args.dry_run:
        print("🧪 DRY_RUN: no files written.\n")
        print(f"Problem: {problem_id} — {problem_name}\n")
        print(sanitizer.build_public_issue(proposal))
        return EXIT_OK
    preview = sanitizer.build_public_issue(proposal)  # fail early on any leak
    path = proposals.write_proposal(REPO_ROOT, proposal)
    print(f"✅ Wrote proposal {proposal_id}: {path.relative_to(REPO_ROOT)}")
    print(f"   Problem {problem_id}: {problem_name}")
    print(
        f"   Review it, then file the issue with: make harness-proposal-issue PROPOSAL={proposal_id} CREATE=1"
    )
    print("\n--- public issue preview ---\n")
    print(preview)
    return EXIT_OK


def _post_json(url: str, payload: dict) -> Any:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=60) as response:  # nosec B310 — local lab API
        return json.loads(response.read().decode("utf-8"))


# The run axes a reproduction copies from the evidence, so the new runs land
# under the same condition hash.
_REPRODUCED_FIELDS = (
    "prompt_variant",
    "harness",
    "executor_model",
    "planner_model",
    "executor_effort",
    "case_language",
    "max_steps",
    "skills_disabled",
    "skills_invoke",
    "harness_source",
)


def reproduction_config(metadata: dict) -> dict:
    """The run config that repeats the evidence's condition.

    A target repository is part of the condition hash as repository AND
    commit, never ref (ADR-0029). So the target is copied with `target_ref`
    pinned to the evidence's full commit SHA, which `resolve_ref` returns
    unchanged: a branch name would resolve to whatever was pushed since and
    land the new runs under another condition.
    """
    config: dict[str, Any] = {
        "case_id": str(metadata.get("case") or ""),
        "score_mode": "manual",
    }
    for field in _REPRODUCED_FIELDS:
        value = metadata.get(field)
        if value not in (None, "", []):
            config[field] = value
    extra = sorted((metadata.get("skills_extra_hashes") or {}).keys())
    if extra:
        config["skills_extra"] = extra
    target = str(metadata.get("target_repo_id") or "")
    if target:
        commit = str(metadata.get("target_commit") or "")
        if not re.fullmatch(r"[0-9a-f]{40}", commit):
            raise errors.LifecycleError(
                f"the evidence ran against target '{target}' but recorded no full "
                "commit SHA, so its condition cannot be repeated exactly",
                exit_code=EXIT_INVALID,
            )
        config["target_repo_id"] = target
        config["target_ref"] = commit
    return config


def cmd_reproduce(args: argparse.Namespace, post: Any = None) -> int:
    """Queue more runs under the evidence's exact condition (ADR-0109)."""
    post = post or _post_json
    metadata_path = RUNS_DIR / args.run / "metadata.json"
    if not metadata_path.is_file():
        print(f"❌ No metadata for '{args.run}'.")
        return EXIT_MISSING
    config = reproduction_config(json.loads(metadata_path.read_text(encoding="utf-8")))
    api = str(args.api).rstrip("/")
    created = []
    for _ in range(args.reps):
        try:
            run = post(f"{api}/api/runs", {"config": config})
        except (urllib.error.URLError, OSError) as exc:
            print(f"❌ Could not queue a run on {api}: {exc}")
            break
        created.append(str(run.get("run_id")))
    if created:
        print(f"✅ Queued {len(created)} run(s) like {args.run}: {', '.join(created)}")
        print(f"   When they finish: make harness-proposal RUN={args.run}")
    return EXIT_OK if len(created) == args.reps else EXIT_PRECONDITION


def cmd_proposal_issue(args: argparse.Namespace) -> int:
    path = proposals.proposal_path(REPO_ROOT, args.proposal)
    if not path.is_file():
        print(
            f"❌ Proposal {args.proposal} not found at {path.relative_to(REPO_ROOT)}."
        )
        return EXIT_MISSING
    proposal = proposals.load_proposal(path)
    try:
        issue_body = sanitizer.build_public_issue(proposal)
    except sanitizer.SanitizationError as exc:
        print(f"❌ {exc} Fix the proposal before filing.")
        return EXIT_SANITIZATION

    if proposal.links.source_issue:
        print(
            f"✅ Already linked to {proposal.links.source_issue} (idempotent; nothing to do)."
        )
        return EXIT_OK

    if not args.create or args.dry_run:
        print("--- public issue preview ---\n")
        print(issue_body)
        print("\nRe-run with CREATE=1 to file it in the template repo.")
        return EXIT_OK

    if shutil.which("gh") is None:
        print("❌ `gh` not found. Install/authenticate the GitHub CLI to file issues.")
        return EXIT_MISSING
    result = subprocess.run(
        [
            "gh",
            "issue",
            "create",
            "--repo",
            template_repository(),
            "--title",
            f"[HEP] {proposal.title}",
            "--body-file",
            "-",
            "--label",
            "lab-proposal",
            "--label",
            "validation-required",
        ],
        input=issue_body,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        print(f"❌ `gh issue create` failed: {result.stderr.strip()}")
        return EXIT_MISSING
    url = result.stdout.strip()
    linked = proposals.link_issue(proposal, url, at=_utc_now(), actor="human")
    proposals.write_proposal(REPO_ROOT, linked)
    print(f"✅ Created and linked issue: {url}")
    return EXIT_OK


def _fetch_json(url: str) -> Any:
    with urllib.request.urlopen(url, timeout=30) as response:  # nosec B310 — local lab API
        return json.loads(response.read().decode("utf-8"))


def _run_passed(api: str, run_id: str, fetch: Any) -> bool | None:
    """The run's objective verdict; ``None`` when it was never validated."""
    try:
        validation = fetch(f"{api}/api/runs/{run_id}/validation")
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise
    objective = (validation or {}).get("objective") or {}
    passed = objective.get("passed")
    return None if passed is None else bool(passed)


def _arm_labels(experiment: dict, args: argparse.Namespace) -> tuple[str, str]:
    conditions = experiment.get("conditions") or []
    control = args.control or next(
        (c["label"] for c in conditions if c.get("role") == "control"), ""
    )
    others = [c["label"] for c in conditions if c["label"] != control]
    treatment = args.treatment or (others[0] if len(others) == 1 else "")
    if not control or not treatment:
        raise errors.LifecycleError(
            "cannot tell the baseline and candidate arms apart — pass "
            "--control and --treatment",
            exit_code=EXIT_INVALID,
        )
    return control, treatment


def _minutes_between(started: str | None, ended: str | None) -> float | None:
    if not started or not ended:
        return None
    try:
        delta = datetime.fromisoformat(ended) - datetime.fromisoformat(started)
    except ValueError:
        return None
    return round(delta.total_seconds() / 60.0, 2)


def _run_record(
    run: dict, api: str, fetch: Any, *, arm: str = ""
) -> outcomes.RunRecord | None:
    """One measured run (an API run row) as a :class:`outcomes.RunRecord`.

    A run counts when it finished, or when it failed for a reason that is a
    result about the agent — too slow, stalled, its own error (ADR-0080). Only
    lab failures (endpoint down, lease lost, executor error) are left out:
    dropping a run stopped for being too slow would hide exactly the runs that
    show a thrash problem. A measured failure without an objective verdict
    counts as not passed.
    """
    state = run.get("state")
    reason = run.get("failure_reason")
    failed_measured = (
        state == "failed" and bool(reason) and not run_failures.is_unmeasured(reason)
    )
    if state not in outcomes.FINISHED_STATES and not failed_measured:
        return None
    run_id = str(run["run_id"])
    run_dir = RUNS_DIR / run_id
    metadata_path = run_dir / "metadata.json"
    if not metadata_path.is_file():
        return None
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    passed = _run_passed(api, run_id, fetch)
    if failed_measured and passed is None:
        passed = False
    metrics = outcomes.run_metrics(
        run_dir,
        score=run.get("score"),
        passed=passed,
        interventions=int(run.get("interventions") or 0),
    )
    if "duration_min" not in metrics:
        # A run stopped mid-phase writes no usage.json; its wall time is still
        # known from the run row.
        minutes = _minutes_between(run.get("started_at"), run.get("ended_at"))
        if minutes is not None:
            metrics["duration_min"] = minutes
    return outcomes.RunRecord(
        run_id=run_id,
        case_id=str(metadata.get("case") or run_id.rsplit("-K-", 1)[0]),
        arm=arm,
        passed=passed,
        metrics=metrics,
    )


def _run_records(experiment: dict, api: str, fetch: Any) -> list[outcomes.RunRecord]:
    records = []
    for run in experiment.get("runs") or []:
        record = _run_record(run, api, fetch, arm=str(run.get("condition_label") or ""))
        if record is not None:
            records.append(record)
    return records


def _records_for(run_ids: list[str], api: str, fetch: Any) -> list[outcomes.RunRecord]:
    """Finished runs among ``run_ids``; one the lab has no row for is skipped.

    A run folder can exist without a database row (a host-side `make
    bench-run`), and its 404 measures nothing, as in :func:`_run_passed`.
    """
    records = []
    for run_id in run_ids:
        try:
            run = fetch(f"{api}/api/runs/{run_id}")
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                continue
            raise
        record = _run_record(run, api, fetch)
        if record is not None:
            records.append(record)
    return records


def cmd_proposal_outcome(args: argparse.Namespace, fetch: Any = None) -> int:
    """Measure a proposal against an experiment and append the outcome (ADR-0108)."""
    fetch = fetch or _fetch_json
    path = proposals.proposal_path(REPO_ROOT, args.proposal)
    if not path.is_file():
        print(
            f"❌ Proposal {args.proposal} not found at {path.relative_to(REPO_ROOT)}."
        )
        return EXIT_MISSING
    proposal = proposals.load_proposal(path)
    api = str(args.api).rstrip("/")
    try:
        experiment = fetch(f"{api}/api/experiments/{args.experiment}")
        control, treatment = _arm_labels(experiment, args)
        records = _run_records(experiment, api, fetch)
        # The candidate arm's own overrides win: in a model comparison the
        # launch config holds whichever arm was launched last.
        launch = dict(experiment.get("launch_config") or {})
        for condition in experiment.get("conditions") or []:
            if condition.get("label") == treatment:
                launch.update(condition.get("overrides") or {})
        outcome = outcomes.build_outcome(
            proposal,
            records,
            experiment_id=args.experiment,
            baseline_label=control,
            candidate_label=treatment,
            measured_at=_utc_now(),
            executor_model=str(launch.get("executor_model") or ""),
            harness=str(launch.get("harness") or ""),
        )
    except (urllib.error.URLError, OSError) as exc:
        print(f"❌ Could not read experiment {args.experiment} from {api}: {exc}")
        return EXIT_PRECONDITION
    except outcomes.OutcomeError as exc:
        print(f"❌ {exc}")
        return EXIT_PRECONDITION
    print(f"📏 {args.proposal} measured by {args.experiment}: {outcome.verdict}")
    print(f"   {control} → {treatment} ({outcome.executor_model or 'model n/a'})")
    print(f"   reason: {outcome.reason}")
    for case in outcome.cases:
        print(
            f"   · {case.case_id}: {case.change} "
            f"(passed {case.baseline.passed}/{case.baseline.runs} → "
            f"{case.candidate.passed}/{case.candidate.runs})"
        )
    for result in outcome.criteria:
        print(f"   · {improvement_memory.criterion_text(result)}")
    if args.dry_run:
        print("🧪 DRY_RUN: the proposal was not changed.")
        return EXIT_OK
    updated = proposals.record_outcome(proposal, outcome, actor="lab")
    proposals.write_proposal(REPO_ROOT, updated)
    print(f"✅ Appended outcome #{len(updated.outcomes)} → status {updated.status}")
    return EXIT_OK


def cmd_status(_args: argparse.Namespace) -> int:
    installed = manifests.read_installed_manifest(REPO_ROOT)
    legacy = manifests.read_legacy_template_version(REPO_ROOT)
    print("📦 Harness installed state")
    installed_ref: str | None = None
    if installed is not None:
        info = installed.installed
        installed_ref = info.ref
        print(f"   installed : {info.ref} ({info.commit[:12]}) channel={info.channel}")
        print(f"   protocol  : {installed.sync.protocol}")
    elif legacy is not None:
        installed_ref = str(legacy.get("ref") or "")
        print(f"   installed : {installed_ref} ({legacy.get('commit')}) [legacy]")
        print("   status    : legacy_unverified — adopt via the lifecycle to verify")
    else:
        print("   installed : (none — no .harness-version.yaml or .template-version)")

    if not releases.template_remote_configured(REPO_ROOT):
        print(
            "   latest    : (template remote not configured — run `make template-remote-setup`)"
        )
        return EXIT_OK
    releases.fetch_template(REPO_ROOT)
    latest = releases.latest_release_tag(REPO_ROOT)
    if latest is None:
        print("   latest    : (no v* tags on the template remote)")
        return EXIT_OK
    print(f"   latest    : {latest}")
    if installed_ref and installed_ref != latest:
        print(f"   ⚠️  drift  : installed {installed_ref} ≠ latest {latest}")
    elif installed_ref == latest:
        print("   ✅ up to date")
    latest_protocol = releases.read_sync_protocol_at_ref(REPO_ROOT, latest)
    if (
        installed is not None
        and latest_protocol is not None
        and latest_protocol > installed.sync.protocol
    ):
        print(
            f"   ⚠️  compatibility: {latest} needs sync protocol {latest_protocol}, "
            f"installed {installed.sync.protocol}"
        )
    return EXIT_OK


def cmd_adopt(args: argparse.Namespace) -> int:
    """Record a template release as the installed harness (ADR-0052).

    Writes ``.harness-version.yaml`` — the one file that makes every run from
    now on attributable to a release rather than to a content hash:
    ``bench_run.read_template_ref`` stamps ``metadata.template_ref`` from it,
    and the leaderboard and the overview trend group by it. The release must be
    a ``vX.Y.Z`` tag that resolves on the template remote; the commit, not the
    tag, is what is recorded.

    Adopting is a record, not a sync: it says which release the governance
    tree *is*, and the operator is expected to have brought the tree there
    (``harness-sync-branch`` + merge). Rollback is adopting the previous ref.
    """
    ref = str(args.ref).strip()
    releases.validate_release_ref(ref)
    if not releases.template_remote_configured(REPO_ROOT):
        raise errors.LifecycleError(
            "template remote not configured — run `make template-remote-setup`",
            exit_code=EXIT_PRECONDITION,
        )
    releases.fetch_template(REPO_ROOT)
    commit = releases.resolve_ref_commit(REPO_ROOT, ref)
    protocol = sync.read_registry_protocol(REPO_ROOT) or 1
    previous = manifests.read_installed_manifest(REPO_ROOT)
    from harness_lab_app.harness_lifecycle.models import (
        InstalledManifest,
        InstalledRef,
        SyncInfo,
    )

    manifest = InstalledManifest(
        installed=InstalledRef(
            repository=template_repository(),
            ref=ref,
            commit=commit,
            channel=str(args.channel),
            adopted_at=_utc_now(),
        ),
        sync=SyncInfo(
            protocol=protocol,
            tools=list(previous.sync.tools) if previous else [],
            paths=list(previous.sync.paths) if previous else [],
        ),
    )
    if args.dry_run:
        print(manifests.installed_manifest_to_yaml(manifest))
        return EXIT_OK
    path = manifests.write_installed_manifest(REPO_ROOT, manifest)
    was = f" (was {previous.installed.ref})" if previous else ""
    print(f"✅ adopted {ref} ({commit[:12]}){was} → {path.relative_to(REPO_ROOT)}")
    print("   every run from now on records template_ref=" + ref)
    return EXIT_OK


def _protocol_incompatibility(ref: str) -> tuple[int, int] | None:
    """Return (current, candidate) if adopting ``ref`` needs a newer sync protocol.

    A protocol bump lives in ``adapters/registry.toml`` (a platform path), so this
    is the signal that a governance-only sync is not enough — the platform/registry
    upgrade must be adopted first. Baseline is the installed manifest, else the
    repo's own current registry protocol.
    """
    installed = manifests.read_installed_manifest(REPO_ROOT)
    current = (
        installed.sync.protocol
        if installed is not None
        else (sync.read_registry_protocol(REPO_ROOT) or 0)
    )
    candidate = releases.read_sync_protocol_at_ref(REPO_ROOT, ref) or 0
    return (current, candidate) if candidate > current else None


def cmd_sync_preview(args: argparse.Namespace) -> int:
    try:
        releases.validate_previewable_ref(args.ref)
    except errors.LifecycleError as exc:
        print(f"❌ {exc}")
        return exc.exit_code
    if not releases.template_remote_configured(REPO_ROOT):
        print("❌ template remote not configured. Run `make template-remote-setup`.")
        return errors.EXIT_MISSING
    releases.fetch_template(REPO_ROOT)
    try:
        commit = releases.resolve_ref_commit(REPO_ROOT, args.ref)
    except errors.LifecycleError as exc:
        print(f"❌ {exc}")
        return exc.exit_code

    governance = sync.governance_paths(REPO_ROOT)
    gov_changes = sync.changed_paths_between(REPO_ROOT, "HEAD", args.ref, governance)
    print(
        f"🔍 Sync preview for {args.ref} ({commit[:12]}) — read-only, nothing written:"
    )
    print(f"   governance changes: {len(gov_changes)}")
    for _status, path in gov_changes:
        print(f"      · {path}")
    incompatible = _protocol_incompatibility(args.ref)
    if incompatible is not None:
        current, candidate = incompatible
        print(
            f"   ⛔ sync protocol {candidate} required, but this repo is at {current}. "
            "Adopt the platform (registry) upgrade before a governance-only sync."
        )
        return errors.EXIT_INCOMPATIBLE
    print(
        "   ✅ governance-only and protocol-compatible; safe to prepare a candidate "
        "(make harness-sync-branch)."
    )
    return EXIT_OK


def _regenerate_adapters(worktree: Path) -> bool:
    """Regenerate native adapter/skill views inside the candidate worktree."""
    result = subprocess.run(
        ["uv", "run", "python", "-m", "ml_python_base.skills_sync", "sync"],
        cwd=worktree,
        text=True,
        capture_output=True,
        check=False,
    )
    return result.returncode == 0


def cmd_sync_branch(args: argparse.Namespace) -> int:
    try:
        releases.validate_previewable_ref(args.ref)
    except errors.LifecycleError as exc:
        print(f"❌ {exc}")
        return exc.exit_code
    if not releases.template_remote_configured(REPO_ROOT):
        print("❌ template remote not configured. Run `make template-remote-setup`.")
        return errors.EXIT_MISSING
    if not sync.main_tree_clean(REPO_ROOT):
        print(
            "❌ Main working tree is not clean. Commit or stash before preparing a candidate."
        )
        return errors.EXIT_PRECONDITION
    releases.fetch_template(REPO_ROOT)
    try:
        commit = releases.resolve_ref_commit(REPO_ROOT, args.ref)
    except errors.LifecycleError as exc:
        print(f"❌ {exc}")
        return exc.exit_code

    governance = sync.governance_paths(REPO_ROOT)
    incompatible = _protocol_incompatibility(args.ref)
    if incompatible is not None:
        current, candidate = incompatible
        print(
            f"❌ {args.ref} needs sync protocol {candidate} but this repo is at "
            f"{current}. Adopt the platform (registry) upgrade first."
        )
        return errors.EXIT_INCOMPATIBLE

    worktree_path = sync.candidate_worktree_path(REPO_ROOT, args.ref)
    if worktree_path.exists():
        print(
            f"❌ Candidate worktree already exists: {worktree_path.relative_to(REPO_ROOT)}. "
            f"Remove it with `make harness-sync-clean REF={args.ref}`."
        )
        return errors.EXIT_PRECONDITION

    try:
        with locking.file_lock(REPO_ROOT / sync.WORKTREES_DIR / ".lock"):
            worktree = sync.create_candidate_worktree(REPO_ROOT, args.ref)
            try:
                applied = sync.apply_governance_sync(worktree, args.ref, governance)
                touched_forbidden = sync.forbidden_changes(
                    sync.worktree_changed_paths(worktree)
                )
                if touched_forbidden:
                    raise errors.LifecycleError(
                        "Governance sync unexpectedly changed forbidden paths: "
                        + ", ".join(touched_forbidden),
                        errors.EXIT_CONFLICT,
                    )
                regenerated = _regenerate_adapters(worktree)
                manifests.write_candidate_manifest(
                    worktree,
                    CandidateManifest(
                        repository=template_repository(),
                        ref=args.ref,
                        commit=commit,
                        branch=sync.candidate_branch(args.ref),
                        worktree=str(worktree),
                        created_at=_utc_now(),
                        governance_paths=applied,
                    ),
                )
            except BaseException:
                sync.remove_candidate_worktree(REPO_ROOT, args.ref)
                raise
    except errors.LifecycleError as exc:
        print(f"❌ {exc}")
        return exc.exit_code

    rel = worktree.relative_to(REPO_ROOT)
    print(f"✅ Candidate prepared in an isolated worktree (main untouched): {rel}")
    print(
        f"   ref {args.ref} ({commit[:12]})  branch {sync.candidate_branch(args.ref)}"
    )
    print(f"   governance paths applied: {len(applied)}")
    if not regenerated:
        print(
            "   ⚠️  adapter regeneration failed — run `make sync-skills` inside the worktree."
        )
    print(f"   Review:   git -C {rel} diff HEAD")
    print(f"   Clean up: make harness-sync-clean REF={args.ref}")
    return EXIT_OK


def cmd_sync_clean(args: argparse.Namespace) -> int:
    try:
        releases.validate_previewable_ref(args.ref)
    except errors.LifecycleError as exc:
        print(f"❌ {exc}")
        return exc.exit_code
    if not sync.candidate_worktree_path(REPO_ROOT, args.ref).exists():
        print(f"✅ No candidate worktree for {args.ref} (nothing to clean).")
        return EXIT_OK
    sync.remove_candidate_worktree(REPO_ROOT, args.ref)
    print(f"✅ Removed the candidate worktree and branch for {args.ref}.")
    return EXIT_OK


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)

    st = sub.add_parser("status", help="Show installed/latest/drift/compatibility.")
    st.set_defaults(func=cmd_status)

    sp = sub.add_parser("sync-preview", help="Read-only diff of a candidate release.")
    sp.add_argument("--ref", required=True)
    sp.set_defaults(func=cmd_sync_preview)

    sb = sub.add_parser(
        "sync-branch", help="Prepare a candidate in an isolated worktree."
    )
    sb.add_argument("--ref", required=True)
    sb.set_defaults(func=cmd_sync_branch)

    sc = sub.add_parser("sync-clean", help="Remove a candidate worktree and branch.")
    sc.add_argument("--ref", required=True)
    sc.set_defaults(func=cmd_sync_clean)

    ad = sub.add_parser(
        "adopt", help="Record a template release as the installed harness."
    )
    ad.add_argument("--ref", required=True, help="Release tag, e.g. v0.4.0")
    ad.add_argument("--channel", default="governance")
    ad.add_argument("--dry-run", action="store_true")
    ad.set_defaults(func=cmd_adopt)

    pr = sub.add_parser("proposal", help="Draft a versioned proposal from a run.")
    pr.add_argument("--run", required=True)
    pr.add_argument("--model", default=DEFAULT_MODEL)
    pr.add_argument("--dry-run", action="store_true")
    pr.add_argument("--api", default=DEFAULT_API)
    pr.add_argument(
        "--skip-reproduction",
        action="store_true",
        help="Draft from a single run without checking the problem repeats.",
    )
    pr.add_argument(
        "--force",
        action="store_true",
        help="Write the proposal even when the problem does not reproduce.",
    )
    pr.set_defaults(func=cmd_proposal)

    rp = sub.add_parser(
        "reproduce", help="Queue more runs under a run's exact condition."
    )
    rp.add_argument("--run", required=True)
    rp.add_argument("--reps", type=int, default=reproduction.MIN_SIBLINGS)
    rp.add_argument("--api", default=DEFAULT_API)
    rp.set_defaults(func=cmd_reproduce)

    pi = sub.add_parser("proposal-issue", help="Preview or file the public issue.")
    pi.add_argument("--proposal", required=True)
    pi.add_argument("--create", action="store_true")
    pi.add_argument("--dry-run", action="store_true")
    pi.set_defaults(func=cmd_proposal_issue)

    po = sub.add_parser(
        "proposal-outcome",
        help="Append a measured outcome (baseline vs candidate experiment).",
    )
    po.add_argument("--proposal", required=True)
    po.add_argument("--experiment", required=True)
    po.add_argument("--control", default="", help="Baseline arm label.")
    po.add_argument("--treatment", default="", help="Candidate arm label.")
    po.add_argument("--api", default=DEFAULT_API)
    po.add_argument("--dry-run", action="store_true")
    po.set_defaults(func=cmd_proposal_outcome)

    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        return int(args.func(args))
    except errors.LifecycleError as exc:
        print(f"❌ {exc}")
        return exc.exit_code


if __name__ == "__main__":
    raise SystemExit(main())

from __future__ import annotations

from celery import Celery

from harness_lab_app.config import get_settings

# Redis is broker-only: the `run` table is the single source of truth, so no
# result backend is configured (task_ignore_result).
celery_app = Celery("harness_lab", broker=get_settings().redis_url)
celery_app.conf.update(
    task_ignore_result=True,
    # Ack after the task finishes so a worker crash redelivers the run; the
    # task itself is idempotent (it skips runs that are no longer pending).
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    task_routes={"harness_lab_app.tasks.*": {"queue": "runs"}},
    imports=("harness_lab_app.tasks", "harness_lab_app.gameplay.tasks"),
)


# The run lanes (ADR-0082). `runs` is the lab's one lane: everything runs there
# one at a time, as ADR-0002 requires while a run may rewrite the lab's own
# tree (a skill ablation regenerates `.claude/skills`). `runs-parallel` is a
# second worker for runs that rewrite nothing shared — a model comparison
# launched "two at a time" alternates its runs between the two lanes.
RUN_QUEUE = "runs"
PARALLEL_RUN_QUEUE = "runs-parallel"
# Sandboxes (terminal, desktop, Play) are seconds of work a person is waiting
# on. On the run lane they queued behind a run of several hours, so the game a
# finished run built could not be played while another run was still going.
INTERACTIVE_QUEUE = "interactive"
RUN_QUEUES = (RUN_QUEUE, PARALLEL_RUN_QUEUE)


def enqueue_run(run_id: str, queue: str = RUN_QUEUE) -> None:
    """Publish a run execution task; raises if the broker is unreachable."""
    if queue not in RUN_QUEUES:
        raise ValueError(f"Unknown run queue: {queue}")
    celery_app.send_task(
        "harness_lab_app.tasks.execute_run",
        args=[run_id],
        queue=queue,
        retry=False,
    )


def enqueue_parallel_run(run_id: str) -> None:
    """Publish a run on the second lane (a parallel model comparison)."""
    enqueue_run(run_id, PARALLEL_RUN_QUEUE)


def enqueue_validation(run_id: str) -> None:
    """Publish an objective-validation task (runs in the worker, which owns the
    docker socket); raises if the broker is unreachable."""
    celery_app.send_task(
        "harness_lab_app.tasks.validate_run",
        args=[run_id],
        queue="runs",
        retry=False,
    )


def enqueue_gate_check(gate_check_id: str) -> None:
    """Publish a repository gate check (runs in the worker, which owns the
    docker socket); raises if the broker is unreachable."""
    celery_app.send_task(
        "harness_lab_app.tasks.gate_check_target",
        args=[gate_check_id],
        queue="runs",
        retry=False,
    )


def enqueue_case_dry_run(case_id: str) -> None:
    """Publish a case's dry run against its target's clean tree (worker-side)."""
    celery_app.send_task(
        "harness_lab_app.tasks.dry_run_case",
        args=[case_id],
        queue="runs",
        retry=False,
    )


def enqueue_experiment_audit(
    experiment_id: str, auditor_model: str | None = None
) -> None:
    """Publish the LLM reading of a finished experiment (runs in the worker)."""
    celery_app.send_task(
        "harness_lab_app.tasks.audit_experiment",
        args=[experiment_id, auditor_model],
        queue="runs",
        retry=False,
    )


def enqueue_compare_audit(run_ids: list[str], auditor_model: str | None = None) -> None:
    """Publish the LLM reading of an ad-hoc run comparison (runs in the worker)."""
    celery_app.send_task(
        "harness_lab_app.tasks.audit_comparison",
        args=[run_ids, auditor_model],
        queue="runs",
        retry=False,
    )


def enqueue_repository_audit(target_id: str, auditor_model: str | None = None) -> None:
    """Publish the LLM harness audit of a pinned repository (runs in the worker)."""
    celery_app.send_task(
        "harness_lab_app.tasks.audit_repository",
        args=[target_id, auditor_model],
        queue="runs",
        retry=False,
    )


def enqueue_audit(run_id: str, auditor_model: str | None = None) -> None:
    """Publish a qualitative-audit task (LLM call, runs in the worker); raises if
    the broker is unreachable."""
    celery_app.send_task(
        "harness_lab_app.tasks.audit_run",
        args=[run_id, auditor_model],
        queue="runs",
        retry=False,
    )


def enqueue_improve(
    run_id: str, model: str | None = None, strictness: str | None = None
) -> None:
    """Publish an improvement-synthesis task (LLM call, runs in the worker);
    raises if the broker is unreachable."""
    celery_app.send_task(
        "harness_lab_app.tasks.improve_run",
        args=[run_id, model, strictness],
        queue="runs",
        retry=False,
    )


def enqueue_adhoc_judge(run_id: str) -> None:
    """Publish an LLM-judge grading of an ad hoc run (ADR-0095).

    Interactive lane: one model call, and the operator is looking at the page.
    """
    celery_app.send_task(
        "harness_lab_app.tasks.judge_adhoc_run",
        args=[run_id],
        queue=INTERACTIVE_QUEUE,
        retry=False,
    )


def enqueue_adhoc_apply(run_id: str, undo: bool = False) -> None:
    """Publish an apply/undo of an ad hoc change (ADR-0095).

    On the interactive lane: it takes seconds and a person is waiting, and on
    the run lane it would queue behind a benchmark of several hours.
    """
    celery_app.send_task(
        "harness_lab_app.tasks.apply_adhoc_change",
        args=[run_id, undo],
        queue=INTERACTIVE_QUEUE,
        retry=False,
    )


def enqueue_sandbox_start(run_id: str, kind: str) -> None:
    """Publish a task to launch a validation sandbox (runs in the worker)."""
    celery_app.send_task(
        "harness_lab_app.tasks.start_sandbox",
        args=[run_id, kind],
        queue=INTERACTIVE_QUEUE,
        retry=False,
    )


def enqueue_sandbox_stop(run_id: str, kind: str) -> None:
    """Publish a task to stop + clean up a validation sandbox."""
    celery_app.send_task(
        "harness_lab_app.tasks.stop_sandbox",
        args=[run_id, kind],
        queue=INTERACTIVE_QUEUE,
        retry=False,
    )


def enqueue_sandbox_reconcile() -> None:
    """Publish the check of sandbox rows against real containers (worker-side:
    it needs the docker socket); raises if the broker is unreachable."""
    celery_app.send_task(
        "harness_lab_app.tasks.reconcile_sandboxes",
        queue=INTERACTIVE_QUEUE,
        retry=False,
    )


def enqueue_reconcile_runs() -> None:
    """Publish the stuck-run reconciliation the health panel's heal button asks
    for; raises if the broker is unreachable."""
    celery_app.send_task(
        "harness_lab_app.tasks.reconcile_runs",
        queue="runs",
        retry=False,
    )


def enqueue_build_runner_image() -> None:
    """Publish the runner-image build the health panel's heal button asks for.

    The API cannot build it itself: only the worker holds the docker socket
    (ADR-0002). Raises if the broker is unreachable."""
    celery_app.send_task(
        "harness_lab_app.tasks.build_runner_image",
        queue="runs",
        retry=False,
    )


def enqueue_native_cli(task: str, harness: str, **kwargs: str) -> None:
    """Publish a native-CLI connect/test task on the interactive lane (ADR-0094).

    A device login waits for a person for up to fifteen minutes; on a run lane
    it would hold every run behind it. Raises if the broker is unreachable.
    """
    if task not in {
        "connect_native_cli",
        "test_native_cli",
        "disconnect_native_cli",
        "remove_cli_api_key",
        "refresh_cli_models",
    }:
        raise ValueError(task)
    celery_app.send_task(
        f"harness_lab_app.tasks.{task}",
        args=[harness],
        kwargs=kwargs,
        queue=INTERACTIVE_QUEUE,
        retry=False,
    )


def enqueue_save_api_key(harness: str, drop: str) -> None:
    """Ask the worker, which alone may write the store, to collect a key.

    The message carries only the name of the 0600 drop file the API wrote
    (:func:`harness_lab_app.api_key_auth.write_drop`), never the key: a worker
    that does not know the task logs the whole message body.
    """
    celery_app.send_task(
        "harness_lab_app.tasks.save_cli_api_key",
        args=[harness],
        kwargs={"drop": drop},
        queue=INTERACTIVE_QUEUE,
        retry=False,
        ignore_result=True,
    )


def enqueue_container_cleanup(run_id: str) -> None:
    """Publish a container-teardown task after a run is deleted (worker owns the
    docker socket); raises if the broker is unreachable."""
    celery_app.send_task(
        "harness_lab_app.tasks.cleanup_run_container",
        args=[run_id],
        queue="runs",
        retry=False,
    )

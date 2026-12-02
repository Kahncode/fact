"""
The one place `fact.sdk` schedules an activity: from its `ActivitySpec` in `fact.core.activity_contract`.

Every step helper goes through `call_activity` (through `FactWorkflow._activity`), so no workflow or helper sets a
queue, timeout, heartbeat, retry or cancellation type by hand. A `workspace` activity goes to the queue its
`WorkspaceHandle` names (the runner machine that prepared it), and `prepare_workspace` before the run has a handle to its
pool's `runner-<pool>`, where any runner with a free slot takes it; a `control` one to the control queue. The heartbeat timeout is the framework's: the worker
heartbeats every running activity.
"""

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import (
        CONTROL_QUEUE,
        HEARTBEAT_TIMEOUT,
        PREPARE_WORKSPACE,
        ActivitySpec,
        Cancellation,
        Retry,
        past_cap_queue,
        runner_queue,
        spec_for,
    )
    from fact.core.types import WorkspaceHandle, WorkspaceSpec

_CANCELLATION: dict[Cancellation, workflow.ActivityCancellationType] = {
    "wait": workflow.ActivityCancellationType.WAIT_CANCELLATION_COMPLETED,
    "try": workflow.ActivityCancellationType.TRY_CANCEL,
}


def retry_policy(retry: Retry) -> RetryPolicy:
    return RetryPolicy(
        initial_interval=retry.initial_interval,
        maximum_interval=retry.maximum_interval,
        maximum_attempts=retry.maximum_attempts,
    )


def task_queue(  # noqa: PLR0913 - the queues are keyword-only
    name: str,
    spec: ActivitySpec,
    handle: WorkspaceHandle | None,
    pool: str | None = None,
    *,
    past_cap: bool = False,
    run_queue: str | None = None,
) -> str:
    """
    Return the control queue, or for a `workspace` activity the queue of the runner machine holding the workspace.

    Without a handle, `prepare_workspace` goes to `pool`'s queue: the runner that takes it returns its machine's. A
    light workspace (`past_cap`) goes to the pool's past-cap queue, which runners poll without a free slot. A run with
    its own runner (`run_queue`: a `github` pool's job) prepares on that runner's queue, light or not.
    """
    if spec.zone == "control":
        return CONTROL_QUEUE
    if handle is None and name == PREPARE_WORKSPACE and run_queue is not None:
        return run_queue
    if handle is None and name == PREPARE_WORKSPACE and pool is not None:
        return past_cap_queue(pool) if past_cap else runner_queue(pool)
    if handle is None:
        msg = f"{name} runs on the workspace: call `prepare` first"
        raise RuntimeError(msg)
    return handle.task_queue


async def call_activity[T](  # noqa: PLR0913 - the options are keyword-only
    name: str,
    arg: object,
    result_type: type[T],
    *,
    handle: WorkspaceHandle | None,
    pool: str | None = None,
    max_duration: timedelta | None = None,
    retry: Retry | None = None,
    run_queue: str | None = None,
) -> T:
    """
    Schedule activity `name` as its spec says and return its result; `max_duration` replaces the spec's default.

    `retry` replaces the spec's retry policy: a poll's slower fallback interval once webhooks wake it. `run_queue`: the
    queue of the run's own runner, where `prepare_workspace` goes (`task_queue`).

    The maximum duration bounds each attempt; with unlimited retries (`maximum_attempts` 0) it bounds them all, and
    the spec's `attempt_duration` (when set) each attempt.
    """
    spec = spec_for(name)
    duration = max_duration or spec.max_duration
    retry = retry or spec.retry
    return await workflow.execute_activity(
        name,
        arg,
        result_type=result_type,
        task_queue=task_queue(
            name, spec, handle, pool, past_cap=isinstance(arg, WorkspaceSpec) and arg.light, run_queue=run_queue
        ),
        start_to_close_timeout=spec.attempt_duration or duration,
        schedule_to_close_timeout=duration if retry.maximum_attempts == 0 else None,
        heartbeat_timeout=HEARTBEAT_TIMEOUT,
        retry_policy=retry_policy(retry),
        cancellation_type=_CANCELLATION[spec.cancellation],
    )

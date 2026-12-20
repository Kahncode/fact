"""
The one place `fact.sdk` schedules an activity: from its `ActivitySpec` in `fact.core.activity_contract`.

Every step helper goes through `call_activity` (through `FactWorkflow._activity`), so no workflow or helper sets a
queue, timeout, heartbeat, retry or cancellation type by hand. A `workspace` activity goes to the queue its
`WorkspaceHandle` names (the runner machine that prepared it), and `prepare_workspace` before the run has a handle to its
pool's `runner-<pool>`, where any runner with a free slot takes it; a `control` one to the control queue. The heartbeat timeout is the framework's: the worker
heartbeats every running activity.

In a dry run (`RunInput.dry`, `fact.core.dry_run`) an activity whose spec is `external` is never scheduled: the call
returns its stub result (`dry_stub`: None, an empty value, or the result model with its defaults), so a step that does
not know dry mode goes on as if it had run, having touched nothing outside the run.
"""

from datetime import timedelta
from typing import Any, cast, get_origin

from pydantic import BaseModel, ValidationError
from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import (
        CONTROL_QUEUE,
        PREPARE_CHAT,
        PREPARE_WORKSPACE,
        past_cap_queue,
        runner_queue,
    )
    from fact.core.activity_specs import HEARTBEAT_TIMEOUT, ActivitySpec, Cancellation, Retry, spec_for
    from fact.core.types import WorkspaceHandle, WorkspaceSpec

_CANCELLATION: dict[Cancellation, workflow.ActivityCancellationType] = {
    "wait": workflow.ActivityCancellationType.WAIT_CANCELLATION_COMPLETED,
    "try": workflow.ActivityCancellationType.TRY_CANCEL,
}


class NoDryStubError(TypeError):
    """An external activity whose result has no stub: its step must handle dry mode itself, before calling it."""


def dry_stub[T](name: str, result_type: type[T]) -> T:
    """
    Return the result a dry run's step gets instead of calling external activity `name`.

    None, an empty value (`0`, `""`, `False`, `[]`, `{}`), or the result model built from its defaults; a model with
    a required field has none (`NoDryStubError`).
    """
    origin = get_origin(result_type) or result_type
    if result_type is type(None):
        return cast("T", None)
    if origin in {int, str, bool, list, dict}:
        return cast("T", cast("Any", origin)())
    if isinstance(origin, type) and issubclass(origin, BaseModel):
        try:
            return cast("T", origin())
        except ValidationError as exc:
            msg = f"{name} is external and its result {origin.__name__} has required fields: skip it in a dry run"
            raise NoDryStubError(msg) from exc
    msg = f"{name} is external and its result {result_type!r} has no dry stub: skip it in a dry run"
    raise NoDryStubError(msg)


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
    its own runner (`run_queue`: a `github` pool's job) prepares on that runner's queue, light or not. `prepare_chat`,
    a chat's session prepared before its run, takes no slot: the pool's past-cap queue too.
    """
    if spec.zone == "control":
        return CONTROL_QUEUE
    if handle is None and name == PREPARE_CHAT and pool is not None:
        return past_cap_queue(pool)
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
    run_queue: str | None = None,
    dry: bool = False,
) -> T:
    """
    Schedule activity `name` as its spec says and return its result; `max_duration` replaces the spec's default.

    `run_queue`: the queue of the run's own runner, where `prepare_workspace` goes (`task_queue`). `dry`: the run is a
    dry run, so an `external` activity is not scheduled and its stub result returned (`dry_stub`).

    The maximum duration bounds each attempt; with unlimited retries (`maximum_attempts` 0) it bounds them all, and
    the spec's `attempt_duration` (when set) each attempt.
    """
    spec = spec_for(name)
    if dry and spec.external:
        workflow.logger.info("dry run: %s not called", name)
        return dry_stub(name, result_type)
    duration = max_duration or spec.max_duration
    retry = spec.retry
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

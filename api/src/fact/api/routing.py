"""
Route a start: ask the project's `route` hook which workflow the task's run takes.

See `docs/spec/workflow-routing.md`, Choosing a workflow.

`route` runs the framework workflow `fact.hook` (`fact.core.hooks`) on the project's workflow queue (`wf-<project>`,
`wf-_factory` for the factory project) in its namespace, with the task as a `TaskInfo` (`task_info`: the task as its
source read it, its parent from its mirror row, and what started the run), and waits at most `ROUTE_TIMEOUT`. It
answers the workflow's name and the build id of the version that answered, to which the run is then pinned, so routing
and running read the same `.fact/`. A raise in the hook, a result that is not a workflow of the version (both a
`HookError` the worker fails `fact.hook` with) or a timeout is a `RoutingError`; Temporal refusing the call is an
`RPCError`, raised as it is: no error of the project's.

A timeout has two causes, which `fact.hook`'s own history tells apart: a worker took it and answered late, the
runner's load (the check already saw the hook answer, and a hook is pure), or no worker ever took it (`unserved`), as
nothing runs the project's workflows. Neither is the project's error (`fact.api.route_start`). A runner's heartbeat
cannot tell: it says its process is up, not that it runs this project.
"""

import asyncio
import json
from dataclasses import dataclass
from datetime import timedelta

from fact.core.activity_contract import workflow_queue
from fact.core.hooks import HOOK_WORKFLOW, ROUTE, HookInput, HookOutput, RouteTrigger, TaskInfo
from fact.core.logging import get_logger
from fact.core.model_columns import new_id
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import is_internal, safe_key
from fact.core.tasks.github_fields import IDEA_LABEL, READY_LABEL
from fact.core.tasks.views import open_state
from fact.core.types import Task
from temporalio.api.enums.v1 import EventType
from temporalio.client import Client, WorkflowFailureError
from temporalio.common import PinnedVersioningOverride, WorkerDeploymentVersion
from temporalio.exceptions import ApplicationError
from temporalio.exceptions import TimeoutError as TemporalTimeoutError
from temporalio.service import RPCError

log = get_logger(__name__)

ROUTE_TIMEOUT = timedelta(seconds=10)  # how long a start waits for `route` (`fact.hook` takes tens of milliseconds)
HISTORY_TIMEOUT = timedelta(seconds=5)  # how long reading the history of a call that timed out may take
HOOK_ERROR = "HookError"  # the `ApplicationError` type `fact.hook` fails with when a hook cannot answer


class RoutingError(Exception):
    """
    The `route` hook gave no workflow: it raised, answered something else, or did not answer in time (`timeout`).

    `unserved`: it did not answer because no worker took the call, so it is no error of the project's. `build_id` is the version that answered, when the worker said (None for a timeout).
    """

    def __init__(
        self, message: str, *, timeout: bool = False, unserved: bool = False, build_id: str | None = None
    ) -> None:
        super().__init__(message)
        self.message = message
        self.timeout = timeout
        self.unserved = unserved
        self.build_id = build_id


@dataclass(frozen=True)
class Routed:
    """The workflow `route` chose and the build id of the version that answered: the run is pinned to it."""

    workflow: str
    build_id: str


def task_info(task: Task, row: MirroredTask | None, trigger: RouteTrigger, missing_deps: list[str]) -> TaskInfo:
    """Return what `route` knows of the task: as its source read it, its parent from its mirror row."""
    labels = {label.lower() for label in task.labels}
    internal = is_internal(task.key)
    state = open_state(
        closed=False,  # a closed task never starts
        needs_human=task.needs_human,
        running=False,  # a task with a run in progress never starts
        ready=internal or READY_LABEL in labels,  # an internal task is ready once created
        blocked_by=missing_deps,
        idea=IDEA_LABEL in labels,
    )
    return TaskInfo(
        key=task.key,
        source="internal" if internal else "github",
        title=task.title,
        body=task.body,
        labels=tuple(task.labels),
        type=task.type,
        complexity=task.complexity,
        priority=task.priority,
        state=state.value,
        parent=row.parent if row is not None else None,
        trigger=trigger,
    )


def pinned(project: str, build_id: str) -> PinnedVersioningOverride:
    """Pin a run to the version of the project's worker deployment (`wf-<project>`) that routed it."""
    return PinnedVersioningOverride(WorkerDeploymentVersion(deployment_name=workflow_queue(project), build_id=build_id))


async def route(client: Client, project: str, info: TaskInfo) -> Routed:
    """Call the project's `route` hook on its current version; a `RoutingError` when it gives no workflow."""
    spec = HookInput(hook=ROUTE, input=info.model_dump_json())
    hook_id = f"hook-{ROUTE}-{safe_key(info.key)}-{new_id()}"
    call = client.execute_workflow(
        HOOK_WORKFLOW,
        spec,
        id=hook_id,
        task_queue=workflow_queue(project),
        result_type=HookOutput,
        execution_timeout=ROUTE_TIMEOUT,
    )
    try:
        out = await asyncio.wait_for(call, ROUTE_TIMEOUT.total_seconds() + 1)
    except TimeoutError:
        raise await _timeout(client, hook_id) from None
    except WorkflowFailureError as exc:
        if isinstance(exc.cause, TemporalTimeoutError):
            raise await _timeout(client, hook_id) from exc
        raise _failed(exc) from exc
    try:
        workflow = json.loads(out.result)
    except ValueError:
        workflow = None
    if not isinstance(workflow, str) or not workflow:
        msg = f"route answered {out.result!r}, which names no workflow"
        raise RoutingError(msg, build_id=out.build_id)
    return Routed(workflow=workflow, build_id=out.build_id)


async def _timeout(client: Client, hook_id: str) -> RoutingError:
    """Say why the call timed out: no worker took it, or the hook was too slow."""
    seconds = int(ROUTE_TIMEOUT.total_seconds())
    if not await _taken(client, hook_id):
        return RoutingError(f"nothing ran the project's `route` hook within {seconds} s", timeout=True, unserved=True)
    msg = f"the project's runner took longer than {seconds} s to answer its `route` hook. Try again in a few minutes."
    return RoutingError(msg, timeout=True)


async def _taken(client: Client, hook_id: str) -> bool:
    """Return whether a worker ever took a task of the `fact.hook` call; True when Temporal does not say."""
    try:
        async for event in client.get_workflow_handle(hook_id).fetch_history_events(rpc_timeout=HISTORY_TIMEOUT):
            if event.event_type == EventType.EVENT_TYPE_WORKFLOW_TASK_STARTED:
                return True
    except RPCError as exc:
        log.warning("route_history_unreadable", workflow_id=hook_id, error=str(exc))
        return True
    return False


def _failed(exc: WorkflowFailureError) -> RoutingError:
    """Say why `fact.hook` failed: the hook's error (with the build id of the version that answered)."""
    cause = exc.cause
    if isinstance(cause, ApplicationError):
        build = cause.details[0] if cause.type == HOOK_ERROR and cause.details else None
        return RoutingError(cause.message, build_id=build if isinstance(build, str) else None)
    return RoutingError(str(cause or exc))

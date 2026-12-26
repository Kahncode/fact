"""
The activity workers of one project version: each activity on the queue of its zone, heartbeating, versioned.

Every registered activity needs an `ActivitySpec` in `fact.core.activity_contract` (`by_zone` raises otherwise). A
`control` activity runs on the control queue (any runner of the project's); a `workspace` one on the queue of the runner
machine its run's handle names (`runner-<pool>-<machine id>`), and `prepare_workspace` also on its pool's queue
(`runner-<pool>`), which the runner polls only while it has a free slot (`slots.py`), and on its past-cap queue
(`past-cap-<pool>`), which it polls always. Every worker joins the project's
worker deployment version (`deployments.py`), so a run pinned to that version runs its activities on workers of the
same factory build as its workflow. Every activity runs inside `RequestIdInterceptor` (its request id, on its log lines
and its API calls, `fact.worker.request_ids`), `HeartbeatInterceptor`, `RunScopeInterceptor` (its run, the
acting run of its run-scoped credentials, `fact.worker.run_scope`) and `ErrorReportInterceptor` (an exception escaping
it to Sentry, `fact.worker.error_reports`).

How many runs go at once is up to the runner pool's free slots and its `max_concurrent_runs`, if it has one, which the
scheduler and `POST /runs` enforce; how many workspaces one runner holds, its slots. Each run's workspace steps run one after another.
"""

from collections.abc import Callable, Sequence
from typing import Any

from fact.core.activity_contract import CONTROL_QUEUE, PREPARE_CHAT, PREPARE_WORKSPACE
from fact.core.activity_specs import Zone, spec_for
from fact.worker.deployments import deployment_config
from fact.worker.error_reports import ErrorReportInterceptor
from fact.worker.heartbeats import HEARTBEAT_THROTTLE, HeartbeatInterceptor
from fact.worker.loader import ProjectWorkflows
from fact.worker.request_ids import RequestIdInterceptor
from fact.worker.run_scope import RunScopeInterceptor
from fact.worker.slots import SlotGate, Slots
from temporalio import activity
from temporalio.client import Client
from temporalio.worker import FixedSizeSlotSupplier, Worker, WorkerTuner

type Activity = Callable[..., Any]


def activity_name(fn: Activity) -> str:
    """Return the name `fn` is registered under (its `@activity.defn` name)."""
    name = activity._Definition.must_from_callable(fn).name  # noqa: SLF001 - Temporal has no public accessor
    if name is None:
        msg = f"{fn!r} is a dynamic activity: each of fact's has a name"
        raise ValueError(msg)
    return name


def by_zone(activities: Sequence[Activity]) -> dict[Zone, list[Activity]]:
    """Split activities by the zone their spec names; raise `UnknownActivityError` for one with no spec."""
    zones: dict[Zone, list[Activity]] = {"control": [], "workspace": []}
    for fn in activities:
        zones[spec_for(activity_name(fn)).zone].append(fn)
    return zones


def pool_tuner(slots: Slots) -> WorkerTuner:
    """Poll the pool's queue only while the runner has a free slot (`slots.SlotGate`)."""
    fixed = FixedSizeSlotSupplier(1)  # the worker runs activities only: these are never used
    return WorkerTuner.create_composite(
        workflow_supplier=fixed,
        activity_supplier=SlotGate(slots),
        local_activity_supplier=fixed,
        nexus_supplier=fixed,
    )


def activity_workers(  # noqa: PLR0913 - the queues are keyword-only
    client: Client,
    project: ProjectWorkflows,
    activities: Sequence[Activity],
    *,
    control: bool = True,
    workspace_queue: str | None = None,
    pool_queue: str | None = None,
    slots: Slots | None = None,
    past_cap_queue: str | None = None,
) -> list[Worker]:
    """
    Return the activity workers of `project`'s version, each joining its deployment version.

    `control`: the control activities on the control queue of the project's namespace. `workspace_queue`: every workspace
    activity on the runner machine's queue; `pool_queue`: `prepare_workspace` alone on its pool's queue, polled only
    while `slots` has one free (the runner's); `past_cap_queue`: `prepare_workspace` alone again, on the pool's
    past-cap queue, polled whatever the slots (a light workspace a person waits on), with `prepare_chat` (a chat's
    session prepared while the person types, `fact.core.prepared_sessions`).
    """
    zones = by_zone(activities)
    common: dict[str, Any] = {
        "deployment_config": deployment_config(project),
        "interceptors": [
            RequestIdInterceptor(),
            HeartbeatInterceptor(),
            RunScopeInterceptor(project.project),
            ErrorReportInterceptor(project.project),
        ],
        # an agent step's phase reaches the server when it changes (`heartbeats.beat_now`), not a minute later
        "max_heartbeat_throttle_interval": HEARTBEAT_THROTTLE,
    }
    workers: list[Worker] = []
    if control and zones["control"]:
        workers.append(Worker(client, activities=zones["control"], task_queue=CONTROL_QUEUE, **common))
    if workspace_queue is not None and zones["workspace"]:
        workers.append(Worker(client, activities=zones["workspace"], task_queue=workspace_queue, **common))
    prepare = [fn for fn in zones["workspace"] if activity_name(fn) == PREPARE_WORKSPACE]
    if pool_queue is not None and prepare:
        tuner = {} if slots is None else {"tuner": pool_tuner(slots)}
        workers.append(Worker(client, activities=prepare, task_queue=pool_queue, **common, **tuner))
    chat = [fn for fn in zones["workspace"] if activity_name(fn) == PREPARE_CHAT]  # a chat prepared ahead: no slot
    if past_cap_queue is not None and prepare + chat:
        workers.append(Worker(client, activities=prepare + chat, task_queue=past_cap_queue, **common))
    return workers

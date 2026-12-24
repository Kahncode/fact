"""
Terminate each open Temporal workflow no run row holds: the factory database was restored older than Temporal.

The factory database is the record and Temporal is derived from it (`docs/spec/operations.md`, Backup and recovery).
Once per sync pass, Temporal's open workflows started over `GRACE` ago are listed (a visibility query on each registered
project's namespace, `fact.core.temporal_namespaces`), and each whose workflow id is in no `runs` row is terminated with reason `ORPHAN`: no run of the factory
would ever be recorded for it, and its task, if still ready, is the scheduler's again. A start reserves its run row
before it reaches Temporal, so a workflow of a run always has its row; the grace covers visibility's lag. The
`fire_schedule` workflows Temporal starts have no run row and are never terminated. A listing that fails changes nothing in that
namespace.
"""

from collections.abc import Collection
from datetime import UTC, datetime

from fact.api.sync.closed_runs import GRACE
from fact.api.temporal import connect_temporal
from fact.core.activity_contract import FIRE_SCHEDULE
from fact.core.logging import get_logger
from fact.core.models import Project, Run
from fact.core.temporal_namespaces import namespaces
from fastapi import HTTPException
from sqlalchemy import select
from starlette.datastructures import State
from temporalio.client import Client
from temporalio.service import RPCError

log = get_logger(__name__)

ORPHAN = "orphan: no run in the factory database"
BATCH = 500  # workflow ids looked up in the runs table at once


async def terminate_orphans(state: State, now: datetime, skip: Collection[str] = ()) -> list[str]:
    """
    Terminate the open workflows over `GRACE` old (at `now`) with no run row; return their ids.

    In the namespace of every project not in `skip`.
    """
    async with state.sessions() as session:
        projects = list(await session.scalars(select(Project.name).where(Project.name.not_in(skip))))
    terminated: list[str] = []
    for namespace in namespaces(projects):
        terminated += await _terminate_in(state, namespace, now)
    return terminated


async def _terminate_in(state: State, namespace: str, now: datetime) -> list[str]:
    """Terminate the orphans of one namespace; return their workflow ids."""
    try:
        client = await connect_temporal(state.temporal, namespace)
        open_ids = await _open_workflows(client, now)
    except (HTTPException, RPCError) as exc:
        log.warning("workflow_orphans_skipped", namespace=namespace, error=str(getattr(exc, "detail", exc)))
        return []
    terminated: list[str] = []
    for workflow_id in await _without_run(state, open_ids):
        try:
            await client.get_workflow_handle(workflow_id).terminate(reason=ORPHAN)
        except RPCError as exc:  # closed meanwhile, or refused: the next pass looks again
            log.warning("workflow_orphan_terminate_failed", workflow_id=workflow_id, error=str(exc))
            continue
        log.info("workflow_orphan_terminated", workflow_id=workflow_id, reason=ORPHAN)
        terminated.append(workflow_id)
    return terminated


async def _open_workflows(client: Client, now: datetime) -> list[str]:
    """Return the ids of the running workflows started before `now - GRACE`, `fire_schedule`'s left out."""
    started_before = (now - GRACE).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    query = f"ExecutionStatus = 'Running' AND StartTime < '{started_before}' AND WorkflowType != '{FIRE_SCHEDULE}'"
    return [
        execution.id
        async for execution in client.list_workflows(query)
        if execution.workflow_type != FIRE_SCHEDULE  # a scheduled task's fire, whatever the query matched
    ]


async def _without_run(state: State, workflow_ids: list[str]) -> list[str]:
    """Return the workflow ids no run row holds, in the order given."""
    held: set[str] = set()
    async with state.sessions() as session:
        for start in range(0, len(workflow_ids), BATCH):
            batch = workflow_ids[start : start + BATCH]
            held.update(await session.scalars(select(Run.workflow_id).where(Run.workflow_id.in_(batch))))
    return [workflow_id for workflow_id in workflow_ids if workflow_id not in held]

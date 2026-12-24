"""
A scheduled start's `route` call that a worker took and did not answer in time: kept, its answer read on a later pass.

See `docs/spec/workflow-routing.md`, When routing fails.

The call is recorded on the task's mirror row (`route_call_id`, `route_call_build`, `route_called_at`), as any API
process may run the next pass. `scheduled_route` then reads that call instead of calling the hook again:

- it answered: the task starts, pinned to the version that answered;
- it still runs: the start is put off again (a `RoutingError` with `kept`);
- it failed: a routing error, as a hook that raised;
- the project's current version changed since the call, or the call ended with no answer (its time ran out, it was
  terminated, Temporal no longer has it): it is dropped and the hook called again.

The record is cleared once the call is used, failed or dropped. While Temporal cannot be asked it stays.
"""

from fact.api.routing import KeptCall, Routed, RoutingError, current_build, end_call, failed, route, routed
from fact.core.hooks import HookOutput, TaskInfo
from fact.core.logging import get_logger
from fact.core.task_mirror_models import MirroredTask
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.client import Client, WorkflowExecutionStatus, WorkflowFailureError
from temporalio.service import RPCError, RPCStatusCode

log = get_logger(__name__)

# how a call ends when the hook itself neither answered nor raised
NO_ANSWER = frozenset({
    WorkflowExecutionStatus.TIMED_OUT,
    WorkflowExecutionStatus.TERMINATED,
    WorkflowExecutionStatus.CANCELED,
})  # fmt: skip


def _recorded(row: MirroredTask) -> KeptCall | None:
    if row.route_call_id is None or row.route_called_at is None:
        return None
    return KeptCall(row.route_call_id, row.route_call_build, row.route_called_at)


def _record(row: MirroredTask, call: KeptCall) -> None:
    row.route_call_id, row.route_call_build, row.route_called_at = call.workflow_id, call.build_id, call.called_at


def forget(row: MirroredTask) -> None:
    """Clear the task's recorded call; the caller commits."""
    row.route_call_id, row.route_call_build, row.route_called_at = None, None, None


async def scheduled_route(
    session: AsyncSession, client: Client, project: str, row: MirroredTask, info: TaskInfo
) -> Routed:
    """
    Return the answer of the task's recorded call, else call `route`, recording the call when it is only slow.

    A used call's record is cleared in the session, which the start commits with its run, so a start refused in between
    reads the answer again.
    """
    if (call := _recorded(row)) is not None:
        try:
            answer = await _answer(client, project, call)
        except RoutingError as exc:
            if exc.kept is None:  # it failed: once the task's hold is released, the hook is called again
                forget(row)
                await session.commit()
            raise
        forget(row)
        if answer is not None:
            return answer
        await session.commit()
    try:
        return await route(client, project, info, keep=True)
    except RoutingError as exc:
        if exc.kept is not None:
            _record(row, exc.kept)
            await session.commit()
        raise


async def _answer(client: Client, project: str, call: KeptCall) -> Routed | None:
    """Read a recorded call: its answer, None when it is dropped, a `RoutingError` when it failed or still runs."""
    if await current_build(client, project) != call.build_id:
        log.info("route_call_dropped", workflow_id=call.workflow_id, reason="another version is current")
        await end_call(client, call.workflow_id)  # an open call would keep its old version draining
        return None
    handle = client.get_workflow_handle(call.workflow_id, result_type=HookOutput)
    try:
        status = (await handle.describe()).status
    except RPCError as exc:
        if exc.status != RPCStatusCode.NOT_FOUND:
            raise
        log.info("route_call_dropped", workflow_id=call.workflow_id, reason="Temporal does not have it")
        return None
    if status == WorkflowExecutionStatus.RUNNING:
        msg = "the project's runner has not answered its `route` hook yet"
        raise RoutingError(msg, timeout=True, kept=call)
    if status in NO_ANSWER:
        log.info("route_call_dropped", workflow_id=call.workflow_id, reason=f"it ended {status}")
        return None
    try:
        return routed(await handle.result())
    except WorkflowFailureError as exc:
        raise failed(exc) from exc

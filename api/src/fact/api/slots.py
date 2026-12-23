"""
The runs' slots in their runner pools (`scheduling.md`, Run queue): what a pool's `max_concurrent_runs` counts.

A run holds a slot from its start (`runs.holds_slot`), a restart from its first grant, until a long wait gives it back (`POST /runs/{id}/slot` with
`ask: false`, from `fact.sdk.slots`). Once the wait ends with work to do the run asks for one (`ask: true`): its row
gets `wants_slot_at`, and `start_next` grants the pool's oldest such run (`grant`: the `slot_granted` signal, then the
row) before it starts any new task. A run ending gives its slot back (`PATCH /runs/{id}` to `finished`, `clear`), and
the task sync pass frees whatever an ended run still holds (`free_ended`: a forced stop, a lost update).
"""

from fact.api import capacity
from fact.api.temporal import run_client
from fact.core.enums import RunStatus
from fact.core.gates import SLOT_GRANTED
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.models import Run
from fact.core.scheduler import SlotRequest
from fastapi import HTTPException
from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State
from temporalio.service import RPCError

log = get_logger(__name__)


def clear(run: Run) -> None:
    """Mark the run as holding no slot and asking for none (it ended)."""
    run.holds_slot = False
    run.wants_slot_at = None


async def grant(state: State, request: SlotRequest, pool: str) -> str:
    """
    Give the run asking for a slot one: signal its workflow, then mark its row; why it could not, or "" once granted.

    The signal goes first: a row marked for a workflow that never heard would hold the slot and leave the run waiting.
    A grant whose row write fails is sent again by the next `start_next`; the workflow ignores a grant it did not ask
    for. The row is marked only while it holds the request the signal answered: a run that withdrew it meanwhile, and
    maybe asked again (a held restart), would wait for a signal nobody sends.

    A restart takes one of the free slots the runners of `pool` advertise, as a new task does.
    """
    async with state.sessions() as session:
        run = await session.get(Run, request.run_id)
        if run is None or run.wants_slot_at is None or run.holds_slot or run.status == RunStatus.FINISHED:
            return "no longer asks for a slot"
        try:
            client = await run_client(state.temporal, session, state.settings, run)  # its project's namespace
            await client.get_workflow_handle(run.workflow_id).signal(SLOT_GRANTED)
        except (HTTPException, RPCError) as exc:
            detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
            log.warning("slot_grant_failed", run_id=run.id, error=detail)
            return f"cannot signal its workflow: {detail}"
        answered = update(Run).where(Run.id == run.id, Run.wants_slot_at == run.wants_slot_at)
        marked = await session.execute(answered.values(holds_slot=True, wants_slot_at=None))
        await session.commit()
        if marked.rowcount == 0:  # type: ignore[attr-defined]
            return "withdrew its request for a slot"
        if request.restart:
            await capacity.take(session, pool, utcnow())
    log.info("slot_granted", run_id=request.run_id, project=request.project, task_key=request.task_key)
    return ""


async def free_ended(session: AsyncSession) -> list[str]:
    """Free the slot (or the request) an ended run still holds; return those runs' ids. The caller commits."""
    query = select(Run).where(
        Run.status == RunStatus.FINISHED, or_(Run.holds_slot.is_(True), Run.wants_slot_at.is_not(None))
    )
    runs = list((await session.scalars(query)).all())
    for run in runs:
        clear(run)
    if runs:
        log.info("ended_runs_slots_freed", runs=[r.id for r in runs])
    return [r.id for r in runs]

"""
What work of a project waits for usage: paused harnesses alone hold it (`docs/spec/project-problems.md`, case 8).

A run asking for a slot, or a ready task that would start, waits for it when no pool of the project it may take can give
it one, and paused harnesses are all that pauses each (`fact.core.pool_choice.pauses_of`). A pool a person or fact paused
is its own problem. Nothing is read while no harness is paused, and then only what one pass of `start_next` reads: the
slot requests, and the first tasks held so (`fact.api.candidates.waiting_tasks`).
"""

from collections.abc import Callable, Sequence

from fact.api.candidates import waiting_tasks
from fact.api.pools import Member
from fact.api.project_problem_model import UsageWait
from fact.api.run_counts import slot_requests
from fact.core.harness_needs import Needs
from fact.core.harness_pauses import HarnessesPaused
from fact.core.pool_choice import pauses_of, usable
from fact.core.pool_pause import PoolPause
from fact.core.scheduler import PoolLoad, ReadyTask
from fact.core.settings import Settings
from sqlalchemy.ext.asyncio import AsyncSession


def _held(
    pools: Sequence[PoolLoad], needs: Needs, held_by: Callable[[PoolPause], bool] | None = None, *, kept: bool = False
) -> list[HarnessesPaused]:
    """Return what holds the work in each pool it may take; empty unless it is paused harnesses alone."""
    found = pauses_of(pools, needs, held_by or (lambda _: True), kept=kept)
    by_harness = [pause for pause in found.pauses if isinstance(pause, HarnessesPaused)]
    return by_harness if not found.can_give and len(by_harness) == len(found.pauses) else []


async def usage_wait(
    settings: Settings, session: AsyncSession, member: Member, loads: Sequence[PoolLoad]
) -> UsageWait | None:
    """Return what the project's work waits for, of its pools' `loads`; None when none waits for usage."""
    if not any(load.harness_pauses for load in loads):
        return None
    holding: list[HarnessesPaused] = []
    for request in await slot_requests(session, [member.project]):
        if not member.budget_holds(request):
            pools = usable(loads, built_in=request.built_in, kept=request.kept_pool)
            holding += _held(pools, request.needs, request.held_by, kept=request.kept_pool is not None)

    def waits(task: ReadyTask) -> bool:
        return bool(_held(loads, task.needs))

    for task in await waiting_tasks(settings, session, member, waits):
        holding += _held(loads, task.needs)
    if not holding:
        return None
    named = {(each.pool, each.harness): each for pause in holding for each in pause.harnesses}
    return UsageWait(
        harnesses=tuple(each for _, each in sorted(named.items())),
        until=min(pause.paused_until for pause in holding),
    )

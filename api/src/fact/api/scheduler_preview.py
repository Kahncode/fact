"""
What `start_next` would do, without doing it: `fact scheduler status`, the Tasks page's queue and Home read the same one.

Each project's first `fact.api.candidates.PREVIEWED` ready tasks in start order, with the pool each would run on or why
it waits, how many more it has, each pool's load and the runs asking for a slot. It reads the mirror and the runners'
last heartbeats, never GitHub, and costs the same however many tasks are ready. The background run a kept start would go
to is planned by the same rule as `start_next` (`BackgroundTurn`), and looked for only where that turn comes among the
tasks read.
"""

from fact.api.background_waiting import next_background
from fact.api.candidates import due_waiting, ready_tasks
from fact.api.pools import Member, members
from fact.api.run_counts import background_turn
from fact.core.scheduler import (
    KEPT_EVERY,
    BackgroundTurn,
    Hold,
    PlannedBackground,
    PlannedRequest,
    PlannedTask,
    PoolLoad,
    ProjectLoad,
    ReadyTasks,
)
from fact.core.settings import Settings
from fact.core.start_queue import queue
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

# what only delays a task the scheduler would start: it stays in the queue, in its order
WAITING_TURN = frozenset({None, Hold.CAP, Hold.RUNNERS})


class SchedulerPreview(BaseModel):
    # the runs asking for a slot, oldest first: `start_next` grants them before it starts any task
    requests: list[PlannedRequest] = Field(default_factory=list)
    tasks: list[PlannedTask] = Field(default_factory=list)  # in the order `start_next` would start them
    # the background runs given the start kept for one, each saying the task it goes before
    background: list[PlannedBackground] = Field(default_factory=list)
    # each runner pool's priority, cap, runs and connected runners (`hold`: why they take none)
    pools: list[PoolLoad] = Field(default_factory=list)
    projects: list[ProjectLoad] = Field(
        default_factory=list
    )  # each project's active runs, and its ready tasks not here


async def _turns(
    settings: Settings, session: AsyncSession, found: list[Member], ready: ReadyTasks
) -> dict[str, BackgroundTurn]:
    """Return the turn of each project of `found` whose kept start comes among its tasks and has a run to go to."""
    turns: dict[str, BackgroundTurn] = {}
    for member in found:
        startable = sum(t.project == member.project and t.hold is None for t in ready.tasks)
        if not startable:
            continue
        turn = await background_turn(session, member.project)
        if turn.going or turn.tasks_since + startable < KEPT_EVERY:
            continue
        run = await next_background(session, member.project, settings.concurrency.max_failed_runs)
        if run is not None:
            due = await due_waiting(settings, session, member)
            turns[member.project] = turn.model_copy(update={"run": run, "due": due})
    return turns


async def preview(
    settings: Settings, session: AsyncSession, found: list[Member] | None = None, *, background: bool = True
) -> SchedulerPreview:
    """
    Say what `start_next` would do in the projects of `found` (None: every one).

    `background` False leaves the kept starts out, for a caller that only counts tasks.
    """
    found = await members(settings, session) if found is None else found
    ready = await ready_tasks(settings, session, found)
    if background:
        ready = ready.model_copy(update={"turns": await _turns(settings, session, found, ready)})
    planned = queue(ready)
    return SchedulerPreview(
        requests=planned.requests,
        tasks=planned.tasks,
        background=planned.background,
        pools=ready.pools,
        projects=ready.projects,
    )

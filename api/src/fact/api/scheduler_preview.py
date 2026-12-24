"""
What `start_next` would do, without doing it: `fact scheduler status`, the Tasks page's queue and Home read the same one.

Each project's first `fact.api.candidates.PREVIEWED` ready tasks in start order, with the pool each would run on or why
it waits, how many more it has, each pool's load and the runs asking for a slot. It reads the mirror and the runners'
last heartbeats, never GitHub, and costs the same however many tasks are ready.
"""

from fact.api.candidates import ready_tasks
from fact.api.pools import Member
from fact.core.scheduler import Hold, PlannedRequest, PlannedTask, PoolLoad, ProjectLoad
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
    # each runner pool's priority, cap, runs and connected runners (`hold`: why they take none)
    pools: list[PoolLoad] = Field(default_factory=list)
    projects: list[ProjectLoad] = Field(
        default_factory=list
    )  # each project's active runs, and its ready tasks not here


async def preview(settings: Settings, session: AsyncSession, found: list[Member] | None = None) -> SchedulerPreview:
    """Say what `start_next` would do in the projects of `found` (None: every one)."""
    ready = await ready_tasks(settings, session, found)
    requests, tasks = queue(ready)
    return SchedulerPreview(requests=requests, tasks=tasks, pools=ready.pools, projects=ready.projects)

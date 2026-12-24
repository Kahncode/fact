"""
What `start_next` (`fact.api.scheduler`) would do now, for `fact scheduler status`, the task queue and the project page.

The same candidates in start order, each with the pool it would run on or why it waits, and each pool's load; it never
calls GitHub.
"""

from fact.api.candidates import ready_tasks
from fact.core.scheduler import PlannedRequest, PlannedTask, PoolLoad, ProjectLoad
from fact.core.start_queue import queue
from pydantic import BaseModel, Field
from starlette.datastructures import State


class SchedulerPreview(BaseModel):
    # the runs asking for a slot, oldest first: `start_next` grants them before it starts any task
    requests: list[PlannedRequest] = Field(default_factory=list)
    tasks: list[PlannedTask] = Field(default_factory=list)  # in the order `start_next` would start them
    # each runner pool's priority, cap, runs and connected runners (`hold`: why they take none)
    pools: list[PoolLoad] = Field(default_factory=list)
    projects: list[ProjectLoad] = Field(default_factory=list)  # each project's active runs


async def preview(state: State) -> SchedulerPreview:
    """Say what `start_next` would do, from the mirror and the runners' last heartbeats."""
    async with state.sessions() as session:
        ready = await ready_tasks(state.settings, session)
    requests, tasks = queue(ready)
    return SchedulerPreview(requests=requests, tasks=tasks, pools=ready.pools, projects=ready.projects)

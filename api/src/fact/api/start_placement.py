"""
Where a start's run goes, once its workflow is known: the chat's choice it runs on, then a pool with its harnesses.

The needs are those of the version that routed the task, else of the project's newest (`fact.api.version_needs`). When no
pool has the harnesses the run needs (`docs/spec/runner-pools.md`, A run goes to a pool that has its harnesses):

- the scheduler's start, a scoring or benchmark run's too, is refused (409), as when no pool has a free slot; the workflow `route` chose is kept, so the
  task says what it waits for and is not routed again until it or the project's version changes;
- a person's start waits: its run starts holding no slot and asks for one, which `start_next` grants once a pool fits;
- a person's start kept to one pool waits the same way while that pool is paused or has no runner (`must_wait`);
- a chat, whose person waits on it, is refused (409) with the missing harness.
"""

from dataclasses import dataclass
from typing import Any

from fact.api.chat_choices import start_pick
from fact.api.routing import Routed
from fact.api.run_start import FoundTask, workflow_type
from fact.api.start_options import StartOptions
from fact.api.start_pools import must_wait, pick_start
from fact.api.version_needs import RunVersion, remember_route, workflow_needs
from fact.core.models import Project
from fact.core.pools import RunnerPoolSettings
from fact.core.scheduler import PoolLoad
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class Placement:
    """Where a start's run goes."""

    pool: RunnerPoolSettings
    waits: bool  # it holds no slot yet: a restart, no pool has its harnesses, or the one it keeps to takes none now
    picked: dict[str, Any]  # the `RunInput` fields of the chat's pick
    choice: str | None  # the choice the chat runs on (`runs.choice`), None when it offers none


async def place(
    session: AsyncSession, found: FoundTask, loads: list[PoolLoad], options: StartOptions, routed: Routed | None
) -> Placement:
    """Return where the start's run goes, of the pools its project's `loads` say; 409 when it cannot start now."""
    project = await session.scalar(select(Project).where(Project.name == found.ref.name))
    if project is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Project {found.ref.name} is not in the database")
    version = RunVersion(project.id, found.built_in, routed.build_id if routed is not None else None)
    known = await workflow_needs(session, version, workflow_type(found))
    chat = await start_pick(session, project, known, found.check.task.key, options.choice, loads)
    within_cap = options.body.scheduled or options.dry is not None
    pool, refused = pick_start(found, loads, chat.needs, within_cap=within_cap, prepared=options.prepared)
    if refused and (within_cap or options.plan):
        if within_cap and routed is not None:
            key = found.check.task.key
            await session.rollback()  # an answer `kept_routes` holds is still to use
            await remember_route(session, key, routed)
        raise HTTPException(status.HTTP_409_CONFLICT, refused)
    waits = options.restart or bool(refused) or (options.dry is None and must_wait(found, loads, chat.needs))
    return Placement(pool=pool, waits=waits, picked=chat.fields, choice=chat.choice)

"""
The runner pools as the scheduler sees them: which registered projects name each pool, and its load against its cap.

A pool is a factory resource (`Settings.pools`); a project names the one it runs on (`runner_pool` in its
`.fact/project.yaml`, read from its checkout or its home on GitHub). Every active run (queued, running or waiting) of
a pool's projects counts against its `max_concurrent_runs`. A project whose config cannot be read is on the default
pool; one naming a pool the factory settings do not define is on none, its tasks held `incompatible`.
"""

import asyncio
from dataclasses import dataclass

from fact.api.project_home import HomeError, project_settings
from fact.api.projects import paused_projects, registered
from fact.api.run_counts import active_by_project
from fact.core.generations import refused_incompatible
from fact.core.logging import get_logger
from fact.core.pools import DEFAULT_POOL
from fact.core.project_config import ConfigError, incompatible, project_pool
from fact.core.scheduler import PoolLoad, ProjectLoad
from fact.core.settings import ProjectRef, Settings
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)


@dataclass(frozen=True)
class Member:
    """A project as its runner pool's scheduler sees it: the pool it names, and why it runs nothing, if it does not."""

    project: str
    pool: str = DEFAULT_POOL
    incompatible: str = ""
    paused: bool = False  # the scheduler starts none of its tasks


async def read_member(settings: Settings, ref: ProjectRef, *, paused: bool = False) -> Member:
    """Read the pool the project names from its `.fact/project.yaml` (the default pool when it cannot be read)."""
    try:
        config = await project_settings(settings, ref)
    except HomeError as exc:
        log.warning("scheduler_skipped_project", project=ref.name, error=str(exc))
        return Member(ref.name, paused=paused)
    try:
        project_pool(config, settings)
    except ConfigError as exc:
        return Member(ref.name, config.runner_pool, str(exc), paused)
    refused = incompatible(config) or refused_incompatible(settings.data_dir, ref.name)
    return Member(ref.name, config.runner_pool, refused, paused)


async def members(settings: Settings, session: AsyncSession) -> list[Member]:
    """Every registered project with the pool it names."""
    paused, refs = await paused_projects(session), await registered(session)
    return list(await asyncio.gather(*(read_member(settings, ref, paused=ref.name in paused) for ref in refs)))


def in_pool(found: list[Member], pool: str) -> list[Member]:
    """Return the projects naming `pool` (a pool the factory settings do not define has no `start_next`)."""
    return [m for m in found if m.pool == pool]


def loads(settings: Settings, found: list[Member], active: dict[str, int]) -> tuple[list[PoolLoad], list[ProjectLoad]]:
    """Return each pool's cap and active runs, and each project's, for the preview and the Settings page."""
    projects = [ProjectLoad(project=m.project, pool=m.pool, active=active.get(m.project, 0)) for m in found]
    pools = []
    for pool in settings.pools:
        names = sorted(m.project for m in found if m.pool == pool.name)
        pools.append(
            PoolLoad(
                pool=pool.name,
                kind=pool.kind,
                max_concurrent_runs=pool.max_concurrent_runs,
                active=sum(active.get(n, 0) for n in names),
                projects=names,
            )
        )
    return pools, projects


async def pool_load(settings: Settings, session: AsyncSession, pool: str) -> int:
    """Count the active runs of every project on `pool`: what its `max_concurrent_runs` counts."""
    active = await active_by_project(session)
    return sum(active.get(m.project, 0) for m in in_pool(await members(settings, session), pool))


async def project_pool_load(settings: Settings, session: AsyncSession, pool: str) -> PoolLoad | None:
    """Return the load of the pool a project names, for its Settings page; None when the factory defines none."""
    found = await members(settings, session)
    return next((p for p in loads(settings, found, await active_by_project(session))[0] if p.pool == pool), None)

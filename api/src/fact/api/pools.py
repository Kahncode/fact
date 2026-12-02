"""
The runner pools as the scheduler sees them: which registered projects name each pool, and its load against its cap.

A pool is a factory resource (`Settings.pools`); a project names the one it runs on (`runner_pool` in its
`.fact/project.yaml`, read from its checkout or its home on GitHub). Every run of a pool's projects holding a slot
(`runs.holds_slot`: from its start until a long wait gives it back, `fact.api.slots`) counts against its
`max_concurrent_runs`. A project naming a pool the factory settings do not
define is on none, its tasks held `factory` (a factory problem, as is a `fact` range only a newer fact satisfies).

A project without a checkout is read from GitHub, so its config is kept for `HOME_TTL` seconds: the scheduler reads
the members on every pass, and each event (hydrate, run end, sync) runs several. A project whose config cannot be read
stays on the pool it last named, its active runs counted there and its tasks held; one never read is on no pool,
and its active runs count against every pool's cap until it is read (they may be on any).
"""

import asyncio
import time
from dataclasses import dataclass
from datetime import UTC, datetime

from fact.api.capacity import connected
from fact.api.pool_pauses import effective_pauses
from fact.api.project_home import HomeError, project_settings
from fact.api.projects import paused_projects, registered
from fact.api.run_counts import active_by_project, held_by_project
from fact.core.capacity import RunnerSeen, capacity_hold
from fact.core.generations import refused_incompatible
from fact.core.logging import get_logger
from fact.core.pool_pause import PoolPause
from fact.core.pools import DEFAULT_POOL
from fact.core.project_config import ConfigError, ProjectConfig, incompatible, project_pool
from fact.core.scheduler import PoolLoad, ProjectLoad
from fact.core.settings import ProjectRef, Settings, project_path
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)

HOME_TTL = 30.0  # seconds a config read from a project's home on GitHub is reused
_home_configs: dict[tuple[str, str], tuple[float, ProjectConfig]] = {}  # (project, home): (read at, config)
_last_pool: dict[str, str] = {}  # project: the pool its config last named
UNKNOWN = ""  # the pool of a project whose config was never read


@dataclass(frozen=True)
class Member:
    """A project as its runner pool's scheduler sees it: the pool it names, and why it runs nothing, if it does not."""

    project: str
    pool: str = DEFAULT_POOL
    incompatible: str = ""
    paused: bool = False  # the scheduler starts none of its tasks
    # `incompatible` is a factory problem (a pool the settings lack, a range only a newer fact satisfies): see Home
    factory_problem: bool = False


async def project_config(settings: Settings, ref: ProjectRef) -> ProjectConfig:
    """Read the project's config: from its checkout each time, from its home at most once per `HOME_TTL`."""
    if project_path(ref) is not None:
        return await project_settings(settings, ref)
    key, now = (ref.name, ref.home), time.monotonic()
    cached = _home_configs.get(key)
    if cached is not None and now - cached[0] < HOME_TTL:
        return cached[1]
    config = await project_settings(settings, ref)
    _home_configs[key] = (now, config)
    return config


def forget_configs() -> None:
    """Drop the cached home configs and last known pools (each test starts from none)."""
    _home_configs.clear()
    _last_pool.clear()


async def read_member(settings: Settings, ref: ProjectRef, *, paused: bool = False) -> Member:
    """
    Read the pool the project names from its `.fact/project.yaml`.

    When it cannot be read, the project stays on the pool it last named (on none if never read), its tasks held.
    """
    try:
        config = await project_config(settings, ref)
    except HomeError as exc:
        log.warning("scheduler_skipped_project", project=ref.name, error=str(exc))
        return Member(ref.name, _last_pool.get(ref.name, UNKNOWN), f"cannot read its settings: {exc}", paused)
    _last_pool[ref.name] = config.runner_pool
    try:
        project_pool(config, settings)
    except ConfigError as exc:
        return Member(ref.name, config.runner_pool, str(exc), paused, factory_problem=True)
    mismatch = incompatible(config)
    refused = str(mismatch) if mismatch else refused_incompatible(settings.data_dir, ref.name)
    above = mismatch is not None and mismatch.direction == "above"
    return Member(ref.name, config.runner_pool, refused, paused, factory_problem=above)


async def members(settings: Settings, session: AsyncSession) -> list[Member]:
    """Every registered project with the pool it names."""
    paused, refs = await paused_projects(session), await registered(session)
    return list(await asyncio.gather(*(read_member(settings, ref, paused=ref.name in paused) for ref in refs)))


def in_pool(found: list[Member], pool: str) -> list[Member]:
    """Return the projects naming `pool` (a pool the factory settings do not define has no `start_next`)."""
    return [m for m in found if m.pool == pool]


def counted(found: list[Member], pool: str) -> list[Member]:
    """Return the projects whose runs count against `pool`'s cap: its own, and those on an unknown pool."""
    return [m for m in found if m.pool in (pool, UNKNOWN)]


def loads(  # noqa: PLR0913 - what a pool's load is made of
    settings: Settings,
    found: list[Member],
    active: dict[str, int],
    held: dict[str, int],
    runners: dict[str, list[RunnerSeen]],
    *,
    pauses: dict[str, PoolPause] | None = None,
) -> tuple[list[PoolLoad], list[ProjectLoad]]:
    """Return each pool's cap, active runs, slots held, connected runners and pause, and each project's active runs."""
    projects = [ProjectLoad(project=m.project, pool=m.pool, active=active.get(m.project, 0)) for m in found]
    pools = []
    for pool in settings.pools:
        names = sorted(m.project for m in found if m.pool == pool.name)
        pools.append(
            PoolLoad(
                pool=pool.name,
                pool_type=pool.type,
                max_concurrent_runs=pool.max_concurrent_runs,
                active=sum(active.get(m.project, 0) for m in counted(found, pool.name)),
                slots=sum(held.get(m.project, 0) for m in counted(found, pool.name)),
                projects=names,
                runners=runners.get(pool.name, []),
                hold="" if pool.runner_workflow else capacity_hold(pool.name, runners.get(pool.name, [])),
                pause=(pauses or {}).get(pool.name),
            )
        )
    return pools, projects


async def pool_load(settings: Settings, session: AsyncSession, pool: str) -> int:
    """Count the slots the runs of every project on `pool` hold: what its `max_concurrent_runs` counts."""
    held = await held_by_project(session)
    return sum(held.get(m.project, 0) for m in counted(await members(settings, session), pool))


async def project_pool_load(settings: Settings, session: AsyncSession, pool: str) -> PoolLoad | None:
    """Return the load of the pool a project names, for its Settings page; None when the factory defines none."""
    found = await members(settings, session)
    active, held = await active_by_project(session), await held_by_project(session)
    runners, pauses = await connected(session, datetime.now(UTC)), await effective_pauses(settings, session)
    return next((p for p in loads(settings, found, active, held, runners, pauses=pauses)[0] if p.pool == pool), None)

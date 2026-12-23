"""
The runner pools as the scheduler sees them: each registered project's own pools, and each pool's load against its cap.

A pool belongs to one project: declared in its `.fact/project.yaml` (read from its checkout or its home on GitHub),
which names the one its runs use in `runner_pool`; the factory's own pool is a factory setting (`Settings.pools`) and
serves only the factory project (`fact.core.pools`). Every pool is keyed `<project>/<pool>`, so no pool serves two
projects. Every run of a pool's project holding a slot (`runs.holds_slot`: from its start until a long wait gives it
back, `fact.api.slots`) counts against its `max_concurrent_runs`.

A project without a checkout is read from GitHub, so its config is kept for `HOME_TTL` seconds: the scheduler reads
the members on every pass, and each event (hydrate, run end, sync) runs several. A project whose config cannot be read
stays on the pool it last named, with the pools it last declared, its active runs counted there and its tasks held;
one never read is on no pool, and declares none. A file that does not parse or validate is the project's to fix
(`Member.config_error`, Project problems' Config refused); a read that failed for another reason (GitHub unreachable,
a rate limit) keeps the last such error, so a passing outage neither raises nor clears that problem.
"""

import asyncio
import time
from dataclasses import dataclass, replace
from datetime import UTC, datetime

from fact.api.budgets import held_spends
from fact.api.capacity import connected
from fact.api.pool_pauses import effective_pauses
from fact.api.project_home import HomeConfigError, HomeError, project_settings
from fact.api.projects import paused_projects, ref_of, registered
from fact.api.run_counts import active_by_project, held_by_project
from fact.core.budget import DaySpend
from fact.core.capacity import RunnerSeen, capacity_hold
from fact.core.factory_project import FACTORY_PROJECT, is_factory
from fact.core.generations import refused_incompatible
from fact.core.logging import get_logger
from fact.core.models import Project, Run
from fact.core.pool_pause import PoolPause
from fact.core.pools import RunnerPoolSettings, find_pool, keyed, pool_owner
from fact.core.project_config import ProjectConfig, incompatible, project_pool, project_pools
from fact.core.scheduler import Hold, PoolLoad, ProjectLoad
from fact.core.settings import Settings, project_path
from fact.core.settings_sections import ProjectRef
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

log = get_logger(__name__)

HOME_TTL = 30.0  # seconds a config read from a project's home on GitHub is reused
_home_configs: dict[tuple[str, str], tuple[float, ProjectConfig]] = {}  # (project, home): (read at, config)
# project: the key of the pool its config last named, and the pools it last declared (keyed)
_last_pools: dict[str, tuple[str, tuple[RunnerPoolSettings, ...]]] = {}
_config_errors: dict[str, str] = {}  # project: why its `.fact/project.yaml` last failed to parse or validate
UNKNOWN = ""  # the pool of a project whose config was never read


@dataclass(frozen=True)
class Member:
    """A project as the scheduler sees it: the key of its runs' pool, the pools it declares, and why it runs nothing."""

    project: str
    pool: str = UNKNOWN  # `<project>/<pool>`, its `runner_pool`
    incompatible: str = ""
    paused: bool = False  # the scheduler starts none of its tasks
    # `incompatible` is a factory problem (a range only a newer fact satisfies): see Home
    factory_problem: bool = False
    pools: tuple[RunnerPoolSettings, ...] = ()  # every pool it declares, keyed (`fact.core.pools.keyed`)
    # why its `.fact/project.yaml` does not parse or validate, the project's to fix ("" once it reads, or unknown)
    config_error: str = ""
    budget_usd: float | None = None  # its `budget_usd_per_day`, None: no limit
    spend: DaySpend | None = None  # its spend of the day against it, read by `members` (None: no budget, or not read)

    @property
    def over_budget(self) -> bool:
        """Whether its daily budget holds it: no new task starts, and its runs going hold (`fact.api.run_holds`)."""
        return self.spend is not None and self.spend.held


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
    _last_pools.clear()
    _config_errors.clear()


async def read_member(settings: Settings, ref: ProjectRef, *, paused: bool = False) -> Member:
    """
    Read the pools the project declares, and the one it names, from its `.fact/project.yaml`.

    When it cannot be read, the project stays on the pools it last declared (on none if never read), its tasks held;
    when it does not parse or validate, `config_error` says why, and a read failing otherwise keeps the last one.
    """
    try:
        config = await project_config(settings, ref)
    except HomeError as exc:
        log.warning("scheduler_skipped_project", project=ref.name, error=str(exc))
        if isinstance(exc, HomeConfigError):
            _config_errors[ref.name] = str(exc)
        pool, pools = _last_pools.get(ref.name, (UNKNOWN, ()))
        error = _config_errors.get(ref.name, "")
        return Member(ref.name, pool, f"cannot read its settings: {exc}", paused, pools=pools, config_error=error)
    _config_errors.pop(ref.name, None)
    pool, pools = project_pool(ref.name, config).name, tuple(project_pools(ref.name, config))
    _last_pools[ref.name] = (pool, pools)
    mismatch = incompatible(config)
    refused = str(mismatch) if mismatch else refused_incompatible(settings.data_dir, ref.name)
    above = mismatch is not None and mismatch.direction == "above"
    budget = config.budget_usd_per_day
    return Member(ref.name, pool, refused, paused, factory_problem=above, pools=pools, budget_usd=budget)


async def with_spend(session: AsyncSession, found: list[Member]) -> list[Member]:
    """Return `found` with each project's spend of the day against its daily budget, for those that set one."""
    spent = await held_spends(session, {m.project: m.budget_usd for m in found})
    return [replace(m, spend=spent[m.project]) if m.project in spent else m for m in found]


async def members(settings: Settings, session: AsyncSession) -> list[Member]:
    """Every registered project with the pool it names, and its spend of the day when it sets a daily budget."""
    paused, refs = await paused_projects(session), await registered(session)
    found = await asyncio.gather(*(read_member(settings, ref, paused=ref.name in paused) for ref in refs))
    return await with_spend(session, list(found))


def factory_pools(settings: Settings) -> list[RunnerPoolSettings]:
    """Return the factory's own pools (`Settings.pools`), keyed `_factory/<pool>`: they serve the factory project alone."""
    return [keyed(FACTORY_PROJECT, p) for p in settings.pools]


def catalog(settings: Settings, found: list[Member]) -> list[RunnerPoolSettings]:
    """Return every pool, keyed: the factory's own, then each project's, in the order of `found`."""
    pools = {p.name: p for p in factory_pools(settings)}
    for member in found:
        if member.project != FACTORY_PROJECT:  # its pools are the factory's, above
            pools.update({p.name: p for p in member.pools})
    return list(pools.values())


async def all_pools(settings: Settings, session: AsyncSession) -> list[RunnerPoolSettings]:
    """Return every pool of the factory and of its registered projects, keyed (`catalog`)."""
    return catalog(settings, await members(settings, session))


async def every_pool(settings: Settings, sessions: async_sessionmaker[AsyncSession]) -> list[str]:
    """Return the key of every pool: the factory's and each registered project's."""
    async with sessions() as session:
        return [p.name for p in await all_pools(settings, session)]


async def run_pools(settings: Settings, session: AsyncSession, run: Run) -> list[RunnerPoolSettings]:
    """Return the pools `run`'s project declares (the factory's own for `_factory`), keyed; none for an unknown one."""
    project = await session.get(Project, run.project_id)
    if project is None:
        return []
    if project.name == FACTORY_PROJECT:
        return factory_pools(settings)
    return list((await read_member(settings, ref_of(project))).pools)


async def pool_by_key(settings: Settings, session: AsyncSession, key: str) -> RunnerPoolSettings | None:
    """Return the pool of `key` (`<project>/<pool>`); None when neither the factory nor that project declares it."""
    return find_pool(await all_pools(settings, session), key)


def in_pool(found: list[Member], pool: str) -> list[Member]:
    """Return the projects whose runs use `pool`: its owner, when it names it in `runner_pool`."""
    return [m for m in found if m.pool == pool]


def counted(found: list[Member], pool: str) -> list[Member]:
    """Return the projects whose runs count against `pool`'s cap: the one using it (a pool serves its owner alone)."""
    return in_pool(found, pool)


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
    for pool in catalog(settings, found):
        names = sorted(m.project for m in found if m.pool == pool.name)
        pools.append(
            PoolLoad(
                pool=pool.name,
                pool_type=pool.served_by,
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
    """Return the load of the pool (by key) a project names, for its Settings page; None when none is declared."""
    found = await members(settings, session)
    active, held = await active_by_project(session), await held_by_project(session)
    runners = await connected(session, datetime.now(UTC))
    pauses = await effective_pauses(catalog(settings, found), session)
    return next((p for p in loads(settings, found, active, held, runners, pauses=pauses)[0] if p.pool == pool), None)


async def pool_held(session: AsyncSession, pool: RunnerPoolSettings) -> tuple[str, Hold | None] | None:
    """Why the pool takes no new task, whatever its candidates: its pause (`pool_paused`), or no runner capacity."""
    pause = (await effective_pauses([pool], session)).get(pool.name)
    if pause is not None:
        return pause.detail(), Hold.POOL_PAUSED
    reason = await no_capacity(session, pool)
    return (reason, None) if reason else None


async def no_capacity(session: AsyncSession, pool: RunnerPoolSettings) -> str:
    """
    Why the pool's runners take no new run, its cap and pause aside; "" when they do.

    A `github` pool has no runners waiting for work: each run dispatches its own job, so its cap holds it, and no
    long-lived runner of its project's pools connected: the project's workflows run on those runners
    (`docs/spec/project-isolation.md`, Project isolation; the factory's run in the control worker).
    """
    found = await connected(session, datetime.now(UTC))
    if pool.runner_workflow is not None:
        owner = pool_owner(pool.name)
        if is_factory(owner) or any(pool_owner(key) == owner and seen for key, seen in found.items()):
            return ""
        return f"no long-lived runner of project {owner}'s pools is connected to run its workflows"
    return capacity_hold(pool.name, found.get(pool.name, []))

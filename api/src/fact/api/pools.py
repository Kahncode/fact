"""
The runner pools as the scheduler sees them: each registered project, and the pools it declares.

A pool belongs to one project: declared in its `.fact/project.yaml` (read from its checkout or its home on GitHub),
whose runs use all of them, by priority (`fact.core.pool_choice`); the factory's own pools are a factory setting
(`Settings.pools`) and serve only the factory project (`fact.core.pools`). Every pool is keyed `<project>/<pool>`, so
no pool serves two projects. What each pool holds, against its cap, is `fact.api.pool_loads`.

A project without a checkout is read from GitHub, so its config is kept for `HOME_TTL` seconds: the scheduler reads
the members on every pass, and each event (hydrate, run end, sync) runs several. A project whose config cannot be read
keeps the pools it last declared, its runs counted there and its tasks held; one never read declares none. A file that does not parse or validate is the project's to fix
(`Member.config_error`, Project problems' Config refused); a read that failed for another reason (GitHub unreachable,
a rate limit) keeps the last such error, so a passing outage neither raises nor clears that problem.
"""

import asyncio
import time
from dataclasses import dataclass, replace

from fact.api.budgets import held_spends
from fact.api.project_home import HomeConfigError, HomeError, project_settings
from fact.api.projects import paused_projects, ref_of, registered, registered_ref
from fact.core.budget import DaySpend
from fact.core.factory_project import FACTORY_PROJECT
from fact.core.generations import refused_incompatible
from fact.core.logging import get_logger
from fact.core.models import Project, Run
from fact.core.pools import RunnerPoolSettings, keyed
from fact.core.project_config import ProjectConfig, incompatible, project_pools
from fact.core.settings import Settings, project_path
from fact.core.settings_sections import ProjectRef
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)

HOME_TTL = 30.0  # seconds a config read from a project's home on GitHub is reused
_home_configs: dict[tuple[str, str], tuple[float, ProjectConfig]] = {}  # (project, home): (read at, config)
_last_pools: dict[str, tuple[RunnerPoolSettings, ...]] = {}  # project: the pools it last declared (keyed)
_config_errors: dict[str, str] = {}  # project: why its `.fact/project.yaml` last failed to parse or validate


@dataclass(frozen=True)
class Member:
    """A project as the scheduler sees it: the pools it declares, and why it runs nothing."""

    project: str
    incompatible: str = ""
    paused: bool = False  # the scheduler starts none of its tasks
    # `incompatible` is a factory problem (a range only a newer fact satisfies): see Home
    factory_problem: bool = False
    # every pool it declares, keyed (`fact.core.pools.keyed`), the highest priority first; none: never read
    pools: tuple[RunnerPoolSettings, ...] = ()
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
    Read the pools the project declares from its `.fact/project.yaml`.

    When it cannot be read, the project keeps the pools it last declared (none if never read), its tasks held;
    when it does not parse or validate, `config_error` says why, and a read failing otherwise keeps the last one.
    """
    try:
        config = await project_config(settings, ref)
    except HomeError as exc:
        log.warning("scheduler_skipped_project", project=ref.name, error=str(exc))
        if isinstance(exc, HomeConfigError):
            _config_errors[ref.name] = str(exc)
        pools, error = _last_pools.get(ref.name, ()), _config_errors.get(ref.name, "")
        return Member(ref.name, f"cannot read its settings: {exc}", paused, pools=pools, config_error=error)
    _config_errors.pop(ref.name, None)
    pools = _last_pools[ref.name] = tuple(project_pools(ref.name, config))
    mismatch = incompatible(config)
    refused = str(mismatch) if mismatch else refused_incompatible(settings.data_dir, ref.name)
    above = mismatch is not None and mismatch.direction == "above"
    budget = config.budget_usd_per_day
    return Member(ref.name, refused, paused, factory_problem=above, pools=pools, budget_usd=budget)


async def with_spend(session: AsyncSession, found: list[Member]) -> list[Member]:
    """Return `found` with each project's spend of the day against its daily budget, for those that set one."""
    spent = await held_spends(session, {m.project: m.budget_usd for m in found})
    return [replace(m, spend=spent[m.project]) if m.project in spent else m for m in found]


async def members(settings: Settings, session: AsyncSession) -> list[Member]:
    """Every registered project with the pools it declares, and its spend of the day when it sets a daily budget."""
    paused, refs = await paused_projects(session), await registered(session)
    found = await asyncio.gather(*(read_member(settings, ref, paused=ref.name in paused) for ref in refs))
    return await with_spend(session, list(found))


async def project_member(settings: Settings, session: AsyncSession, project: str) -> Member | None:
    """Return the active project of this name as the scheduler sees it, with its spend of the day; None for no such one."""
    ref = await registered_ref(session, project, onboarding=False)
    if ref is None:
        return None
    paused = project in await paused_projects(session)
    return (await with_spend(session, [await read_member(settings, ref, paused=paused)]))[0]


def factory_pools(settings: Settings) -> list[RunnerPoolSettings]:
    """Return the factory's own pools (`Settings.pools`), keyed `_factory/<pool>`: they serve the factory project alone."""
    return [keyed(FACTORY_PROJECT, p) for p in sorted(settings.pools, key=lambda p: -p.priority)]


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


async def run_pools(settings: Settings, session: AsyncSession, run: Run) -> list[RunnerPoolSettings]:
    """Return the pools `run`'s project declares (the factory's own for `_factory`), keyed; none for an unknown one."""
    project = await session.get(Project, run.project_id)
    if project is None:
        return []
    if project.name == FACTORY_PROJECT:
        return factory_pools(settings)
    return list((await read_member(settings, ref_of(project))).pools)

"""
The project registry: the `projects` table, with each project's repositories from its `.fact/project.yaml`.

Which projects exist is data (`docs/spec/project-config.md`, Configuration as code): a project is created through
`POST /api/v1/projects` (`fact.api.project_home` checks its home first) and read from here by every reader, never
from `fact.yaml`. At start, in a dev environment only, the API imports the projects `fact.yaml` still lists, once each
(a project already registered under that name is left as it is), with a deprecation warning: a deleted project it
still lists comes back there at the next start.

Each start also ensures the organizations `_factory` and `default` and gives every project without one its organization
(`fact.api.organizations`): `_factory`, internal, for the factory project and for every project of a dev environment,
`default` otherwise; a project registered later gets its organization the same way.

The factory project (`_factory`, `fact.core.factory_project`) is registered by the API itself at start, when missing,
pointing at the `factory/` folder of the checkout the API runs from; each start points it there again, so a pinned
API names its own pin. No name a person chooses starts with `_` (`check_chosen_name`): `POST /api/v1/projects` refuses
one, and the import skips a `fact.yaml` entry so named.

A project created by New project is `onboarding` (`fact.core.enums.ProjectStatus`) until its home holds a valid `.fact/`, which activates
it: a name and a home, nothing of it read. `registered` and `lookup`, which the scheduler, the task sync, the runs'
starts and the runners' project list read, give the active projects only; `registered_ref` finds either by name.
"""

from pathlib import Path

from fact.api import organizations
from fact.core.config_files import ConfigError
from fact.core.db import byte_order
from fact.core.enums import ProjectStatus
from fact.core.factory_project import FACTORY_PROJECT, check_chosen_name, factory_ref, is_factory
from fact.core.logging import get_logger
from fact.core.models import Project, Repository
from fact.core.project_config import RepositoryConfig, load_project_config
from fact.core.settings import Settings, project_path
from fact.core.settings_sections import ProjectRef
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

log = get_logger(__name__)


def ref_of(project: Project) -> ProjectRef:
    return ProjectRef(name=project.name, home=project.home_repo, path=Path(project.path) if project.path else None)


def is_onboarding(project: Project) -> bool:
    return project.status == ProjectStatus.ONBOARDING


async def registered(session: AsyncSession, *, onboarding: bool = False) -> list[ProjectRef]:
    """Every active project, by name; with `onboarding`, the onboarding ones too."""
    query = select(Project).order_by(byte_order(Project.name))
    if not onboarding:
        query = query.where(Project.status == ProjectStatus.ACTIVE)
    return [ref_of(p) for p in await session.scalars(query)]


async def registered_ref(session: AsyncSession, name: str, *, onboarding: bool = True) -> ProjectRef | None:
    """Return the project named `name`, onboarding or active; without `onboarding`, None for an onboarding one."""
    project = await session.scalar(select(Project).where(Project.name == name))
    if project is None or (not onboarding and is_onboarding(project)):
        return None
    return ref_of(project)


async def projects_by_home(session: AsyncSession) -> dict[str, str]:
    """
    Return the name of the project each home is taken by, by home (lower-cased): a home holds one project's `.fact/`.

    The factory project takes none: it loads `factory/.fact/` from the factory's own version, never its home's
    `.fact/`, so the project working on fact's repository has that home (`fact.worker.generation.check_duplicates`).
    """
    query = select(func.lower(Project.home_repo), Project.name).where(Project.name != FACTORY_PROJECT)
    return dict((await session.execute(query)).all())


async def paused_projects(session: AsyncSession) -> set[str]:
    """Return the names of the paused projects: the scheduler starts none of their tasks."""
    return set(await session.scalars(select(Project.name).where(Project.paused)))


async def is_paused(session: AsyncSession, name: str) -> bool:
    return bool(await session.scalar(select(Project.paused).where(Project.name == name)))


async def registry(sessions: async_sessionmaker[AsyncSession]) -> list[ProjectRef]:
    """Return `registered` (the active projects), in a session of its own."""
    async with sessions() as session:
        return await registered(session)


async def lookup(sessions: async_sessionmaker[AsyncSession], name: str) -> ProjectRef | None:
    """Return `registered_ref` of an active project, in a session of its own; None for an onboarding one."""
    async with sessions() as session:
        return await registered_ref(session, name, onboarding=False)


async def set_repositories(session: AsyncSession, project: Project, repos: list[RepositoryConfig]) -> None:
    """Upsert the project's repositories as its `.fact/project.yaml` lists them; never deletes rows."""
    rows = await session.scalars(select(Repository).where(Repository.project_id == project.id))
    existing = {r.full_name: r for r in rows}
    for cfg in repos:
        row = existing.get(cfg.full_name)
        if row is None:
            row = Repository(project_id=project.id, full_name=cfg.full_name)
            session.add(row)
        row.role = cfg.role
        row.default_branch = cfg.default_branch
        row.merge_order = cfg.merge_order


async def _import_listed(session: AsyncSession, settings: Settings) -> list[str]:
    """Register each project `fact.yaml` lists that the registry has no project of that name for."""
    if not settings.projects:
        return []
    known = set(await session.scalars(select(Project.name)))
    added = []
    for ref in settings.projects:
        if ref.name in known:
            continue
        try:
            check_chosen_name(ref.name)
        except ValueError as exc:
            log.warning("fact_yaml_project_refused", project=ref.name, error=str(exc))
            continue
        path = ref.path.as_posix() if ref.path else None
        organization = await organizations.for_new_project(session, settings, ref.name)
        session.add(Project(name=ref.name, home_repo=ref.home, path=path, organization=organization))
        known.add(ref.name)
        added.append(ref.name)
    log.warning(
        "fact_yaml_projects_deprecated",
        listed=[r.name for r in settings.projects],
        imported=added,
        hint="the project registry is in the database: create projects with POST /api/v1/projects and remove "
        "`projects` from fact.yaml",
    )
    return added


async def _register_factory(session: AsyncSession, settings: Settings) -> bool:
    """Register the factory project when missing, else point it at this checkout; in `_factory`; True when added."""
    ref = factory_ref(settings)
    path = ref.path.as_posix() if ref.path else None
    organization = await organizations.for_new_project(session, settings, FACTORY_PROJECT)
    project = await session.scalar(select(Project).where(Project.name == FACTORY_PROJECT))
    if project is None:
        session.add(Project(name=ref.name, home_repo=ref.home, path=path, organization=organization))
        return True
    project.home_repo, project.path, project.organization = ref.home, path, organization
    return False


async def _refresh_repositories(session: AsyncSession) -> None:
    """Read each active project's repositories from its local checkout; one without a readable config keeps its rows."""
    for project in await session.scalars(select(Project).where(Project.status == ProjectStatus.ACTIVE)):
        path = project_path(ref_of(project))
        if path is None:
            continue
        try:
            config = load_project_config(path, factory=is_factory(project.name))
        except ConfigError as exc:
            log.warning("project_config_unreadable", project=project.name, error=str(exc))
            continue
        await set_repositories(session, project, config.repositories)


async def sync_projects(settings: Settings, sessions: async_sessionmaker[AsyncSession]) -> None:
    """
    At start: import the projects `fact.yaml` still lists (once each, dev only), then refresh their repositories.

    Before refreshing, it registers the factory project and gives every project without an organization one,
    ensuring the organizations `_factory` and `default`.

    Outside a dev environment the deprecated list is ignored: the registry is the database's alone.
    """
    async with sessions() as session, session.begin():
        added = await _import_listed(session, settings) if settings.is_dev_environment() else []
        if await _register_factory(session, settings) and FACTORY_PROJECT not in added:
            added.append(FACTORY_PROJECT)
        await session.flush()
        assigned = await organizations.assign_missing(session, settings)
        await _refresh_repositories(session)
    log.info("projects_synced", imported=added, organization_assigned=assigned)

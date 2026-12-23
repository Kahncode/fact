"""
Organizations (`docs/spec/access.md`, Organizations are rows, not a UI): `_factory` and `default`, rows only.

`ensure` adds both rows at every API start when missing. A project of `_factory` is the factory's own, internal
(`fact.api.auth.access`): the factory project, and in a dev environment every project, as it runs alongside the factory;
every other project is `default`'s. `for_new_project` is the organization a project registered now gets
(`POST /api/v1/projects`, the deprecated `fact.yaml` import), and `assign_missing` gives one to every project without.
"""

from fact.core.factory_project import DEFAULT_ORGANIZATION, FACTORY_ORGANIZATION, is_factory
from fact.core.models import Project
from fact.core.organization_models import Organization
from fact.core.settings import Settings
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

NAMES = (FACTORY_ORGANIZATION, DEFAULT_ORGANIZATION)


def is_internal(project: Project) -> bool:
    """Whether the project is the factory's own: of the `_factory` organization."""
    return project.organization is not None and project.organization.name == FACTORY_ORGANIZATION


async def ensure(session: AsyncSession) -> dict[str, Organization]:
    """Add the organizations missing of `_factory` and `default`; return both by name. Not committed."""
    found = {o.name: o for o in await session.scalars(select(Organization).where(Organization.name.in_(NAMES)))}
    for name in NAMES:
        if name not in found:
            found[name] = Organization(name=name)
            session.add(found[name])
    await session.flush()
    return found


def new_project_organization(settings: Settings, project: str) -> str:
    """Name the organization a project gets: `_factory` for the factory project or in a dev environment, else `default`."""
    return FACTORY_ORGANIZATION if is_factory(project) or settings.is_dev_environment() else DEFAULT_ORGANIZATION


async def for_new_project(session: AsyncSession, settings: Settings, project: str) -> Organization:
    """Return the organization a project registered now as `project` belongs to."""
    return (await ensure(session))[new_project_organization(settings, project)]


async def assign_missing(session: AsyncSession, settings: Settings) -> list[str]:
    """Give every project without an organization the one it would get registered now; return their names."""
    organizations = await ensure(session)
    assigned = []
    for project in await session.scalars(select(Project).where(Project.organization_id.is_(None))):
        project.organization = organizations[new_project_organization(settings, project.name)]
        assigned.append(project.name)
    return assigned

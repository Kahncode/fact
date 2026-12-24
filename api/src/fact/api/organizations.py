"""
Organizations (`docs/spec/access.md`, Organizations are rows, not a UI): `default`, a row only, every project's.

`ensure` adds it at every API start when missing. A project registered now gets it (`POST /api/v1/projects`, the
deprecated `fact.yaml` import), and `assign_missing` gives it to every project without one.
"""

from fact.core.models import Project
from fact.core.organization_models import Organization
from fact.core.project_names import DEFAULT_ORGANIZATION
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def ensure(session: AsyncSession) -> Organization:
    """Return the `default` organization, added when missing. Not committed."""
    found = await session.scalar(select(Organization).where(Organization.name == DEFAULT_ORGANIZATION))
    if found is None:
        found = Organization(name=DEFAULT_ORGANIZATION)
        session.add(found)
        await session.flush()
    return found


async def assign_missing(session: AsyncSession) -> list[str]:
    """Give every project without an organization `default`; return their names."""
    organization = await ensure(session)
    assigned = []
    for project in await session.scalars(select(Project).where(Project.organization_id.is_(None))):
        project.organization = organization
        assigned.append(project.name)
    return assigned

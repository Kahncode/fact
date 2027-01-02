"""
Organizations (`docs/spec/access.md`, Organizations are rows, not a UI): `default`, a row only, every project's.

`ensure` adds it at every API start when missing. A project gets it when it is registered
(`POST /api/v1/projects`).
"""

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

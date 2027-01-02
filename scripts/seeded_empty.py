"""
The seeded API's project `empty`, with nothing in it, so each of its tabs shows its empty state (`scripts/seeded_api.py`).

`empty` is active and not internal, its home `example/empty` on the fake GitHub (`seeded_homes.py`),
which serves its `.fact/project.yaml`; it has no task, run or notification. The local sign-in's user is its `admin`.
"""

from datetime import UTC, datetime

from fact.api import organizations
from fact.api.project_access.rows import record
from fact.api.project_access.users import local_user
from fact.core.enums import AccessRole, ProjectStatus
from fact.core.models import Project, Repository
from seeded_homes import OWNER
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

PROJECT = "empty"


async def seed_empty(sessions: async_sessionmaker[AsyncSession]) -> None:
    """Register `empty`, and make the local sign-in's user its admin."""
    await register(sessions, PROJECT)
    await grant_local_user(sessions, PROJECT)


async def register(sessions: async_sessionmaker[AsyncSession], name: str) -> None:
    """Register project `name`, active, with its home `example/<name>` as its one repository."""
    home = f"{OWNER}/{name}"
    async with sessions() as session:
        organization = await organizations.ensure(session)
        project = Project(name=name, home_repo=home, status=ProjectStatus.ACTIVE, organization=organization)
        session.add(project)
        await session.flush()
        session.add(Repository(project_id=project.id, full_name=home, role="app", default_branch="main"))
        await session.commit()


async def grant_local_user(sessions: async_sessionmaker[AsyncSession], name: str) -> None:
    """
    Make the local sign-in's user `admin` of project `name`, as its GitHub role would.

    The local user is a factory admin, which lists only the projects it has a role on and the internal ones
    (`listed`): without a role, Home, the Inbox, the projects list and search would not show one that is not internal.
    """
    async with sessions() as session:
        project = await session.scalar(select(Project).where(Project.name == name))
        if project is None:
            msg = f"project {name} is not registered"
            raise RuntimeError(msg)
        now = datetime.now(UTC)
        user = await local_user(session, now)
        await session.flush()
        await record(session, user.id, project.id, AccessRole.ADMIN, now)
        await session.commit()

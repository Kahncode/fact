"""
The seeded API's project `empty`, with nothing in it, so each of its tabs shows its empty state (`scripts/seeded_api.py`).

`empty` is active and of organization `default`, its home `example/empty` on the fake GitHub (`seeded_github.py`),
which serves its `.fact/project.yaml`; it has no task, run or notification. The local sign-in's user is its `admin`.
"""

from datetime import UTC, datetime

import seeded_github
from fact.api import organizations
from fact.api.project_access.rows import record
from fact.api.project_access.users import local_user
from fact.core.enums import AccessRole, ProjectStatus
from fact.core.factory_project import DEFAULT_ORGANIZATION
from fact.core.models import Project, Repository
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

PROJECT = "empty"
HOME = f"{seeded_github.OWNER}/{PROJECT}"


async def seed_empty(sessions: async_sessionmaker[AsyncSession]) -> None:
    """Register `empty` with its home as its one repository, and make the local sign-in's user its admin."""
    async with sessions() as session:
        organization = (await organizations.ensure(session))[DEFAULT_ORGANIZATION]
        project = Project(name=PROJECT, home_repo=HOME, status=ProjectStatus.ACTIVE, organization=organization)
        session.add(project)
        await session.flush()
        session.add(Repository(project_id=project.id, full_name=HOME, role="app", default_branch="main"))
        await session.commit()
    await grant_local_user(sessions, PROJECT)


async def grant_local_user(sessions: async_sessionmaker[AsyncSession], name: str) -> None:
    """
    Make the local sign-in's user `admin` of project `name`, as its GitHub role would.

    The local user is a factory admin, which lists only the projects it has a role on and the internal ones
    (`listed`): without a role, Home, the Inbox, the projects list and search would not show a project of `default`.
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

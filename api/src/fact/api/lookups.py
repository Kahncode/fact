"""
The run or project a route is about, or its 404.

The 404 of a project says the same whether it is unknown or not the caller's to know of, so it tells nothing more
(`fact.api.auth.policy` refuses a private one before the route runs).
"""

from fact.api.projects import registered_ref
from fact.api.run_totals import lock_run
from fact.core.models import Project, Run
from fact.core.settings_sections import ProjectRef
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


def _unknown_project(name: str) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown project: {name}")


async def run_or_404(session: AsyncSession, run_id: str, *, lock: bool = False) -> Run:
    """Return the run; with `lock`, its row locked until the transaction ends (`fact.api.run_totals.lock_run`)."""
    found = not lock or await lock_run(session, run_id)
    run = await session.get(Run, run_id) if found else None
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown run: {run_id}")
    return run


async def project_or_404(session: AsyncSession, name: str, *, lock: bool = False) -> Project:
    """Return the project, onboarding or active; with `lock`, its row locked until the transaction ends."""
    query = select(Project).where(Project.name == name)
    project = await session.scalar(query.with_for_update(of=Project) if lock else query)
    if project is None:
        raise _unknown_project(name)
    return project


async def project_id_or_404(session: AsyncSession, name: str) -> int:
    """Return the project's id, reading that alone: for the routes called often that need nothing else of it."""
    project_id = await session.scalar(select(Project.id).where(Project.name == name))
    if project_id is None:
        raise _unknown_project(name)
    return project_id


async def ref_or_404(session: AsyncSession, name: str, *, onboarding: bool = True) -> ProjectRef:
    """Return the registry's reference to the project; without `onboarding`, 404 for an onboarding one."""
    ref = await registered_ref(session, name, onboarding=onboarding)
    if ref is None:
        raise _unknown_project(name)
    return ref

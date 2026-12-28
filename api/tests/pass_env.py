"""Sync passes as the tests run them: over every project that is not quiet, one after the other, as the foreman would."""

from dataclasses import fields
from datetime import datetime
from typing import Any

from fact.api.foreman import project_pass
from fact.api.sync import run
from fact.api.sync.budget import Deadline
from fact.api.sync.due import awake_projects
from fact.api.sync.run import SyncReport
from fact.core.models import Project
from fact.core.settings import Settings
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.datastructures import State


def _joined(one: Any, other: Any) -> Any:  # noqa: ANN401 - each field's own type
    if isinstance(one, list):
        return one + other
    if one is None or (hasattr(one, "resolved") and not (one.resolved or one.rate_floor)):
        return other if other is not None else one
    if hasattr(one, "read") and not one.read:
        return other if other is not None else one
    if isinstance(one, (datetime, int)):
        return one or other
    return one


def _merged(reports: list[SyncReport]) -> SyncReport:
    merged = SyncReport()
    for report in reports:
        finished = merged.finished and report.finished
        for each in fields(SyncReport):
            setattr(merged, each.name, _joined(getattr(merged, each.name), getattr(report, each.name)))
        merged.finished = finished
    return merged


async def _awake(sessions: async_sessionmaker[AsyncSession]) -> list[str]:
    async with sessions() as session:
        return await awake_projects(session)


async def sync_pass(
    settings: Settings,
    sessions: async_sessionmaker[AsyncSession],
    app: Any,  # noqa: ANN401 - a fake GitHub App
    deadline: Deadline,
    temporal: Any = None,  # noqa: ANN401
) -> SyncReport:
    """Run each project's sync pass; return what they did, together."""
    names = await _awake(sessions)
    return _merged([await run.sync_pass(settings, sessions, app, deadline, temporal, project=name) for name in names])


async def pass_projects(state: State, app: Any, deadline: Deadline) -> SyncReport:  # noqa: ANN401
    """Run each project's whole pass, its runs and pools included; return what they did, together."""
    names = await _awake(state.sessions)
    return _merged([await project_pass.pass_project(state, app, deadline, name) for name in names])


async def id_of(session: AsyncSession, project: str) -> int:
    return (await session.scalars(select(Project.id).where(Project.name == project))).one()

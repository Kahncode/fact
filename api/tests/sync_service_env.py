"""Shared by the task sync service's tests: a clock, passes that wait until let go, and projects that are due."""

import asyncio
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fact.api.sync import service
from fact.api.sync.run import SyncReport
from fact.api.sync.service import Service
from fact.core.models import Project
from fastapi import FastAPI
from sqlalchemy import select, update
from starlette.datastructures import State

START = datetime(2026, 12, 1, 12, tzinfo=UTC)
HOUR = 3600.0
SOON = 5.0  # seconds: how long a wait that could hang waits


class Clock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now


class Passes:
    """`pass_project` as the service calls it: each pass waits until its project is let go, then returns its report."""

    def __init__(self) -> None:
        self.started: list[str] = []
        self.begun: dict[str, asyncio.Event] = {}
        self.going: set[str] = set()
        self.most = 0  # passes at once
        self.blocked: dict[str, asyncio.Event] = {}
        self.reports: dict[str, SyncReport | Exception] = {}

    def block(self, *names: str) -> None:
        self.blocked |= {name: asyncio.Event() for name in names}

    async def until_started(self, name: str) -> None:
        await asyncio.wait_for(self.begun.setdefault(name, asyncio.Event()).wait(), SOON)

    async def __call__(self, _state: State, _app: Any, _deadline: Any, project: str) -> SyncReport:  # noqa: ANN401
        assert project not in self.going
        self.started.append(project)
        self.begun.setdefault(project, asyncio.Event()).set()
        self.going.add(project)
        self.most = max(self.most, len(self.going))
        try:
            if project in self.blocked:
                await self.blocked[project].wait()
        finally:
            self.going.remove(project)
        report = self.reports.get(project, SyncReport())
        if isinstance(report, Exception):
            raise report
        return report


@pytest.fixture
def passes(monkeypatch: pytest.MonkeyPatch) -> Passes:
    fake = Passes()
    monkeypatch.setattr(service, "pass_project", fake)
    return fake


@pytest.fixture(autouse=True)
async def alone(app: FastAPI) -> None:
    """Pause the projects the fixtures registered: quiet, so only those a test adds are due."""
    async with app.state.sessions() as session:
        await session.execute(update(Project).values(paused=True))
        await session.commit()


def service_of(app: FastAPI, clock: Clock, **values: Any) -> Service:  # noqa: ANN401
    return Service(app.state, None, HOUR, 60, clock=clock, **values)


async def add_projects(app: FastAPI, *names: str, **values: Any) -> None:  # noqa: ANN401
    """Add the projects `names`, each passed before and due for an hour, but for `values`."""
    async with app.state.sessions() as session:
        for name in names:
            row = {"sync_due_at": START - timedelta(hours=1), "sync_started_at": START - timedelta(hours=2)} | values
            session.add(Project(name=name, home_repo=f"o/{name}", **row))
        await session.commit()


async def change(app: FastAPI, name: str, **values: Any) -> None:  # noqa: ANN401
    async with app.state.sessions() as session:
        await session.execute(update(Project).where(Project.name == name).values(**values))
        await session.commit()


async def project_of(app: FastAPI, name: str) -> Project:
    async with app.state.sessions() as session:
        return (await session.scalars(select(Project).where(Project.name == name))).one()


async def drain(svc: Service, only: Iterable[str] | None = None) -> None:
    """Wait for the passes going (of `only`) to end."""
    ending = {task for task, project in svc.passes.items() if only is None or project.name in only}
    if ending:
        done, pending = await asyncio.wait(ending, timeout=SOON)
        assert not pending
        for task in done:
            del svc.passes[task]

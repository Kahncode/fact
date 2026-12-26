"""
Which projects are quiet: paused, with no run or chat open (`docs/spec/scheduling.md`, Pausing a project).

`is_quiet` is the one definition, read from those two facts each time and never stored. A chat open is its planning
run, open like any other; the draft a chat leaves once its run ended keeps nothing awake.

A quiet project costs nothing while nobody looks at it: the task sync's pass and its sweeps skip it
(`fact.api.sync.run`), its runners stop serving it (`GET /runner/projects`) and its webhooks are dropped
(`QuietRepositories`). A person who may write to it catches it up as they open it (`fact.api.sync.catch_up`).

A run recorded as finished still has work on its runner: its workflow reports the end to the task, notifies and tears
the workspace down. So the runners keep a project for `LEAVE_OUT_AFTER` once its last run ended. `projects.left_out_at`
is when they were told to stop serving it, until one does again (`leave_out`, `served_again`): a project that woke since
is not served yet either (`awaits_runner`).
"""

import asyncio
import time
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import timedelta

from fact.core.db import changed_rows
from fact.core.enums import RunStatus, RunTrigger
from fact.core.model_columns import utcnow
from fact.core.models import Notification, Project, Repository, Run
from fact.core.task_mirror_models import MirroredTask
from sqlalchemy import ColumnElement, and_, exists, func, not_, or_, select, true, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

READ_AGAIN = timedelta(minutes=1)  # how long a process keeps the quiet repositories it read
# longer than what a run's workflow does once its end is recorded, its activities' retries included
LEAVE_OUT_AFTER = timedelta(minutes=15)


def is_quiet() -> ColumnElement[bool]:
    """Match the quiet projects, in a statement on `projects`."""
    is_open = exists().where(Run.project_id == Project.id, Run.status != RunStatus.FINISHED).correlate(Project)
    return and_(Project.paused, not_(is_open))


@dataclass(frozen=True)
class OpenWork:
    """What a project has open: its runs, and its chats' runs apart."""

    runs: int = 0
    chats: int = 0


async def open_work(session: AsyncSession, project_id: int) -> OpenWork:
    chats = func.count(Run.id).filter(Run.trigger == RunTrigger.PLAN)
    query = select(func.count(Run.id), chats).where(Run.project_id == project_id, Run.status != RunStatus.FINISHED)
    every, planning = (await session.execute(query)).one()
    return OpenWork(runs=every - planning, chats=planning)


async def quiet_projects(session: AsyncSession) -> frozenset[str]:
    """Return the names of the quiet projects."""
    return frozenset(await session.scalars(select(Project.name).where(is_quiet())))


async def project_is_quiet(session: AsyncSession, name: str) -> bool:
    return await session.scalar(select(Project.id).where(Project.name == name, is_quiet())) is not None


async def leave_out(session: AsyncSession, names: Collection[str]) -> frozenset[str]:
    """Return those of the projects `names` a runner stops serving now, recording it on each; commits."""
    ended = Run.ended_at > utcnow() - LEAVE_OUT_AFTER
    just_ended = exists().where(Run.project_id == Project.id, ended).correlate(Project)
    query = select(Project.name, Project.left_out_at).where(Project.name.in_(names), is_quiet(), not_(just_ended))
    found = {row.name: row.left_out_at for row in await session.execute(query)}
    if first := [name for name, since in found.items() if since is None]:
        await session.execute(update(Project).where(Project.name.in_(first)).values(left_out_at=utcnow()))
        await session.commit()
    return frozenset(found)


async def served_again(session: AsyncSession, name: str) -> bool:
    """Record that a runner serves the project; whether its runners had left it out. Commits."""
    left_out = update(Project).where(Project.name == name, Project.left_out_at.is_not(None))
    result = await changed_rows(session, left_out.values(left_out_at=None))
    await session.commit()
    return result > 0


async def awaits_runner(session: AsyncSession, name: str) -> bool:
    """Whether a start by hand waits for a runner: the project is quiet, or woke and no runner serves it again yet."""
    waits = or_(is_quiet(), Project.left_out_at.is_not(None))
    return await session.scalar(select(Project.id).where(Project.name == name, waits)) is not None


def not_about(skip: Collection[str]) -> ColumnElement[bool]:
    """Match the notifications about none of the projects `skip`: those about no project among them."""
    if not skip:
        return true()
    skipped = select(Project.id).where(Project.name.in_(skip))
    return or_(Notification.project_id.is_(None), Notification.project_id.not_in(skipped))


async def quiet_repositories(session: AsyncSession) -> frozenset[str]:
    """
    Return the repositories, lower-cased, that quiet projects use and no other project does.

    A project uses its home, the repositories it registers, its repository base and its task repository, known from
    the tasks the mirror has of it.
    """
    quiet = await quiet_projects(session)
    if not quiet:
        return frozenset()
    uses = (
        select(Project.name, func.lower(Project.home_repo)),
        select(Project.name, func.lower(Project.base_repo)).where(Project.base_repo.is_not(None)),
        select(Project.name, func.lower(Repository.full_name)).join(Repository, Repository.project_id == Project.id),
        select(MirroredTask.project, func.lower(MirroredTask.repo))
        .where(MirroredTask.project.is_not(None), MirroredTask.repo.is_not(None))
        .distinct(),
    )
    by_quiet, by_others = set[str](), set[str]()
    for query in uses:
        for name, repo in (await session.execute(query)).all():
            (by_quiet if name in quiet else by_others).add(repo)
    return frozenset(by_quiet - by_others)


class QuietRepositories:
    """
    The quiet repositories as this API process last read them, at most once every `READ_AGAIN`.

    A cache: losing it costs one read. A project that wakes may miss deliveries until the next one, which its runs' own
    checks and the next sync make up.
    """

    def __init__(self, sessions: async_sessionmaker[AsyncSession], clock: Callable[[], float] = time.monotonic) -> None:
        self._sessions, self._clock = sessions, clock
        self._repos: frozenset[str] = frozenset()
        self._read_at: float | None = None
        self._reading = asyncio.Lock()  # deliveries arriving together read it once

    def _fresh(self) -> bool:
        return self._read_at is not None and self._clock() - self._read_at < READ_AGAIN.total_seconds()

    async def drops(self, repo: str) -> bool:
        """Whether a delivery about `repo` is dropped: every project using it is quiet."""
        if not self._fresh():
            async with self._reading:
                if not self._fresh():
                    async with self._sessions() as session:
                        self._repos = await quiet_repositories(session)
                    self._read_at = self._clock()
        return repo.lower() in self._repos

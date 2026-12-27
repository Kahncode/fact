"""
Catching a quiet project up from GitHub, as no pass is due for it (`docs/spec/scheduling.md`, Pausing a project).

A person who may write to the project catches it up by opening it (`POST /api/v1/projects/{project}/catch-up`), and by
starting work in it by hand (`fact.api.routers.run_start`): one sync pass over it
(`fact.api.sync.run.sync_pass`), at most once every `CATCH_UP_EVERY`. The claim is one statement on the
project's row (`projects.caught_up_at`), so two pages opened at once, on two API processes, catch it up once. It holds
the project like any pass (`fact.api.sync.hold`) and leaves it due, so it gets a whole pass as soon as it wakes. What the
time box leaves unread the next one reads first; a project that is not quiet is the sync's.
"""

from datetime import timedelta

from fact.api.quiet import is_quiet
from fact.api.sync.budget import Deadline
from fact.api.sync.hold import Hold
from fact.api.sync.run import sync_pass
from fact.core.db import changed_rows
from fact.core.github import GitHubAppConfigError
from fact.core.github import app as github_app
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.models import Project
from sqlalchemy import or_, update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State

log = get_logger(__name__)

CATCH_UP_EVERY = timedelta(minutes=5)
OPENING_BOX = 60.0  # seconds: after the response, while the person reads the page
START_BOX = 15.0  # seconds: the person's start waits for it


async def claim(session: AsyncSession, name: str) -> bool:
    """Take the project's catch-up if it is quiet and none was taken for `CATCH_UP_EVERY`, and commit; whether it did."""
    now = utcnow()
    due = or_(Project.caught_up_at.is_(None), Project.caught_up_at < now - CATCH_UP_EVERY)
    taken = await changed_rows(
        session,
        update(Project)
        .where(Project.name == name, is_quiet(), due)
        .values(caught_up_at=now)
        .execution_options(synchronize_session=False),
    )
    await session.commit()
    return taken > 0


async def catch_up(state: State, name: str, box: float) -> None:
    """Read the project again from GitHub within `box` seconds. Never raises: the page shows what fact last read."""
    try:
        app = github_app.shared_app(state.settings)
    except GitHubAppConfigError as exc:
        log.warning("project_not_caught_up", project=name, error=str(exc))
        return
    hold = Hold(state.sessions, name)
    try:
        if not await hold.take():
            log.info("project_not_caught_up", project=name, error="a pass is reading it")
            return
        try:
            async with hold.held():
                deadline = Deadline(box)
                report = await sync_pass(state.settings, state.sessions, app, deadline, state.temporal, project=name)
        finally:
            await hold.release(due_at=utcnow())
    except Exception:
        log.exception("project_catch_up_failed", project=name)
        return
    log.info("project_caught_up", project=name, finished=report.finished)


async def before_start(state: State, session: AsyncSession, name: str) -> None:
    """Catch the project up, if it is quiet and due, before a person's start in it."""
    if await claim(session, name):  # committed: no transaction of the start's is open while GitHub answers
        await catch_up(state, name, START_BOX)

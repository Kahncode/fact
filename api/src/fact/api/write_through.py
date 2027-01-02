"""
Bring the mirror up to date with what a request just wrote on an issue, before the request answers.

The issue is hydrated into the mirror (`read_back`). A person's action uses `write_through`, which takes what was written
and, when that read fails, writes it to the row itself (`fact.api.mirror_writes.change_write`): the page reads the row,
and would show the old state right after the API answered that it saved the new one.
"""

from collections.abc import Collection

import httpx
from fact.api.github_errors import reason_of
from fact.api.mirror.repos import synced_repos
from fact.api.mirror_writes.change_write import write_change
from fact.api.mirror_writes.refresh import rehydrate
from fact.api.projects import registered
from fact.api.scheduler import start_ready
from fact.core.github import GitHubError
from fact.core.github import app as github_app
from fact.core.logging import get_logger
from fact.core.task_mirror_models import MirroredTask
from fastapi import BackgroundTasks, Request
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)


async def read_back(
    request: Request, session: AsyncSession, background: BackgroundTasks, key: str
) -> MirroredTask | None:
    """
    Hydrate issue `key` into the mirror and return its row; fill its project's pool after the response if it changed.

    A GitHub failure (`GitHubError`, `httpx.HTTPError`) is raised as it is.
    """
    settings = request.app.state.settings
    app = github_app.shared_app(settings)
    synced = await synced_repos(session, settings, await registered(session))
    refreshed = await rehydrate(session, app, synced, key)
    if refreshed.changed is not None:
        background.add_task(start_ready, request.app.state, refreshed.changed)
    return refreshed.row


async def write_through(  # noqa: PLR0913 - the request's and what was written
    request: Request,
    session: AsyncSession,
    background: BackgroundTasks,
    key: str,
    *,
    project: str,
    add: Collection[str] = (),
    remove: Collection[str] = (),
    closed: str | None = None,
) -> None:
    """
    Read issue `key` back into the mirror after writing it; when that fails, write the change to its row instead.

    `add`, `remove` (labels) and `closed` (the close reason) are what was just written on GitHub. A failed read also
    offers the ready tasks of `project` after the response, and commits.
    """
    try:
        await read_back(request, session, background, key)
    except (GitHubError, httpx.HTTPError, IntegrityError) as exc:
        log.warning("task_write_mirror_failed", task_key=key, error=reason_of(exc))
        await write_change(session, key, add=add, remove=remove, closed=closed)
        background.add_task(start_ready, request.app.state, project)

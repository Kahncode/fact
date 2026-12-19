"""
An issue event: hydrate the issues it names into the task mirror, then fill their projects' pools (`start_next`).

`issues` (opened, edited, labeled, closed, deleted, transferred, ...), `sub_issues` (both the parent and the sub-issue)
and `issue_dependencies` (both the blocked and the blocking issue) name their issues; a `label` deleted or renamed in a
repository changes every mirrored issue there carrying it. Only issues the mirror follows are read: in a project's task
repository, or already mirrored (an issue a task references). A transferred issue leaves the mirror under its old key
and is read under its new one; a deleted one is gone from GitHub, so hydrating it removes it. GitHub stays the state:
nothing is taken from the payload but which issues to read.

Deliveries refresh the mirror one at a time in this process (`state.issue_deliveries`): a refresh holds a database
connection while it reads GitHub and writes rows its neighbours write too, so a burst handled at once (a bulk edit sends
a hundred) takes every connection the API has and deadlocks. One waiting its turn holds no connection. Only load depends
on the lock: a writer elsewhere (the sync, a hydrate) is met as a write conflict (`fact.api.mirror.conflicts`).
"""

import httpx
from fact.api.mirror import store
from fact.api.mirror.refresh import forget, rehydrate
from fact.api.mirror.repos import SyncedRepos, synced_repos
from fact.api.projects import registered
from fact.api.scheduler import start_project_pool
from fact.api.webhooks.payloads import Payload, label_names, named_issues, repository, transferred_away
from fact.core.github import GitHubError
from fact.core.github import app as github_app
from fact.core.logging import get_logger
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import parse_key
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State

log = get_logger(__name__)


async def _labelled(session: AsyncSession, payload: Payload) -> list[str]:
    """Return the keys of the mirrored issues of the delivery's repository carrying a label it deleted or renamed."""
    names, repo = set(label_names(payload)), repository(payload)
    if not names or repo is None:
        return []
    rows = await session.scalars(select(MirroredTask).where(func.lower(MirroredTask.repo) == repo.lower()))
    return [row.key for row in rows if names & set(row.labels or [])]


async def _followed(session: AsyncSession, synced: SyncedRepos, key: str) -> bool:
    repo = parse_key(key).repo
    return repo is not None and (synced.project_of(repo) is not None or await store.find(session, key) is not None)


async def refresh_issues(state: State, event: str, payload: Payload) -> set[str]:
    """Refresh the mirror for an issue event; return the projects whose pools `start_next` should fill."""
    settings, projects = state.settings, set[str]()
    app = github_app.shared_app(settings)
    async with state.issue_deliveries, state.sessions() as session:
        synced = await synced_repos(session, settings, await registered(session), app)
        if (old := transferred_away(event, payload)) is not None and (project := await forget(session, old)):
            projects.add(project)
        keys = [k for k in named_issues(payload) if k != old] if event != "label" else await _labelled(session, payload)
        for key in keys:
            if not await _followed(session, synced, key):
                continue
            try:
                refreshed = await rehydrate(session, app, synced, key)
            except (GitHubError, httpx.HTTPError) as exc:  # the task sync reads it later
                log.warning("webhook_hydrate_failed", task_key=key, error=str(exc))
                continue
            if refreshed.changed is not None:
                projects.add(refreshed.changed)
    return projects


async def on_issue_event(state: State, event: str, payload: Payload) -> None:
    """Refresh the mirror, then call `start_next` for the pool of each project a change may start work in."""
    for project in sorted(await refresh_issues(state, event, payload)):
        await start_project_pool(state, project)

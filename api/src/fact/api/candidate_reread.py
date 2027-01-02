"""The re-read of a candidate right before its start (`fact.api.scheduler`, step 6): the mirror may be behind its source."""

import httpx
from fact.api.candidates import still_ready
from fact.api.mirror.repos import project_repos
from fact.api.mirror_writes.hydrate import hydrate
from fact.api.pools import Member
from fact.api.projects import registered_ref
from fact.core.github import GitHubAppConfigError, GitHubError
from fact.core.github import app as github_app
from fact.core.logging import get_logger
from fact.core.scheduler import ReadyTask
from fact.core.settings import Settings
from fact.core.tasks import is_issue
from sqlalchemy.exc import IntegrityError
from starlette.datastructures import State

log = get_logger(__name__)


async def reread(state: State, member: Member, task: ReadyTask) -> str:
    """Hydrate an issue into the mirror and check it there again; "" when it may start (an internal task: the start reads it)."""
    if not is_issue(task.task_key):
        return ""
    settings: Settings = state.settings
    try:
        app = github_app.shared_app(settings)
        async with state.sessions() as session:
            ref = await registered_ref(session, member.project, onboarding=False)
            if ref is None:
                return "the project is gone"
            synced, _ = await project_repos(session, settings, ref)
            await hydrate(session, app, synced, task.task_key)
            await session.commit()
            ok = await still_ready(settings, session, member, task.task_key)
    except (GitHubAppConfigError, GitHubError, httpx.HTTPError, IntegrityError) as exc:
        log.warning("scheduled_reread_failed", task_key=task.task_key, error=str(exc))
        return f"cannot read it again: {exc}"
    return "" if ok else "changed since the mirror read it"

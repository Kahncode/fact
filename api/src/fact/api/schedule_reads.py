"""
Read one project's `.fact/schedules/` at once, outside a sync pass (`docs/spec/scheduled-tasks.md`, The mirror row).

The sync pass reads every active project's folder each pass (`fact.api.sync.run`); two moments do not wait for it:

- a project going live (`fact.api.onboarding_activation.activate_if_ready`: New project, a push, a sync pass);
- a `push` to an active project's home default branch that adds, changes or removes a file under `.fact/`, or whose
  changed files the payload cannot tell (`fact.api.webhooks.payloads.touches_fact`).

`read_now` does what the pass does for that one project, in a session of its own: the files into the mirror
(`fact.api.sync.schedules`), what they can move in it recomputed and committed, then its Temporal Schedules brought in step
(`fact.api.schedule_firing`). A failure (GitHub, Temporal, a write conflict with a sync pass doing the same) is logged and
changes nothing else: the project stays live, the push stays recorded, and the next sync pass catches up.
"""

import httpx
from fact.api.mirror.conflicts import committed
from fact.api.mirror.derived import refresh
from fact.api.projects import lookup
from fact.api.schedule_firing import sync_schedules
from fact.api.sync.schedules import read_schedules_into_mirror
from fact.core.github import GitHubAppConfigError, GitHubError
from fact.core.github import app as github_app
from fact.core.github.app import GitHubApp
from fact.core.logging import get_logger
from fact.core.settings import Settings, project_path
from fact.core.settings_sections import ProjectRef
from sqlalchemy.exc import DBAPIError
from starlette.datastructures import State

log = get_logger(__name__)


def _app(settings: Settings, ref: ProjectRef) -> GitHubApp | None:
    """Return the App to read the home with; None for a project with a checkout, or when the App is not configured."""
    if project_path(ref) is not None:
        return None
    try:
        return github_app.shared_app(settings)
    except GitHubAppConfigError:
        return None


async def read_now(state: State, ref: ProjectRef) -> None:
    """Read the project's schedule files into the mirror and Temporal's Schedules; a failure is logged and left."""
    settings = state.settings
    async with state.sessions() as session:
        try:
            changed = await read_schedules_into_mirror(session, settings, ref, _app(settings, ref))
            await session.commit()
            await committed(session, lambda: refresh(session, changed))
            done = await sync_schedules(session, state.temporal, ref.name)
        except (DBAPIError, GitHubError, httpx.HTTPError) as exc:
            await session.rollback()
            log.warning("schedules_read_failed", project=ref.name, error=str(exc))
            return
    log.info("schedules_read", project=ref.name, temporal=done is not None)


async def read_active(state: State, names: list[str]) -> None:
    """`read_now` for each of `names` that is an active project."""
    for name in names:
        if (ref := await lookup(state.sessions, name)) is not None:
            await read_now(state, ref)

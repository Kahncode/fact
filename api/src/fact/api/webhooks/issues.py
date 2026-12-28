"""
An issue event: put the issues it names on the to-read list, then read the list and fill their projects' pools.

`issues` (opened, edited, labeled, closed, deleted, transferred, ...), `sub_issues` (both the parent and the sub-issue)
and `issue_dependencies` (both the blocked and the blocking issue) name their issues; a `label` deleted or renamed in a
repository changes every mirrored issue there carrying it. A transferred issue leaves the mirror under its old key and is
read under its new one; a deleted one is gone from GitHub, so reading it removes it. GitHub stays the state: nothing is
taken from the payload but which issues to read.

`list_named` runs before the delivery is answered, in the transaction that stores it (`fact.api.routers.github_webhook`),
so a restart after the answer loses nothing: the foreman reads what is left. `on_issue_event` runs after the answer
and reads the list (`fact.api.sync.read_list`), one batch of a repository at a time: a burst of deliveries about the same
issues is read in a few batches.
"""

from fact.api.foreman.read_and_start import read_and_start
from fact.api.mirror import to_read
from fact.api.mirror.compute import labels_name
from fact.api.mirror_writes.refresh import forget
from fact.api.scheduler import start_ready
from fact.api.sync.read_list import ListReader
from fact.api.webhooks.payloads import Payload, label_names, named_issues, repository, transferred_away
from fact.core.github import app as github_app
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import parse_key
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State


async def _labelled(session: AsyncSession, payload: Payload) -> list[str]:
    """Return the keys of the mirrored issues of the delivery's repository carrying a label it deleted or renamed."""
    names, repo = label_names(payload), repository(payload)
    if not names or repo is None:
        return []
    carrying = or_(*(labels_name(name) for name in names))
    query = select(MirroredTask.key).where(func.lower(MirroredTask.repo) == repo.lower(), carrying)
    return list(await session.scalars(query))


async def list_named(session: AsyncSession, event: str, payload: Payload) -> str | None:
    """
    Put the issues the event names on the to-read list; the caller commits.

    Return the project an issue transferred away leaves, whose pool to fill (`on_issue_event`); None for any other.
    """
    left = None
    if (old := transferred_away(event, payload)) is not None:
        left = await forget(session, old)
    keys = [k for k in named_issues(payload) if k != old] if event != "label" else await _labelled(session, payload)
    await to_read.add(session, keys)
    return left


async def on_issue_event(state: State, event: str, payload: Payload, left: str | None = None) -> None:
    """Read the to-read list of the event's repositories; `start_next` for each project a change may start work in."""
    if left is not None:
        await start_ready(state, left)
    repos = {repo.lower() for key in named_issues(payload) if (repo := parse_key(key).repo) is not None}
    if event == "label" and (repo := repository(payload)) is not None:
        repos.add(repo.lower())
    reader = ListReader(state.settings, state.sessions, github_app.shared_app(state.settings))
    await read_and_start(state, reader, sorted(repos))

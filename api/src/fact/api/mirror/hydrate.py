"""
Hydrate: re-read one task and its relations from GitHub in one GraphQL query and write it to the mirror.

A task GitHub no longer has (deleted, or out of the App's reach) leaves the mirror, or stays closed when a run
references it (`store.remove`). Called through `fact.api.mirror.refresh` after each of fact's write-backs
(`report_status`, through `POST /api/v1/tasks/{key}/hydrate`) and on a GitHub webhook delivery, and by `start_next`
before it starts an issue (`fact.api.scheduler`).
"""

from datetime import UTC, datetime

from fact.api.human_tasks import notify_due
from fact.api.mirror.affected import references
from fact.api.mirror.derived import refresh
from fact.api.mirror.graphql import read_one
from fact.api.mirror.repos import SyncedRepos
from fact.api.mirror.store import find, remove, upsert
from fact.api.mirror.trust import judge
from fact.core.github.app import GitHubApp
from fact.core.logging import get_logger
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import parse_key
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)


async def hydrate(
    session: AsyncSession, app: GitHubApp, synced: SyncedRepos, key: str, now: datetime | None = None
) -> MirroredTask | None:
    """
    Re-read issue `key` (a `gh:` key) and upsert it, its trust judged; return its row, None when it is not kept.

    Its trust is judged from the same read (`fact.api.mirror.trust`). The caller commits. A task gone from GitHub is removed (`store.remove`: kept, closed, when a run references it); an issue no full row needs (no `fact:*` label, not in a
    task repository, referenced by no task) is not kept.
    """
    repo = parse_key(key).repo
    assert repo is not None  # noqa: S101 - the route takes only `gh:` keys
    token = await app.installation_token(repo)
    async with app.api_client(token.token) as client:
        issue = await read_one(client, key)
        if issue is not None:
            issue = await judge(client, app, issue)
    now = now or datetime.now(UTC)
    row = await find(session, key)
    before = references(row)  # what it named before: a row it no longer names may lose its priority, or go
    if issue is None:
        kept = row is not None and not await remove(session, row)  # a task a run references stays, closed
        log.info("task_hydrated_gone", task_key=key, kept=kept)
        await refresh(session, [key], before)
        return row if kept else None
    row = await upsert(session, issue, synced.project_of(issue.repo), now)
    rows = await refresh(session, [key], before | references(row))
    await notify_due(session, now, rows)  # a human task this issue held, or itself, may be due now: it is in `rows`
    log.info("task_hydrated", task_key=issue.key)
    return rows.get(issue.key.lower())

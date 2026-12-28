"""
Hydrate: re-read one task and its relations from GitHub in one GraphQL query and write it to the mirror.

A task GitHub no longer has (deleted, or out of the App's reach) leaves the mirror, or stays closed when a run
references it (`store.remove`). Called through `fact.api.mirror_writes.refresh` after each of fact's write-backs
(`report_status`, through `POST /api/v1/tasks/{key}/hydrate`) and by `start_next` before it starts an issue
(`fact.api.scheduler`). What webhooks and the sync find is read in batches instead (`fact.api.sync.read_list`).
"""

from datetime import UTC, datetime

from fact.api.human_tasks import notify_due
from fact.api.mirror.graphql import read_one
from fact.api.mirror.repos import SyncedRepos, link_repos
from fact.api.mirror.trust import judge
from fact.api.mirror_writes.save import save_issues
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
    Re-read issue `key` (a `gh:` key) and save it, its trust judged; return its row, None when it is not kept.

    Its trust is judged from the same read (`fact.api.mirror.trust`). The caller commits. A task gone from GitHub is removed (`store.remove`: kept, closed, when a run references it); an issue no full row needs (no `fact:*` label, not in a
    task repository, referenced by no task) is not kept.
    """
    repo = parse_key(key).repo
    assert repo is not None  # noqa: S101 - the route takes only `gh:` keys
    now = now or datetime.now(UTC)
    token = await app.links_token(repo, await link_repos(session))
    async with app.api_client(token.token) as client:
        issue = await read_one(client, key)
        if issue is not None:
            issue = await judge(client, app, issue)
    if issue is None:
        row = (await save_issues(session, [], synced, now, gone={key: "deleted"})).rows.get(key.lower())
        log.info("task_hydrated_gone", task_key=key, kept=row is not None)  # one a run references stays, closed
        return row
    rows = (await save_issues(session, [issue], synced, now)).rows
    await notify_due(session, now, rows)  # a human task this issue held, or itself, may be due now: it is in `rows`
    log.info("task_hydrated", task_key=issue.key)
    return rows.get(issue.key.lower())

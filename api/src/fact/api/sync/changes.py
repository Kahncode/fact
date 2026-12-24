"""
The changes phase: what changed in one task repository since its cursor, read from `GET /repos/{repo}/issues`.

The listing (`state=all`, oldest update first, no label filter) is read page by page from the cursor's `since`. An
issue carrying a `fact:*` label, or mirrored, is saved a page at a time (`fact.api.mirror.save`): one without a label
is kept only while another row references it. The cursor moves to the newest `updated_at` read after
each page, so a pass cut by its time box leaves the next one where it stopped. The first page is asked with the ETag
of the last read of the same `since`: an unchanged repository costs one `304`, which costs no rate limit.
"""

from dataclasses import dataclass
from datetime import UTC, datetime

from fact.api.mirror.issue import from_rest
from fact.api.mirror.repos import SyncedRepos
from fact.api.mirror.save import save_issues
from fact.api.mirror.store import aware, mirrored
from fact.api.sync.budget import SyncContext
from fact.api.sync.github import repo_client
from fact.core.github.app_models import split_full_name
from fact.core.logging import get_logger
from fact.core.task_mirror_models import TaskCursor
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)

NOT_MODIFIED = 304
PER_PAGE = 100


@dataclass
class Changes:
    repo: str
    issues: int = 0  # issues read
    not_modified: bool = False
    skipped: bool = False  # under the rate floor
    finished: bool = True  # False: the time box cut it


def _first_url(repo: str, since: datetime | None) -> str:
    owner, name = split_full_name(repo)
    url = f"/repos/{owner}/{name}/issues?state=all&sort=updated&direction=asc&per_page={PER_PAGE}"
    return url + (f"&since={since.astimezone(UTC).strftime('%Y-%m-%dT%H:%M:%SZ')}" if since else "")


async def cursor_of(session: AsyncSession, repo: str) -> TaskCursor:
    cursor = await session.get(TaskCursor, repo)
    if cursor is None:
        cursor = TaskCursor(repo=repo, budgets={})
        session.add(cursor)
    return cursor


async def _apply(
    session: AsyncSession, items: list[dict], repo: str, synced: SyncedRepos, asked_at: datetime
) -> datetime | None:
    """Save the page's issues, asked for at `asked_at`; return the newest `updated_at` among them."""
    read = [from_rest(item, repo) for item in items]
    issues = [issue for issue in read if not issue.is_pr]
    known = await mirrored(session, [issue.key for issue in issues])
    kept = [issue for issue in issues if issue.fact_labelled or issue.key.lower() in known]
    if kept:
        await save_issues(session, kept, synced, asked_at)
    return max((issue.updated_at for issue in read if issue.updated_at), default=None)


async def read_changes(ctx: SyncContext, repo: str) -> Changes:
    """Read `repo`'s changes since its cursor into the mirror, committing after each page."""
    session, budgets = ctx.session, ctx.budgets
    found = Changes(repo)
    cursor = await cursor_of(session, repo)
    budgets.load(repo, cursor.budgets)
    if budgets.low(repo, "core"):
        log.info("task_sync_rate_floor", repo=repo, budgets=budgets.of(repo))
        found.skipped = True
        return found
    asked = aware(cursor.since)
    url: str | None = _first_url(repo, asked)
    pages, etag = 0, None
    async with repo_client(ctx.app, repo, budgets) as client:
        while url:
            if pages and ctx.deadline.passed():
                found.finished = False
                break
            conditional = {"If-None-Match": cursor.etag} if not pages and cursor.etag else {}
            asked_at = datetime.now(UTC)
            response = await client.get(url, headers=conditional)
            if response.status_code == NOT_MODIFIED:
                found.not_modified = True
                break
            pages += 1
            items = response.json()
            newest = await _apply(session, items, repo, ctx.synced, asked_at)
            found.issues += len(items)
            url = response.links.get("next", {}).get("url")
            etag = response.headers.get("ETag") if pages == 1 and not url else None
            if newest is not None and (cursor.since is None or newest > aware(cursor.since)):
                cursor.since = newest
            cursor.budgets, cursor.updated_at = budgets.of(repo), datetime.now(UTC)
            await session.commit()
    if not found.not_modified:  # an ETag holds only for the URL it answered: one page, `since` unchanged
        cursor.etag = etag if aware(cursor.since) == asked else None
    cursor.budgets = budgets.of(repo)
    await session.commit()
    return found

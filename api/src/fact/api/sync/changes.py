"""
The changes phase: what changed in one task repository since its cursor, read from `GET /repos/{repo}/issues`.

The listing (`state=all`, oldest update first, no label filter) is read page by page from the cursor's `since`. An
issue carrying a `fact:*` label, or mirrored (a PR a task depends on too), goes on the to-read list
(`fact.api.mirror.to_read`), which reads it with its relations: nothing is taken from the listing but its key. The cursor
moves to the newest `updated_at` read in the transaction that lists the page, so nothing is lost between the two and a
pass cut by its time box leaves the next one where it stopped. The first page is asked with the ETag of the last read of
the same `since`: an unchanged repository costs one `304`, which costs no rate limit.

A repository whose first comparison has not started has no cursor yet (`fact.api.sync.compare` starts it): its changes
are not read, as reading them from the beginning would import every closed task.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from fact.api.mirror import to_read
from fact.api.mirror.issue import names_task
from fact.api.mirror.store import aware, mirrored
from fact.api.sync.budget import SyncContext
from fact.api.sync.github import repo_client
from fact.core.github.app_models import split_full_name
from fact.core.logging import get_logger
from fact.core.task_mirror_models import TaskCursor
from fact.core.tasks.base import GITHUB_PREFIX
from fact.core.tasks.github_fields import label_names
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


def _first_url(repo: str, since: datetime) -> str:
    owner, name = split_full_name(repo)
    url = f"/repos/{owner}/{name}/issues?state=all&sort=updated&direction=asc&per_page={PER_PAGE}"
    return f"{url}&since={since.astimezone(UTC).strftime('%Y-%m-%dT%H:%M:%SZ')}"


async def cursor_of(session: AsyncSession, repo: str) -> TaskCursor:
    cursor = await session.get(TaskCursor, repo)
    if cursor is None:
        cursor = TaskCursor(repo=repo, budgets={})
        session.add(cursor)
    return cursor


async def _list(session: AsyncSession, items: list[dict[str, Any]], repo: str) -> None:
    """Put the page's issues that are tasks, or that the mirror follows, on the to-read list."""
    keys = {
        f"{GITHUB_PREFIX}{repo}#{item['number']}": names_task(label_names(item)) and "pull_request" not in item
        for item in items
    }
    known = await mirrored(session, keys)
    await to_read.add(session, [key for key, is_task in keys.items() if is_task or key.lower() in known])


async def read_changes(ctx: SyncContext, repo: str) -> Changes:
    """Put `repo`'s changes since its cursor on the to-read list, committing after each page."""
    session, budgets = ctx.session, ctx.budgets
    found = Changes(repo)
    cursor = await cursor_of(session, repo)
    budgets.load(repo, cursor.budgets)
    if budgets.low(repo, "core"):
        log.info("task_sync_rate_floor", repo=repo, budgets=budgets.of(repo))
        found.skipped = True
        return found
    asked = aware(cursor.since)
    await session.commit()  # no transaction is open while GitHub answers
    if asked is None:
        return found
    url: str | None = _first_url(repo, asked)
    pages, etag = 0, None
    async with repo_client(ctx.app, repo, budgets) as client:
        while url:
            if pages and ctx.deadline.passed():
                found.finished = False
                break
            conditional = {"If-None-Match": cursor.etag} if not pages and cursor.etag else {}
            response = await client.get(url, headers=conditional)
            if response.status_code == NOT_MODIFIED:
                found.not_modified = True
                break
            pages += 1
            items = response.json()
            await _list(session, items, repo)
            newest = max((datetime.fromisoformat(item["updated_at"]) for item in items), default=None)
            found.issues += len(items)
            url = response.links.get("next", {}).get("url")
            etag = response.headers.get("ETag") if pages == 1 and not url else None
            if newest is not None and newest > (aware(cursor.since) or asked):
                cursor.since = newest
            cursor.budgets, cursor.updated_at = budgets.of(repo), datetime.now(UTC)
            await session.commit()
    if not found.not_modified:  # an ETag holds only for the URL it answered: one page, `since` unchanged
        cursor.etag = etag if aware(cursor.since) == asked else None
    cursor.budgets = budgets.of(repo)
    await session.commit()
    return found

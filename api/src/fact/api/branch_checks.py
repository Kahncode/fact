"""
Each registered repository's default branch checks, read from GitHub and recorded (`BranchChecks`).

The read takes the default branch's head commit and every check run and commit status on it (`fact.core.github.checks`).
It is red when one concluded failed (a check run `failure`, `timed_out`, `action_required` or `startup_failure`; a
status `failure` or `error`), and green when none did, a commit with no check at all included (once it is
`NO_CHECKS_GRACE` old: just pushed, its checks may not be listed yet). A head whose checks still run changes nothing, so red stays red and green stays green until they finish; a failed read changes nothing either.
GitHub stays the truth: the record is a cache, so the Project problems' `default_branch_red` never calls GitHub.

It is read again on the webhooks that change it (`fact.api.webhooks.branch_checks`), and by each task sync pass for each
repository of its project whose record is older than its head (a home's head recorded by a push) or than `READ_AGAIN`, so a lost
delivery, or no webhooks at all, still settles within a pass (`read_stale`).
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx
from fact.api.repository_confirmations import usable
from fact.core.branch_check_models import BranchChecks
from fact.core.enums import ProjectStatus
from fact.core.github import GitHubApp, GitHubError
from fact.core.github.checks import CICheck, list_checks
from fact.core.logging import get_logger
from fact.core.models import Project, Repository
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)

# a check run's conclusions, and a commit status's states, that make the commit red
FAILED = frozenset({"failure", "timed_out", "action_required", "startup_failure", "error"})
READ_AGAIN = timedelta(minutes=5)  # a record older than this is read again by the task sync's pass
NO_CHECKS_GRACE = timedelta(minutes=2)  # a head with no check younger than this may not list its checks yet


@dataclass(frozen=True)
class BranchHead:
    """A default branch's head commit and the checks on it; `settled` is False while none may be listed yet."""

    branch: str
    sha: str
    checks: list[CICheck]
    settled: bool = True


def failed_checks(checks: list[CICheck]) -> list[dict[str, str]] | None:
    """Return each failed check (`name`, `url`), none when green; None while a check still runs."""
    if any(not check.done for check in checks):
        return None
    return [{"name": c.name, "url": c.url} for c in checks if c.conclusion in FAILED]


async def read_head(app: GitHubApp, full_name: str) -> BranchHead:
    """Read the repository's default branch, its head commit and every check on it, from GitHub with the App."""
    token = await app.installation_token(full_name)
    async with app.api_client(token.token) as client:
        branch = str((await client.get(f"/repos/{full_name}")).json()["default_branch"])
        ref = (await client.get(f"/repos/{full_name}/git/ref/heads/{branch}")).json()
        sha = str(ref["object"]["sha"])
        checks = await list_checks(client, full_name, sha)
        if checks:
            return BranchHead(branch, sha, checks)
        commit = (await client.get(f"/repos/{full_name}/git/commits/{sha}")).json()
        committed = datetime.fromisoformat(str(commit["committer"]["date"]))
        return BranchHead(branch, sha, checks, settled=committed < datetime.now(UTC) - NO_CHECKS_GRACE)


async def record(session: AsyncSession, full_name: str, head: BranchHead, now: datetime) -> bool:
    """
    Record the head's checks on the repository, unless they still run; return whether red or its failures changed.

    The caller commits.
    """
    failed = failed_checks(head.checks)
    if failed is None or not head.settled:
        return False
    row = await session.get(BranchChecks, full_name.lower())
    if row is None:
        row = BranchChecks(full_name=full_name.lower())
        session.add(row)
        changed = bool(failed)
    else:
        changed = row.red != bool(failed) or (bool(failed) and (row.failed != failed or row.sha != head.sha))
    row.branch, row.sha, row.red, row.failed, row.read_at = head.branch, head.sha, bool(failed), failed, now
    return changed


async def read_branch(session: AsyncSession, app: GitHubApp, full_name: str) -> bool:
    """Read the repository's default branch checks again and record them; a failed read changes nothing (False)."""
    try:
        head = await read_head(app, full_name)
    except (GitHubError, httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
        log.warning("branch_checks_not_read", repo=full_name, error=str(exc))
        return False
    return await record(session, full_name, head, datetime.now(UTC))


async def registering(session: AsyncSession, full_name: str) -> list[str]:
    """Return the active projects registering the repository, one that waits for its confirmation left out."""
    query = (
        select(Project.name)
        .join(Repository, Repository.project_id == Project.id)
        .where(func.lower(Repository.full_name) == full_name.lower(), Project.status != ProjectStatus.ONBOARDING)
        .where(usable())
    )
    return sorted(set(await session.scalars(query)))


async def stale(session: AsyncSession, now: datetime, project: str) -> list[str]:
    """
    Return each repository whose record is missing, older than its head or than `READ_AGAIN`.

    Those the (active) project may use (`usable`).
    """
    rows = await session.execute(
        select(Repository.full_name, Project.home_repo, Project.home_pushed_sha)
        .join(Project, Project.id == Repository.project_id)
        .where(Project.status != ProjectStatus.ONBOARDING, Project.name == project, usable())
    )
    repos = rows.all()
    names = [full_name.lower() for full_name, _, _ in repos]
    checks = await session.scalars(select(BranchChecks).where(BranchChecks.full_name.in_(names)))
    records = {r.full_name: r for r in checks}
    found: dict[str, str] = {}
    for full_name, home, pushed in repos:
        row = records.get(full_name.lower())
        moved = pushed is not None and full_name.lower() == home.lower() and row is not None and row.sha != pushed
        if row is None or moved or _aware(row.read_at) < now - READ_AGAIN:
            found.setdefault(full_name.lower(), full_name)
    return sorted(found.values(), key=str.lower)


def _aware(at: datetime) -> datetime:
    return at if at.tzinfo is not None else at.replace(tzinfo=UTC)  # SQLite gives naive datetimes back


async def read_stale(session: AsyncSession, app: GitHubApp, project: str) -> list[str]:
    """
    Read again every stale repository of the project (`stale`), and commit; return those read.

    Past the pass's time box too, as its problems' Inbox items after it: a few light reads per repository, which the box would
    otherwise starve when the pass's earlier phases spend it.
    """
    read = await stale(session, datetime.now(UTC), project)
    for full_name in read:
        await read_branch(session, app, full_name)
        await session.commit()
    return read

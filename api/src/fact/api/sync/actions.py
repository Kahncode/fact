"""
What a sync pass does on GitHub once the mirror is current; both are written through to the mirror.

- A ready parent without a work type with nothing left to wait on is commented and closed as completed: it never runs.
- A ready task whose parent or dependency is in a repository no project syncs is held: fact cannot know that issue
  done, so it adds `fact:needs-human` and comments which reference it is, once per reference (`held_for`); a person
  releases it by removing the label (Run now stays off while the reference is listed in `blocked_by`).
- A `fact:ready` issue whose text is untrusted (`fact.core.tasks.issue_trust`) is held through the task hold
  (`fact.core.tasks.events.hold`, keeping `fact:ready`), with a comment naming who made it untrusted, how, and how a
  maintainer releases it; once per `<how>:<login>` (`trust_held_for`, cleared once it is trusted again), and never
  while a run of it is in progress (`fact.api.run_counts.running_tasks`, from the runs in the database).

Each action is committed on its own once its GitHub calls are done, so the sync never holds the database's write lock
while it waits on GitHub.
"""

import httpx
from fact.api.mirror.compute import Rows, ancestors, dependencies, has_label, is_ready, not_ready_ancestor
from fact.api.mirror.issue import UNTRUSTED
from fact.api.mirror.repos import SyncedRepos
from fact.api.mirror.trust import distrust_of
from fact.api.run_counts import running_tasks
from fact.core.github import GitHubError
from fact.core.github.app import GitHubApp
from fact.core.holds import NEEDS_HUMAN
from fact.core.logging import get_logger
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import GitHubIssuesSource, is_issue, parse_key
from fact.core.tasks.events import hold
from fact.core.tasks.github_fields import READY_LABEL
from fact.core.tasks.issue_trust import untrusted_text
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)

PARENT_CLOSED = (
    "fact closed this issue as completed: it is `fact:ready` and none of its sub-issues is open. "
    "It has no work type (`type:feature`, `bug`, `chore` or `incident`), so it never starts a run."
)


def unreadable_text(task_key: str, ref: str) -> str:
    repo = parse_key(ref).repo
    return (
        f"fact cannot tell whether {ref} is done: it is in {repo}, a repository no fact project syncs, so the "
        f"scheduler will not start this task on its own. To release {task_key}, remove "
        f"its `{NEEDS_HUMAN}` label."
    )


def _asleep(row: MirroredTask, synced: SyncedRepos) -> bool:
    """Whether only quiet projects read the row's repository: nothing is done on it."""
    return (row.repo or "").lower() in synced.asleep


def _writer(app: GitHubApp, row: MirroredTask) -> GitHubIssuesSource:
    return GitHubIssuesSource(row.repo or "", app)


def _finished_parent(row: MirroredTask, rows: Rows) -> bool:
    return (
        is_issue(row.key)
        and is_ready(row)
        and bool(row.sub_issues)
        and row.work_type is None
        and not row.waiting_on
        and not_ready_ancestor(row, rows) is None
    )


async def close_finished_parents(session: AsyncSession, app: GitHubApp, rows: Rows, synced: SyncedRepos) -> list[str]:
    """Close each ready parent without a work type with nothing to wait on; return their keys."""
    closed = []
    for row in [r for r in rows.values() if _finished_parent(r, rows) and not _asleep(r, synced)]:
        try:
            await _writer(app, row).comment(row.key, PARENT_CLOSED)
            await _writer(app, row).close(row.key)
        except (GitHubError, httpx.HTTPError) as exc:  # the next pass tries again
            log.warning("parent_close_failed", task_key=row.key, error=str(exc))
            continue
        row.state, row.close_reason = "closed", "completed"
        await session.commit()
        log.info("parent_closed", task_key=row.key)
        closed.append(row.key)
    return closed


def unreadable_reference(row: MirroredTask, rows: Rows, synced: SyncedRepos) -> str | None:
    """Return the first ancestor or dependency of the task in a repository no project syncs, if any."""
    for ref in [*ancestors(row, rows), *dependencies(row, rows)]:
        try:
            repo = parse_key(ref).repo
        except ValueError:
            continue
        if repo is not None and synced.project_of(repo) is None:
            return ref
    return None


async def hold_unreadable(session: AsyncSession, app: GitHubApp, rows: Rows, synced: SyncedRepos) -> list[str]:
    """
    Hold each ready task waiting on an issue no project syncs, once per such issue; return their keys.

    None while a project's config could not be read (`synced.unreadable`): which repositories nobody syncs is not known.
    """
    held: list[str] = []
    if synced.unreadable:
        return held
    for row in rows.values():
        if not (is_issue(row.key) and is_ready(row)) or has_label(row, NEEDS_HUMAN) or _asleep(row, synced):
            continue
        ref = unreadable_reference(row, rows, synced)
        if ref is None or (row.held_for or "").lower() == ref.lower():
            continue
        try:
            await _writer(app, row).set_labels(row.key, add=[NEEDS_HUMAN], remove=[])
            await _writer(app, row).comment(row.key, unreadable_text(row.key, ref))
        except (GitHubError, httpx.HTTPError) as exc:
            log.warning("task_hold_failed", task_key=row.key, error=str(exc))
            continue
        row.labels, row.held_for = [*row.labels, NEEDS_HUMAN], ref
        await session.commit()
        log.info("task_held_unreadable", task_key=row.key, reference=ref)
        held.append(row.key)
    return held


def _untrusted_hold(row: MirroredTask, running: set[str]) -> str | None:
    """
    Return the `<how>:<login>` to hold an untrusted ready issue for; None if it is not one, or is held for it.

    `running` holds the lowercased keys of the tasks with a run in progress, which is never held.
    """
    if not (is_issue(row.key) and row.state == "open" and row.trust == UNTRUSTED and has_label(row, READY_LABEL)):
        return None
    if has_label(row, NEEDS_HUMAN) or row.key.lower() in running:
        return None
    marker = f"{row.untrusted_how}:{row.untrusted_by or ''}"
    return None if (row.trust_held_for or "").lower() == marker.lower() else marker


async def hold_untrusted(session: AsyncSession, app: GitHubApp, rows: Rows, synced: SyncedRepos) -> list[str]:
    """Hold each untrusted ready issue once for who and how made it untrusted; return their keys."""
    held: list[str] = []
    running = await running_tasks(session)
    for row in rows.values():
        if _asleep(row, synced) or (marker := _untrusted_hold(row, running)) is None:
            continue
        distrust = distrust_of(row)
        if distrust is None:
            continue
        try:
            await hold(_writer(app, row), row.key, untrusted_text(row.key, distrust))
        except (GitHubError, httpx.HTTPError) as exc:
            log.warning("task_hold_failed", task_key=row.key, error=str(exc))
            continue
        row.labels, row.trust_held_for = [*row.labels, NEEDS_HUMAN], marker
        await session.commit()
        log.info("task_held_untrusted", task_key=row.key, by=row.untrusted_by, how=row.untrusted_how)
        held.append(row.key)
    return held

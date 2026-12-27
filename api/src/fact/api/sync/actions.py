"""
What a sync pass does on GitHub once the mirror is current; each is written through to the mirror.

Each reads its candidates alone, by what the mirror stores of them (`fact.api.mirror.conditions`), never every task.

- A ready parent without a work type with nothing left to wait on is commented and closed as completed: it never runs.
- A ready task whose parent or dependency is in a repository no project syncs is held: fact cannot know that issue
  done, so it adds `fact:needs-human` and comments which reference it is, once per reference (`held_for`); a person
  releases it by removing the label (Run now stays off while the reference is listed in `blocked_by`).
- A ready task waiting on a link GitHub shows it has but not what it names (`waits_on_hidden`) is held the same way, with a
  comment that says so, once the pass has read the link again with a token that reaches every synced repository.
- A `fact:ready` issue whose text is untrusted (`fact.core.tasks.issue_trust`) is held through the task hold
  (`fact.core.tasks.events.hold`, keeping `fact:ready`), with a comment naming who made it untrusted, how, and how a
  maintainer releases it; once per `<how>:<login>` (`trust_held_for`, cleared once it is trusted again), and never
  while a run of it is in progress (from the runs in the database).

Each action is committed on its own once its GitHub calls are done, so the sync never holds the database's write lock
while it waits on GitHub.
"""

from collections.abc import Callable
from functools import partial

import httpx
from fact.api.mirror import to_read
from fact.api.mirror.compute import HELD_FOR_HIDDEN, Rows, ancestors, dependencies, has_label, labels_name
from fact.api.mirror.conditions import blocked, marked_ready, running
from fact.api.mirror.conditions import is_issue as is_issue_row
from fact.api.mirror.conflicts import committed, is_conflict
from fact.api.mirror.derived import refresh
from fact.api.mirror.issue import TRUSTED, UNTRUSTED
from fact.api.mirror.links import has_link
from fact.api.mirror.reads import with_dependencies
from fact.api.mirror.repos import SyncedRepos, any_unread, learn
from fact.api.mirror.store import find_bare
from fact.api.mirror.trust import distrust_of
from fact.api.sync.budget import SyncContext
from fact.core.github import GitHubError
from fact.core.github.app import GitHubApp
from fact.core.holds import NEEDS_HUMAN
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.task_mirror_models import MirroredTask, TaskLinkType
from fact.core.tasks import GitHubIssuesSource, parse_key
from fact.core.tasks.events import hold
from fact.core.tasks.issue_trust import Distrust, untrusted_text
from sqlalchemy import ColumnElement, func, not_, or_, select
from sqlalchemy.exc import DBAPIError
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


def hidden_text(task_key: str) -> str:
    return (
        f"fact will not start this task: GitHub shows that {task_key}, or a parent of it, waits on a blocker or a "
        "sub-issue fact cannot see, in a repository no fact project syncs or the fact GitHub App does not reach. To "
        "release it, remove that link, or give fact access to the repository (install the App on it and make it a "
        f"project's task repository), then remove the task's `{NEEDS_HUMAN}` label."
    )


def _writer(app: GitHubApp, key: str) -> GitHubIssuesSource:
    return GitHubIssuesSource(parse_key(key).repo or "", app)


async def _ready(ctx: SyncContext, *where: ColumnElement[bool]) -> list[MirroredTask]:
    """Read the open issues marked ready that match `where`, in the repositories the pass reads."""
    mine = func.lower(MirroredTask.repo).in_([repo.lower() for repo in ctx.repos])
    query = select(MirroredTask).where(is_issue_row(), marked_ready(), mine, *where).order_by(MirroredTask.id)
    return list(await ctx.session.scalars(query))


async def _written(session: AsyncSession, key: str, write: Callable[[MirroredTask], None]) -> None:
    """
    Write through to the row of `key` what GitHub took, with what it moves on other tasks, and commit.

    A conflict it cannot get past is left: the issue changed at GitHub, so the next pass reads it.
    """

    async def written() -> None:
        row = await find_bare(session, key)
        if row is not None:
            write(row)
            await refresh(session, [key])

    try:
        await committed(session, written)
    except DBAPIError as exc:
        if not is_conflict(exc):
            raise
        log.warning("task_sync_action_conflict", task_key=key, error=str(exc))


async def close_finished_parents(ctx: SyncContext) -> list[str]:
    """Close each ready parent without a work type with nothing to wait on; return their keys."""
    session, app = ctx.session, ctx.app
    finished = (has_link(TaskLinkType.SUB_ISSUE), MirroredTask.work_type.is_(None), not_(blocked()))
    keys = [row.key for row in await _ready(ctx, MirroredTask.trust == TRUSTED, *finished)]
    await session.commit()  # no transaction is open while GitHub answers
    closed = []
    for key in keys:
        try:
            await _writer(app, key).comment(key, PARENT_CLOSED)
            await _writer(app, key).close(key)
        except (GitHubError, httpx.HTTPError) as exc:  # the next pass tries again
            log.warning("parent_close_failed", task_key=key, error=str(exc))
            continue
        await _written(session, key, _close)
        log.info("parent_closed", task_key=key)
        closed.append(key)
    return closed


def _close(row: MirroredTask) -> None:
    if row.state != "closed":  # a webhook may have mirrored it already, with GitHub's own closing time
        row.close("completed", utcnow())


def unreadable_reference(row: MirroredTask, rows: Rows, synced: SyncedRepos) -> str | None:
    """Return the first ancestor or dependency of the task in a repository no project syncs, if any."""
    return next((ref for ref, repo in _references(row, rows) if synced.project_of(repo) is None), None)


def _references(row: MirroredTask, rows: Rows) -> list[tuple[str, str]]:
    """Return each issue the task waits on, ancestor or dependency, with its repository."""
    found = []
    for ref in [*ancestors(row, rows), *dependencies(row, rows)]:
        try:
            repo = parse_key(ref).repo
        except ValueError:
            continue
        if repo is not None:
            found.append((ref, repo))
    return found


async def _hidden_not_read(session: AsyncSession, ready: list[MirroredTask], rows: Rows) -> set[str]:
    """
    Return the tasks of `ready` waiting on a hidden link this pass did not read again, theirs or an ancestor's.

    The pass listed each issue with one (`fact.api.sync.unannounced`): one still on the list was not read since.
    """
    chains = {row.key: {k.lower() for k in [row.key, *ancestors(row, rows)]} for row in ready if row.waits_on_hidden}
    listed = await to_read.still_listed(session, set().union(*chains.values()))
    return {key for key, chain in chains.items() if chain & listed}


async def _unreadable(ctx: SyncContext, *, links_whole: bool) -> dict[str, str]:
    """Return the ready tasks to hold, by key, each with the reference no project syncs, or `HELD_FOR_HIDDEN`."""
    session, synced = ctx.session, ctx.synced
    names_any = or_(has_link(*TaskLinkType), MirroredTask.waits_on_hidden.is_(True))
    ready = await _ready(ctx, MirroredTask.trust == TRUSTED, not_(labels_name(NEEDS_HUMAN)), names_any)
    if not links_whole:
        ready = [row for row in ready if not row.waits_on_hidden]
    rows = await with_dependencies(session, ready)
    not_read = await _hidden_not_read(session, ready, rows)
    ready = [row for row in ready if row.key not in not_read]
    await learn(session, synced, {repo for row in ready for _, repo in _references(row, rows)})
    found = {
        row.key: HELD_FOR_HIDDEN if row.waits_on_hidden else unreadable_reference(row, rows, synced) for row in ready
    }
    held_for = {row.key: (row.held_for or "").lower() for row in ready}
    return {key: ref for key, ref in found.items() if ref is not None and held_for[key] != ref.lower()}


async def hold_unreadable(ctx: SyncContext, *, links_whole: bool) -> list[str]:
    """
    Hold each ready task waiting on an issue no project syncs, or GitHub does not show, once each; return their keys.

    None while this project's config cannot be read, or another's never was: which repositories nobody syncs is not
    known. `links_whole`: the pass read its to-read list with tokens that reach every synced repository. Without it no
    task is held for a hidden link, which may be in one of them; the task waits all the same, and a later pass holds it.
    """
    held: list[str] = []
    session, app = ctx.session, ctx.app
    if ctx.synced.unreadable or await any_unread(session):
        return held
    unreadable = await _unreadable(ctx, links_whole=links_whole)
    await session.commit()  # no transaction is open while GitHub answers
    for key, ref in unreadable.items():
        try:
            await _writer(app, key).set_labels(key, add=[NEEDS_HUMAN], remove=[])
            await _writer(app, key).comment(
                key, hidden_text(key) if ref == HELD_FOR_HIDDEN else unreadable_text(key, ref)
            )
        except (GitHubError, httpx.HTTPError) as exc:
            log.warning("task_hold_failed", task_key=key, error=str(exc))
            continue
        await _written(session, key, partial(_hold, held_for=ref))
        log.info("task_held_unreadable", task_key=key, reference=ref)
        held.append(key)
    return held


def _hold(row: MirroredTask, **why: str) -> None:
    """Label the row held, and keep what it is held for, so it is held once for it."""
    if not has_label(row, NEEDS_HUMAN):
        row.labels = [*row.labels, NEEDS_HUMAN]
    for name, value in why.items():
        setattr(row, name, value)


async def _untrusted(ctx: SyncContext) -> dict[str, Distrust]:
    """Return the untrusted ready issues to hold, by key: not held for the same `<how>:<login>`, no run in progress."""
    untrusted = (MirroredTask.trust == UNTRUSTED, not_(labels_name(NEEDS_HUMAN)), not_(running()))
    found = {}
    for row in await _ready(ctx, *untrusted):
        distrust = distrust_of(row)
        if distrust is not None and (row.trust_held_for or "").lower() != _marker(distrust).lower():
            found[row.key] = distrust
    return found


def _marker(distrust: Distrust) -> str:
    return f"{distrust.how}:{distrust.login or ''}"


async def hold_untrusted(ctx: SyncContext) -> list[str]:
    """Hold each untrusted ready issue once for who and how made it untrusted; return their keys."""
    held: list[str] = []
    session, app = ctx.session, ctx.app
    untrusted = await _untrusted(ctx)
    await session.commit()  # no transaction is open while GitHub answers
    for key, distrust in untrusted.items():
        try:
            await hold(_writer(app, key), key, untrusted_text(key, distrust))
        except (GitHubError, httpx.HTTPError) as exc:
            log.warning("task_hold_failed", task_key=key, error=str(exc))
            continue
        await _written(session, key, partial(_hold, trust_held_for=_marker(distrust)))
        log.info("task_held_untrusted", task_key=key, by=distrust.login, how=distrust.how)
        held.append(key)
    return held

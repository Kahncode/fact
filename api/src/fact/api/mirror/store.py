"""
Writing the task mirror: upsert an issue read from GitHub with the rows it references, delete a row, link runs.

A task released from its hold as it is written resolves its `task_held` (`fact.api.notification_resolve`); one first
seen held, or becoming held, gets a `task_held` unless it has one or a run in progress (`fact.api.held_notifications`).

An issue is a full row when it carries a `fact:*` label and its repository is a project's task repository (`project`
given), its body kept as GitHub has it; otherwise it is kept as a minimal row, without a body, while a full row references it (`derived.refresh` drops it after). An
upsert from a read without relations (a REST listing) keeps the row's relations and trust, and when the issue changed
clears `relations_synced_at`, so the hydrate phase reads it first, and its trust, so it is not ready until then. Keys are matched case-insensitively.
"""

from collections.abc import Iterable
from datetime import UTC, datetime

from fact.api.filed_notifications import is_triaged, task_triaged
from fact.api.held_notifications import is_held, notify_held
from fact.api.mirror.issue import TRUSTED, UNTRUSTED, Issue, Ref
from fact.api.notification_resolve import task_released
from fact.core.models import Run
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks.github_fields import priority, work_type
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer


async def find(session: AsyncSession, key: str) -> MirroredTask | None:
    """Read one task's row, its body with it."""
    query = select(MirroredTask).where(func.lower(MirroredTask.key) == key.lower())
    return await session.scalar(query.options(undefer(MirroredTask.body)))


async def find_bare(session: AsyncSession, key: str) -> MirroredTask | None:
    """Read one task's row without its body, for a caller that does not use it."""
    return await session.scalar(select(MirroredTask).where(func.lower(MirroredTask.key) == key.lower()))


async def find_many(session: AsyncSession, keys: Iterable[str]) -> dict[str, MirroredTask]:
    """Rows by lower-cased key."""
    lowered = {k.lower() for k in keys}
    if not lowered:
        return {}
    rows = await session.scalars(select(MirroredTask).where(func.lower(MirroredTask.key).in_(lowered)))
    return {r.key.lower(): r for r in rows}


async def delete(session: AsyncSession, row: MirroredTask) -> None:
    """
    Remove the row; the database refuses while a run references it.

    `runs.task_id` is a foreign key (`IntegrityError`), enforced: `core/db.py` turns SQLite's `foreign_keys` on.

    For a row the mirror alone has no use for. Work that was done is kept: nothing sets `runs.task_id` to NULL to get
    a row out of the way.
    """
    await session.delete(row)


async def remove(session: AsyncSession, row: MirroredTask, reason: str = "deleted") -> bool:
    """
    Take a task its source no longer has out of the mirror; return False when a run references it and the row stays.

    A row no run references is deleted. One a run references is history: it stays, closed with `reason` (`deleted`, or
    `transferred` once the issue moved to another key), its runs still pointing at it.
    """
    if await session.scalar(select(Run.id).where(Run.task_id == row.id).limit(1)) is None:
        await session.delete(row)
        return True
    now = datetime.now(UTC)
    if (row.state, row.close_reason) != ("closed", reason):
        row.state, row.close_reason, row.closed_at = "closed", reason, now
    row.synced_at = row.relations_synced_at = now  # read: the hydrate phase asks again only once it is due
    row.due_since = None  # a scheduled task's fire is not owed once its file is gone
    return False


async def link_runs(session: AsyncSession, row: MirroredTask) -> None:
    """Point the task's runs not linked yet at its row."""
    await session.flush()
    await session.execute(
        update(Run)
        .where(func.lower(Run.task_key) == row.key.lower(), Run.task_id.is_(None))
        .values(task_id=row.id)
        .execution_options(synchronize_session=False)
    )


def aware(value: datetime | None) -> datetime | None:
    """SQLite gives naive datetimes back: read them as UTC."""
    return value.replace(tzinfo=UTC) if value is not None and value.tzinfo is None else value


def _new(key: str) -> MirroredTask:
    return MirroredTask(
        key=key,
        minimal=True,
        title="",
        labels=[],
        priority="medium",
        effective_priority="medium",
        sub_issues=[],
        blockers=[],
        depends_on=[],
        waiting_on=[],
        body=None,  # set, so a new row's is never read back from the database
    )


async def _ref(session: AsyncSession, ref: Ref, now: datetime) -> None:
    """Keep the state of an issue a row references; a new one becomes a minimal row."""
    row = await find_bare(session, ref.key)
    if row is None:
        row = _new(ref.key)
        row.repo = ref.key.removeprefix("gh:").split("#")[0]
        session.add(row)
    row.node_id = ref.node_id or row.node_id
    row.state, row.close_reason, row.synced_at = ref.state, ref.close_reason, now


async def _referenced(session: AsyncSession, keys: list[str]) -> None:
    """Add a minimal row, state not read yet, for each `Depends on` key the mirror lacks."""
    existing = await find_many(session, keys)
    for key in {k.lower(): k for k in keys if k.lower() not in existing}.values():
        row = _new(key)
        row.repo = key.removeprefix("gh:").split("#")[0]
        session.add(row)


def _trust(row: MirroredTask, issue: Issue) -> None:
    """Keep the issue's trust as judged; an issue a REST read saw changed is undecided until GraphQL reads it again."""
    if not issue.relations and aware(row.updated_at) == issue.updated_at:
        return
    trust, distrust = issue.trust, issue.trust.distrust if issue.trust else None
    decided = trust is not None and trust.decided
    row.trust = None if not decided else (UNTRUSTED if distrust else TRUSTED)
    row.untrusted_by, row.untrusted_how = (distrust.login, distrust.how) if distrust else (None, None)
    if row.trust == TRUSTED:
        row.trust_held_for = None  # released: a later untrusted change is held again, even by the same person


def _fill(row: MirroredTask, issue: Issue, project: str | None, now: datetime) -> None:
    full = project is not None and issue.fact_labelled
    _trust(row, issue)
    if aware(row.updated_at) != issue.updated_at and not issue.relations:
        row.relations_synced_at = None  # changed since: read its relations first
    row.minimal, row.project, row.repo = not full, project if full else None, issue.repo
    row.node_id = issue.node_id or row.node_id
    row.title, row.state, row.close_reason = issue.title, issue.state, issue.close_reason
    row.closed_at = issue.closed_at
    row.created_at = issue.created_at or row.created_at
    row.body = issue.body if full else None  # a minimal row keeps none
    row.labels, row.priority, row.work_type = issue.labels, priority(issue.labels), work_type(issue.labels)
    row.depends_on, row.updated_at, row.synced_at = issue.depends_on, issue.updated_at, now
    if issue.relations:
        row.parent = issue.parent.key if issue.parent else None
        row.sub_issues = [r.key for r in issue.sub_issues or []]
        row.blockers = [r.key for r in issue.blockers or []]
        row.relations_synced_at = now


async def upsert(session: AsyncSession, issue: Issue, project: str | None, now: datetime) -> MirroredTask:
    """
    Write `issue` (full when labeled in a task repository of `project`) and the issues it references.

    A task that loses its hold here (`fact:needs-human` removed, or the issue closed) resolves its `task_held`; one
    that gains it (or is first seen with it) gets one (`notify_held`). One triaged here (`fact:ready` or running, or
    closed) resolves its `task_filed`.
    """
    row = await find(session, issue.key)
    if row is None:
        row = _new(issue.key)
        session.add(row)
    was_held, was_triaged = is_held(row), is_triaged(row)
    _fill(row, issue, project, now)
    if not was_triaged and is_triaged(row):
        await task_triaged(session, row.key)
    if was_held and not is_held(row):
        await task_released(session, row.key)
    elif not was_held and is_held(row):
        await notify_held(session, row, now)
    if not row.minimal:
        refs = [*([issue.parent] if issue.parent else []), *(issue.sub_issues or []), *(issue.blockers or [])]
        for ref in refs:
            if ref.key.lower() != row.key.lower():
                await _ref(session, ref, now)
        await _referenced(session, [k for k in issue.depends_on if k.lower() != row.key.lower()])
        await link_runs(session, row)
    return row

"""
Save issues read from GitHub to the mirror: a batch compared with its rows, only what differs written.

An issue is a full row when it carries a `fact:*` label and its repository is a project's task repository, its body kept
as GitHub has it; otherwise it is kept as a minimal row, without a body, while a full row names it. Each issue a full
row names has a row too, a minimal one when the mirror lacked it, whose state is kept as read through the one naming it.

`save_issues` reads the batch's rows, those they name and the batch's links in a few queries, whatever the batch's size.
It writes the rows and links that differ (a link missing from the table differs), marks the batch as read in one
statement, and settles what the change moves on other tasks (`fact.api.mirror.derived.settle`). The caller commits:
the change and its effects are one transaction. No body is read; one is written when the issue's `updated_at` moved.

A read without relations (a REST listing) keeps the row's relations and trust, and when the issue changed clears
`relations_synced_at`, so the hydrate phase reads it first, and its trust, so it is not ready until then.

A task released from its hold resolves its `task_held` (`fact.api.notification_resolve`); one first seen held, or
becoming held, gets a `task_held` unless it has one or a run in progress (`fact.api.held_notifications`); one triaged
(`fact:ready` or running, or closed) resolves its `task_filed`.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from fact.api.filed_notifications import is_triaged, task_triaged
from fact.api.held_notifications import is_held, notify_held
from fact.api.mirror.affected import Reader
from fact.api.mirror.compute import Rows
from fact.api.mirror.derived import settle
from fact.api.mirror.issue import TRUSTED, UNTRUSTED, Issue, Ref
from fact.api.mirror.links import load_links, lowered, references
from fact.api.mirror.repos import SyncedRepos, learn
from fact.api.mirror.store import aware, link_runs, minimal_row, remove
from fact.api.notification_resolve import task_released
from fact.core.task_mirror_models import MirroredTask, distinct_keys
from fact.core.tasks.github_fields import priority, work_type
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

# GitHub's `updated_at` counts whole seconds: a row read this soon after it may have missed an edit of the same second
SAME_SECOND = timedelta(seconds=2)
_RULES_READ = {"state", "close_reason", "labels", "minimal", "parent"}  # what `compute.set_blocking` reads of a row
_LISTS = ("sub_issues", "blockers", "depends_on")


@dataclass
class _Effects:
    """What a save changed that other rows depend on: `settle`'s sets of keys."""

    changed: set[str] = field(default_factory=set)
    moved: set[str] = field(default_factory=set)
    loose: set[str] = field(default_factory=set)


def _refs(issue: Issue) -> list[Ref]:
    return [*([issue.parent] if issue.parent else []), *(issue.sub_issues or []), *(issue.blockers or [])]


async def save_issues(
    session: AsyncSession,
    issues: Iterable[Issue],
    synced: SyncedRepos,
    now: datetime,
    gone: Mapping[str, str] | None = None,
) -> Rows:
    """
    Save `issues`, read from GitHub no earlier than `now`, with what they move on other tasks; the caller commits.

    `gone`: the keys of tasks GitHub has no longer, each with why (`deleted`, `transferred`), taken out of the mirror
    (`store.remove`). Return the rows read, by lower-cased key.
    """
    batch, gone = {i.key.lower(): i for i in issues}, gone or {}
    await learn(session, synced, {i.repo for i in batch.values()})  # one moved to another project's stays that one's
    full = [i for i in batch.values() if i.fact_labelled and synced.project_of(i.repo) is not None]
    named = [k for i in full for k in [*(r.key for r in _refs(i)), *i.depends_on]]
    await session.flush()
    reader, effects = Reader(session), _Effects()
    await reader.rows([*batch, *gone, *named])
    await load_links(session, [row for k in [*batch, *lowered(gone)] if (row := reader.found.get(k)) is not None])
    for key, reason in gone.items():
        await _remove(reader, effects, key.lower(), reason)
    await session.flush()  # deleted before a minimal row is added for one the batch still names: the key is unique
    for issue in batch.values():
        await _save(reader, effects, issue, synced.project_of(issue.repo), now)
    _save_named(reader, effects, full, skip=batch.keys())
    rows = [reader.found[k] for k in batch]
    await session.flush()
    await link_runs(session, [row for row in rows if not row.minimal])
    await _mark_read(session, rows, batch, now)
    await settle(reader, effects.changed, effects.moved - effects.changed, effects.loose)
    return reader.found


async def _mark_read(
    session: AsyncSession, rows: list[MirroredTask], batch: Mapping[str, Issue], now: datetime
) -> None:
    """Set when the rows were read, with one statement for those read with their relations and one for the others."""
    for relations in (True, False):
        ids = [row.id for row in rows if batch[row.key.lower()].relations is relations]
        if ids:
            read = {"synced_at": now} | ({"relations_synced_at": now} if relations else {})
            await session.execute(update(MirroredTask).where(MirroredTask.id.in_(ids)).values(read))


async def _remove(reader: Reader, effects: _Effects, key: str, reason: str) -> None:
    row = reader.found.get(key)
    if row is None:
        return
    effects.changed.add(key)
    effects.loose |= references(row)
    if await remove(reader.session, row, reason):
        del reader.found[key]


async def _save(reader: Reader, effects: _Effects, issue: Issue, project: str | None, now: datetime) -> None:
    session, key = reader.session, issue.key.lower()
    row = reader.found.get(key)
    new = row is None
    if row is None:
        row = minimal_row(issue.key)
        session.add(row)
        reader.keep(row)
    was_held, was_triaged, before = is_held(row), is_triaged(row), set() if row.minimal else references(row)
    differs = _fill(row, issue, project, body_missing=new or key in reader.bodiless)
    if new or differs & _RULES_READ or differs.intersection(_LISTS):
        effects.changed.add(key)
    effects.loose |= before - (set() if row.minimal else references(row))
    if row.minimal:
        effects.loose.add(key)
    if not was_triaged and is_triaged(row):
        await task_triaged(session, row.key)
    if was_held and not is_held(row):
        await task_released(session, row.key)
    elif not was_held and is_held(row):
        await notify_held(session, row, now)


def _save_named(reader: Reader, effects: _Effects, issues: list[Issue], skip: Iterable[str]) -> None:
    """Keep the state of each issue `issues` name, but those of `skip` (read themselves); a new one gets a minimal row."""
    refs = {ref.key.lower(): ref for issue in issues for ref in _refs(issue)}
    names = {k.lower(): k for issue in issues for k in issue.depends_on} | {k: ref.key for k, ref in refs.items()}
    for key in names.keys() - set(skip):
        row, ref = reader.found.get(key), refs.get(key)
        if row is None:
            row = minimal_row(names[key])
            reader.session.add(row)
            reader.keep(row)
            effects.moved.add(key)
        if ref is None:  # a `Depends on`: its state is not read yet
            continue
        state = {"state": ref.state, "close_reason": ref.close_reason}
        if _assign(row, state | {"node_id": ref.node_id or row.node_id}) & state.keys():
            effects.moved.add(key)


def _assign(row: MirroredTask, values: Mapping[str, object]) -> set[str]:
    """Set the row's `values` that differ; return their names."""
    differs = set()
    for name, value in values.items():
        current = getattr(row, name)
        if (aware(current) if isinstance(current, datetime) else current) != value:
            setattr(row, name, value)
            differs.add(name)
    return differs


def _trust(row: MirroredTask, issue: Issue) -> dict[str, object]:
    """Return the issue's trust as judged; undecided for one a REST read saw changed, until GraphQL reads it again."""
    trust, distrust = issue.trust, issue.trust.distrust if issue.trust else None
    decided = trust is not None and trust.decided
    judged = None if not decided else (UNTRUSTED if distrust else TRUSTED)
    how: dict[str, object] = {"trust": judged, "untrusted_by": None, "untrusted_how": None}
    if distrust:
        how |= {"untrusted_by": distrust.login, "untrusted_how": distrust.how}
    # released once trusted: a later untrusted change is held again, even by the same person
    return how | {"trust_held_for": None if judged == TRUSTED else row.trust_held_for}


def _fill(row: MirroredTask, issue: Issue, project: str | None, *, body_missing: bool) -> set[str]:
    """Write what differs of the issue to its row, its links with it; return the names of what did."""
    full, was_minimal = project is not None and issue.fact_labelled, row.minimal
    updated = aware(row.updated_at) != issue.updated_at
    values: dict[str, object] = {
        "minimal": not full,
        "project": project if full else None,
        "repo": issue.repo,
        "node_id": issue.node_id or row.node_id,
        "title": issue.title,
        "state": issue.state,
        "close_reason": issue.close_reason,
        "closed_at": issue.closed_at,
        "created_at": issue.created_at or aware(row.created_at),
        "labels": row.labels if sorted(row.labels or []) == sorted(issue.labels) else issue.labels,
        "priority": priority(issue.labels),
        "work_type": work_type(issue.labels),
        "updated_at": issue.updated_at,
    }
    if issue.relations or updated:
        values |= _trust(row, issue)
    if updated and not issue.relations:
        values["relations_synced_at"] = None  # changed since: its relations are read first
    if full and (body_missing or was_minimal or updated or _read_too_soon(row)):
        row.body = issue.body
    elif not full and not was_minimal:
        row.body = None  # a minimal row keeps none
    return _assign(row, values) | _link(row, issue)


def _read_too_soon(row: MirroredTask) -> bool:
    """Whether the row was last read within the second its issue was updated in, so an edit since shows no new time."""
    read, updated = aware(row.synced_at), aware(row.updated_at)
    return read is not None and updated is not None and read - updated < SAME_SECOND


def _link(row: MirroredTask, issue: Issue) -> set[str]:
    """Make the row's links name what the issue names, touching only those that differ; return which lists did."""
    wanted = {"depends_on": issue.depends_on}
    if issue.relations:
        wanted |= {"sub_issues": [r.key for r in issue.sub_issues or []]}
        wanted |= {"blockers": [r.key for r in issue.blockers or []]}
    differs = set()
    for name, keys in wanted.items():
        if getattr(row, name) != distinct_keys(keys):
            setattr(row, name, keys)
            differs.add(name)
    parent = issue.parent.key if issue.parent else None
    if issue.relations and row.linked_parent != parent:
        row.parent = parent
        differs.add("parent")
    return differs

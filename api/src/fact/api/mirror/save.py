"""
Save issues read from GitHub to the mirror: a batch compared with its rows, only what differs written.

An issue is a full row when it carries a `fact:*` label and its repository is a project's task repository, its body kept
as GitHub has it; otherwise it is kept as a minimal row, without a body, while a full row names it. Each issue a full
row names has a row too, a minimal one when the mirror lacked it, whose state is kept as read through the one naming it.

`save_issues` reads the batch's rows, those they name and the batch's links in a few queries, whatever the batch's size.
It writes the rows and links that differ (a link missing from the table differs), marks what it wrote as read in one
statement (every issue of the batch with `mark_unchanged`), and settles what the change moves on other tasks
(`fact.api.mirror.derived.settle`). The caller commits: the change and its effects are one transaction. No body is read;
one is written when the issue's `updated_at` moved, and compared in the database when the row was read within that second.

A row read from GitHub since `now` is left as it is: two reads may be saved in the other order than they were made. An
issue named for the first time whose state nothing tells (a `Depends on`) goes on the to-read list (`mirror.to_read`).

A task released from its hold resolves its `task_held` (`fact.api.notification_resolve`); one first seen held, or
becoming held, gets a `task_held` unless it has one or a run in progress (`fact.api.held_notifications`); one triaged
(`fact:ready` or running, or closed) resolves its `task_filed`.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from fact.api.filed_notifications import is_triaged, task_triaged
from fact.api.held_notifications import is_held, notify_held
from fact.api.mirror import to_read
from fact.api.mirror.affected import Reader
from fact.api.mirror.compute import Rows
from fact.api.mirror.derived import settle
from fact.api.mirror.issue import TRUSTED, UNTRUSTED, Issue, Ref
from fact.api.mirror.links import load_links, lowered, references
from fact.api.mirror.repos import SyncedRepos, learn
from fact.api.mirror.store import link_runs, minimal_row, remove
from fact.api.notification_resolve import task_released
from fact.core.task_mirror_models import MirroredTask, distinct_keys
from fact.core.tasks.github_fields import priority, work_type
from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

# GitHub's `updated_at` counts whole seconds: a row read this soon after it may have missed an edit of the same second
SAME_SECOND = timedelta(seconds=2)
# what `compute.set_blocking` reads of a row
_RULES_READ = {"state", "close_reason", "labels", "minimal", "parent", "hidden_blocker", "hidden_sub_issue"}
_LISTS = ("sub_issues", "blockers", "depends_on")


@dataclass
class _Effects:
    """What a save changed that other rows depend on: `settle`'s sets of keys."""

    changed: set[str] = field(default_factory=set)
    moved: set[str] = field(default_factory=set)
    loose: set[str] = field(default_factory=set)


def _refs(issue: Issue) -> list[Ref]:
    return [*([issue.parent] if issue.parent else []), *issue.sub_issues, *issue.blockers]


@dataclass(frozen=True)
class Saved:
    rows: Rows  # the rows read and written, by lower-cased key
    differs: dict[str, set[str]]  # by lower-cased key, the fields that differed of each issue that did
    woken: set[str]  # the projects where something `start_next` reads changed, on these tasks or on others


async def save_issues(  # noqa: PLR0913 - what was read, when, and how to mark it
    session: AsyncSession,
    issues: Iterable[Issue],
    synced: SyncedRepos,
    now: datetime,
    gone: Mapping[str, str] | None = None,
    *,
    mark_unchanged: bool = True,
) -> Saved:
    """
    Save `issues`, read from GitHub no earlier than `now`, with what they move on other tasks; the caller commits.

    `gone`: the keys of tasks GitHub has no longer, each with why (`deleted`, `transferred`), taken out of the mirror
    (`store.remove`). Without `mark_unchanged`, an issue that did not change writes nothing, not even when it was read.
    """
    batch, gone = {i.key.lower(): i for i in issues}, gone or {}
    await learn(session, synced, {i.repo for i in batch.values()})  # one moved to another project's stays that one's
    full = [i for i in batch.values() if i.fact_labelled and synced.project_of(i.repo) is not None]
    named = [k for i in full for k in [*(r.key for r in _refs(i)), *i.depends_on]]
    await session.flush()
    reader, effects = Reader(session), _Effects()
    await reader.rows([*batch, *gone, *named])
    batch = {k: i for k, i in batch.items() if not _read_since(reader.found.get(k), now)}
    full = [i for i in full if i.key.lower() in batch]
    await load_links(session, [row for k in [*batch, *lowered(gone)] if (row := reader.found.get(k)) is not None])
    for key, reason in gone.items():
        await _remove(reader, effects, key.lower(), reason)
    await session.flush()  # deleted before a minimal row is added for one the batch still names: the key is unique
    edited, differs = await _edited(reader, batch), dict[str, set[str]]()
    for key, issue in batch.items():
        if fields := await _save(reader, effects, issue, synced.project_of(issue.repo), now, edited=key in edited):
            differs[key] = fields
    unread = _save_named(reader, effects, full, batch.keys(), now)
    rows = [reader.found[k] for k in batch]
    await session.flush()
    await link_runs(session, [row for row in rows if not row.minimal])
    await _mark_read(session, [row for row in rows if mark_unchanged or row.key.lower() in differs], now)
    await settle(reader, effects.changed, effects.moved - effects.changed, effects.loose)
    await to_read.add(session, unread & reader.found.keys())
    return Saved(reader.found, differs, reader.woken())


def _read_since(row: MirroredTask | None, now: datetime) -> bool:
    """Whether the row was read from GitHub after `now`: what was read then is older."""
    read = row.synced_at if row is not None else None
    return read is not None and read > now


async def _edited(reader: Reader, batch: Mapping[str, Issue]) -> set[str]:
    """Return the issues whose `updated_at` cannot show an edit of their body, and whose body differs from the row's."""
    unsure = {
        row.id: (key, issue.body)
        for key, issue in batch.items()
        if (row := reader.found.get(key)) is not None and not row.minimal and _read_too_soon(row)
    }
    if not unsure:
        return set()
    differs = [and_(MirroredTask.id == i, MirroredTask.body.is_distinct_from(body)) for i, (_, body) in unsure.items()]
    return {unsure[i][0] for i in await reader.session.scalars(select(MirroredTask.id).where(or_(*differs)))}


async def _mark_read(session: AsyncSession, rows: list[MirroredTask], now: datetime) -> None:
    """Set when the rows were read, with one statement."""
    if rows:
        read = {"synced_at": now, "relations_synced_at": now}
        await session.execute(update(MirroredTask).where(MirroredTask.id.in_([row.id for row in rows])).values(read))


async def _remove(reader: Reader, effects: _Effects, key: str, reason: str) -> None:
    row = reader.found.get(key)
    if row is None:
        return
    effects.changed.add(key)
    effects.loose |= references(row)
    if await remove(reader.session, row, reason):
        del reader.found[key]


async def _save(  # noqa: PLR0913 - the issue, whose it is, and what its save moves
    reader: Reader, effects: _Effects, issue: Issue, project: str | None, now: datetime, *, edited: bool
) -> set[str]:
    """Write the issue to its row; return the fields that differed (`missing`: the mirror had no row of it)."""
    session, key = reader.session, issue.key.lower()
    row = reader.found.get(key)
    new = row is None
    if row is None:
        row = minimal_row(issue.key)
        session.add(row)
        reader.keep(row)
    was_held, was_triaged, before = is_held(row), is_triaged(row), set() if row.minimal else references(row)
    differs = _fill(row, issue, project, body_missing=new or key in reader.bodiless or edited)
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
    return {"missing"} if new else differs


def _save_named(reader: Reader, effects: _Effects, issues: list[Issue], skip: Iterable[str], now: datetime) -> set[str]:
    """
    Keep the state of each issue `issues` name, but those of `skip` (read themselves); a new one gets a minimal row.

    Return the new ones whose state nothing read yet (a `Depends on`), lower-cased.
    """
    unread = set[str]()
    refs = {ref.key.lower(): ref for issue in issues for ref in _refs(issue)}
    names = {k.lower(): k for issue in issues for k in issue.depends_on} | {k: ref.key for k, ref in refs.items()}
    for key in names.keys() - set(skip):
        row, ref = reader.found.get(key), refs.get(key)
        if row is None:
            row = minimal_row(names[key])
            reader.session.add(row)
            reader.keep(row)
            effects.moved.add(key)
            if ref is None:
                unread.add(key)
        if ref is None or _read_since(row, now):  # a `Depends on`, whose state its own read tells, or a later read
            continue
        state = {"state": ref.state, "close_reason": ref.close_reason}
        if _assign(row, state | {"node_id": ref.node_id or row.node_id}) & state.keys():
            effects.moved.add(key)
    return unread


def _assign(row: MirroredTask, values: Mapping[str, object]) -> set[str]:
    """Set the row's `values` that differ; return their names."""
    differs = set()
    for name, value in values.items():
        current = getattr(row, name)
        if current != value:
            setattr(row, name, value)
            differs.add(name)
    return differs


def _trust(row: MirroredTask, issue: Issue) -> dict[str, object]:
    """Return the issue's trust as judged."""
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
    updated = row.updated_at != issue.updated_at
    values: dict[str, object] = {
        "minimal": not full,
        "project": project if full else None,
        "repo": issue.repo,
        "node_id": issue.node_id or row.node_id,
        "title": issue.title,
        "state": issue.state,
        "close_reason": issue.close_reason,
        "closed_at": issue.closed_at,
        "created_at": issue.created_at or row.created_at,
        "labels": row.labels if sorted(row.labels or []) == sorted(issue.labels) else issue.labels,
        "priority": priority(issue.labels),
        "work_type": work_type(issue.labels),
        "updated_at": issue.updated_at,
        "hidden_blocker": issue.hidden_blocker,
        "hidden_sub_issue": issue.hidden_sub_issue,
    } | _trust(row, issue)
    if full and (body_missing or was_minimal or updated):
        row.body = issue.body
    elif not full and not was_minimal:
        row.body = None  # a minimal row keeps none
    return _assign(row, values) | _link(row, issue) | ({"body"} if full and body_missing else set())


def _read_too_soon(row: MirroredTask) -> bool:
    """Whether the row was last read within the second its issue was updated in, so an edit since shows no new time."""
    read, updated = row.synced_at, row.updated_at
    return read is not None and updated is not None and read - updated < SAME_SECOND


def _link(row: MirroredTask, issue: Issue) -> set[str]:
    """Make the row's links name what the issue names, touching only those that differ; return which lists did."""
    wanted = {
        "depends_on": issue.depends_on,
        "sub_issues": [r.key for r in issue.sub_issues],
        "blockers": [r.key for r in issue.blockers],
    }
    differs = set()
    for name, keys in wanted.items():
        if getattr(row, name) != distinct_keys(keys):
            setattr(row, name, keys)
            differs.add(name)
    parent = issue.parent.key if issue.parent else None
    if row.linked_parent != parent:
        row.parent = parent
        differs.add("parent")
    return differs

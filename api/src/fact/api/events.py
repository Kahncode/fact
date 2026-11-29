"""
Change hints for open pages (`docs/spec/11-ui-and-notifications.md`, Frontend tech): an in-process broker.

The API is one process in v0, so a write and the pages streaming from it meet here. Every session of the API's
factory (`session_factory(engine, session_class(broker))`) collects the runs, steps, notifications and projects a transaction
inserts, changes or deletes, and publishes one `ChangeEvent` for each once it commits: a hint to refetch, not the
data. Bulk `UPDATE`s bypass the ORM's tracking, so their callers name the rows with `changed`. Artifact appends wake
the output streams watching their key (`touch`).

Nothing here is durable: a client that reconnects refetches what it shows, so a lost hint costs nothing.
"""

import asyncio
import weakref
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from enum import StrEnum
from typing import Any

from fact.core.logging import get_logger
from fact.core.models import Notification, Project, Run, Step
from pydantic import BaseModel
from sqlalchemy import event, select
from sqlalchemy.orm import Session

log = get_logger(__name__)

QUEUE_MAX = 1000  # a subscriber this far behind is dropped; its client reconnects and refetches
PENDING = "fact.events.pending"  # `Session.info` key: (type, id) -> project id, published at commit


class ChangeType(StrEnum):
    RUN = "run"
    STEP = "step"
    NOTIFICATION = "notification"
    PROJECT = "project"


class ChangeEvent(BaseModel):
    """Something changed: refetch it. `project` is the project's name, None for a notification about none."""

    type: ChangeType
    id: str
    project: str | None


class Subscription:
    """One `/stream` client's queue; None in it means it fell behind and should end."""

    def __init__(self) -> None:
        self.queue: asyncio.Queue[ChangeEvent | None] = asyncio.Queue(QUEUE_MAX + 1)

    def put(self, item: ChangeEvent) -> None:
        if self.queue.qsize() >= QUEUE_MAX:
            log.warning("stream_subscriber_dropped", queued=self.queue.qsize())
            while not self.queue.empty():
                self.queue.get_nowait()
            self.queue.put_nowait(None)
            return
        self.queue.put_nowait(item)


class Broker:
    """Fans change events out to `/stream` subscribers, and wakes output streams watching a key or a step id."""

    def __init__(self) -> None:
        # Weak: a subscription made by a request that never started streaming goes away with it.
        self._subscriptions: weakref.WeakSet[Subscription] = weakref.WeakSet()
        self._watches: dict[str, set[asyncio.Event]] = {}

    def subscribe(self) -> Subscription:
        subscription = Subscription()
        self._subscriptions.add(subscription)
        return subscription

    def unsubscribe(self, subscription: Subscription) -> None:
        self._subscriptions.discard(subscription)

    def publish(self, change: ChangeEvent) -> None:
        for subscription in list(self._subscriptions):
            subscription.put(change)
        self.touch(change.id)

    def touch(self, name: str) -> None:
        """Wake whoever watches `name` (an artifact key, or the id of a changed row)."""
        for woken in self._watches.get(name, ()):
            woken.set()

    @contextmanager
    def watch(self, *names: str) -> Iterator[asyncio.Event]:
        """Return an event set whenever one of `names` is touched; the watcher clears it before it looks again."""
        woken = asyncio.Event()
        for name in names:
            self._watches.setdefault(name, set()).add(woken)
        try:
            yield woken
        finally:
            for name in names:
                watchers = self._watches.get(name, set())
                watchers.discard(woken)
                if not watchers:
                    self._watches.pop(name, None)


def changed(session: Any, kind: ChangeType, ids: Iterable[str | int], project_id: int | None) -> None:  # noqa: ANN401
    """Record rows a bulk statement changed, to publish once the session commits (a no-op outside the API)."""
    pending = session.info.setdefault(PENDING, {})
    for row_id in ids:
        pending.setdefault((kind, str(row_id)), project_id)


def _tracked(obj: object) -> tuple[ChangeType, str, int | None] | None:
    match obj:
        case Run():
            return ChangeType.RUN, obj.id, obj.project_id
        case Step():
            return ChangeType.STEP, obj.id, None  # its run's project, looked up at flush
        case Notification():
            return ChangeType.NOTIFICATION, str(obj.id), obj.project_id
        case Project():
            return ChangeType.PROJECT, str(obj.id), obj.id
    return None


def _after_flush(session: Session, _context: object) -> None:
    pending: dict[tuple[ChangeType, str], int | None] = session.info.setdefault(PENDING, {})
    dirty = [o for o in session.dirty if session.is_modified(o, include_collections=False)]
    steps: dict[str, str] = {}
    for obj in (*session.new, *dirty, *session.deleted):
        if (tracked := _tracked(obj)) is None:
            continue
        kind, row_id, project_id = tracked
        pending.setdefault((kind, row_id), project_id)
        if isinstance(obj, Step):
            steps[row_id] = obj.run_id
    if steps:
        with session.no_autoflush:
            rows = session.execute(select(Run.id, Run.project_id).where(Run.id.in_(set(steps.values()))))
            projects = dict(rows.all())
        for step_id, run_id in steps.items():
            pending[ChangeType.STEP, step_id] = projects.get(run_id)


def _project_names(session: Session, pending: dict[tuple[ChangeType, str], int | None]) -> dict[int, str]:
    ids = {p for p in pending.values() if p is not None}
    if not ids:
        return {}
    with session.no_autoflush:
        return dict(session.execute(select(Project.id, Project.name).where(Project.id.in_(ids))).all())


def session_class(broker: Broker) -> type[Session]:
    """Make a `Session` subclass for one app whose commits publish to `broker`; other sessions are untouched."""
    cls = type("BrokerSession", (Session,), {})
    names: dict[int, str] = {}

    def before_commit(session: Session) -> None:
        session.flush()  # what is still pending must be collected before the commit
        pending = session.info.get(PENDING, {})
        missing = {p for p in pending.values() if p is not None and p not in names}
        if missing:
            names.update(_project_names(session, {k: v for k, v in pending.items() if v in missing}))

    def after_commit(session: Session) -> None:
        pending = session.info.pop(PENDING, {})
        for (kind, row_id), project_id in pending.items():
            broker.publish(ChangeEvent(type=kind, id=row_id, project=names.get(project_id) if project_id else None))

    def after_rollback(session: Session) -> None:
        session.info.pop(PENDING, None)

    event.listen(cls, "after_flush", _after_flush)
    event.listen(cls, "before_commit", before_commit)
    event.listen(cls, "after_commit", after_commit)
    event.listen(cls, "after_rollback", after_rollback)
    return cls

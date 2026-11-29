"""
Change hints for open pages (`docs/spec/11-ui-and-notifications.md`, Frontend tech): an in-process broker.

The API is one process in v0, so a write and the pages streaming from it meet here. Every session of the API's
factory (`session_factory(engine, session_class(broker))`) collects the runs, steps, notifications and projects a transaction
inserts, changes or deletes, and publishes one `ChangeEvent` for each once it commits: a hint to refetch, not the
data. Bulk `UPDATE`s bypass the ORM's tracking, so their callers name the rows with `changed`. Artifact appends wake
the output streams watching their key (`touch`).

Writers in another process (the task sync pass, `python -m fact.api.sync`) build their sessions on a `Forwarder`
instead, which posts what they commit to `POST /api/v1/stream/events` so the API's broker publishes it.

Nothing here is durable: a client that reconnects refetches what it shows, so a lost hint costs nothing.
"""

import asyncio
import weakref
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from enum import StrEnum
from typing import Any, Protocol, Self

import httpx
from fact.core.logging import get_logger
from fact.core.models import Notification, Project, Run, Step
from pydantic import BaseModel
from sqlalchemy import event, select
from sqlalchemy.orm import Session

log = get_logger(__name__)

FORWARD_PATH = "/api/v1/stream/events"
FORWARD_TIMEOUT_S = 5.0
QUEUE_MAX = 1000  # a subscriber this far behind is dropped; its client reconnects and refetches
PENDING = "fact.events.pending"  # `Session.info` key: (type, id) -> (project id, run id), published at commit
HOME = "home"
NOTIFICATIONS = "notifications"


class ChangeType(StrEnum):
    RUN = "run"
    STEP = "step"
    NOTIFICATION = "notification"
    PROJECT = "project"


class ChangeEvent(BaseModel):
    """
    Something changed: refetch it. `project` is the project's name, None for a notification about none.

    `run` is the run a hint is about (the run's own id for a run; a step's or a notification's run), None for none.
    """

    type: ChangeType
    id: str
    project: str | None
    run: str | None = None


class Topic(BaseModel, frozen=True):
    """
    What a `/stream` client subscribes to: `project:<name>`, `run:<id>`, `home` or `notifications` (`parse`).

    - `project:<name>`: every hint of that project (its runs, their steps, its notifications, the project itself).
    - `run:<id>`: that run and its steps (its notifications come with `notifications`).
    - `home`: the cross-project rows Home, the Runs and Projects pages and the global inbox show: every hint (a run
      row shows its current stage and cost, which its steps change).
    - `notifications`: every notification hint and nothing else, for the shell's badge and desktop notifications on
      any page (organizations will scope it, M5.2).
    """

    kind: str
    value: str = ""

    @classmethod
    def parse(cls, text: str) -> Self | None:
        """Return the topic `text` names, or None for an unknown one."""
        if text in {HOME, NOTIFICATIONS}:
            return cls(kind=text)
        kind, sep, value = text.partition(":")
        if sep and value and kind in {"project", "run"}:
            return cls(kind=kind, value=value)
        return None

    def matches(self, change: ChangeEvent) -> bool:
        match self.kind:
            case "project":
                return change.project == self.value
            case "run":
                return change.type in {ChangeType.RUN, ChangeType.STEP} and change.run == self.value
            case "notifications":
                return change.type == ChangeType.NOTIFICATION
            case _:
                return True


class Subscription:
    """One `/stream` client's topics and queue; None in the queue means it fell behind and should end."""

    def __init__(self, topics: Iterable[Topic]) -> None:
        self.topics = frozenset(topics)
        self.queue: asyncio.Queue[ChangeEvent | None] = asyncio.Queue(QUEUE_MAX + 1)

    def wants(self, change: ChangeEvent) -> bool:
        return any(topic.matches(change) for topic in self.topics)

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

    def subscribe(self, topics: Iterable[Topic]) -> Subscription:
        subscription = Subscription(topics)
        self._subscriptions.add(subscription)
        return subscription

    def unsubscribe(self, subscription: Subscription) -> None:
        self._subscriptions.discard(subscription)

    def publish(self, change: ChangeEvent) -> None:
        for subscription in list(self._subscriptions):
            if subscription.wants(change):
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


class Publisher(Protocol):
    def publish(self, change: ChangeEvent) -> None: ...


class Forwarder:
    """
    Publishes from another process: posts each committed change to the API's broker (`POST /stream/events`).

    Changes are sent in the background as they commit, a batch per request; a failed post is logged and dropped,
    since a hint is only a hint (an API that is down has no open pages to tell).
    """

    def __init__(self, client: httpx.AsyncClient) -> None:
        self.client = client
        self._queue: asyncio.Queue[ChangeEvent | None] = asyncio.Queue()  # None: the writer is done
        self._task: asyncio.Task[None] | None = None

    def publish(self, change: ChangeEvent) -> None:
        self._queue.put_nowait(change)  # called at commit, on the event loop's thread (SQLAlchemy's greenlet)

    async def __aenter__(self) -> Self:
        """Start sending in the background."""
        self._task = asyncio.create_task(self._send())
        return self

    async def __aexit__(self, *_exc: object) -> None:
        """Send what is left, then stop."""
        self._queue.put_nowait(None)
        if self._task is not None:
            await self._task

    async def _send(self) -> None:
        done = False
        while not done:
            batch = [await self._queue.get()]  # wait for one, then send it with whatever came meanwhile
            while not self._queue.empty():
                batch.append(self._queue.get_nowait())
            done = None in batch
            if changes := [c for c in batch if c is not None]:
                await self._post(changes)

    async def _post(self, changes: list[ChangeEvent]) -> None:
        body = [c.model_dump(mode="json") for c in changes]
        try:
            (await self.client.post(FORWARD_PATH, json=body, timeout=FORWARD_TIMEOUT_S)).raise_for_status()
        except httpx.HTTPError as exc:
            log.warning("stream_forward_failed", changes=len(changes), error=str(exc))


type Pending = dict[tuple[ChangeType, str], tuple[int | None, str | None]]  # (type, id) -> (project id, run id)


def changed(
    session: Any,  # noqa: ANN401
    kind: ChangeType,
    ids: Iterable[str | int],
    project_id: int | None,
    run_id: str | None = None,
) -> None:
    """
    Record rows a bulk statement changed, to publish once the session commits (a no-op outside the API).

    Runs and notifications only: a step's hint needs its run, which the ORM's tracking reads. `run_id` is a
    notification's run; a run's is its own id.
    """
    pending: Pending = session.info.setdefault(PENDING, {})
    for row_id in ids:
        pending.setdefault((kind, str(row_id)), (project_id, str(row_id) if kind == ChangeType.RUN else run_id))


def _tracked(obj: object) -> tuple[ChangeType, str, int | None, str | None] | None:
    match obj:
        case Run():
            return ChangeType.RUN, obj.id, obj.project_id, obj.id
        case Step():
            return ChangeType.STEP, obj.id, None, obj.run_id  # its run's project, looked up at flush
        case Notification():
            return ChangeType.NOTIFICATION, str(obj.id), obj.project_id, obj.run_id
        case Project():
            return ChangeType.PROJECT, str(obj.id), obj.id, None
    return None


def _after_flush(session: Session, _context: object) -> None:
    pending: Pending = session.info.setdefault(PENDING, {})
    dirty = [o for o in session.dirty if session.is_modified(o, include_collections=False)]
    steps: dict[str, str] = {}
    for obj in (*session.new, *dirty, *session.deleted):
        if (tracked := _tracked(obj)) is None:
            continue
        kind, row_id, project_id, run_id = tracked
        pending.setdefault((kind, row_id), (project_id, run_id))
        if isinstance(obj, Step):
            steps[row_id] = obj.run_id
    if steps:
        with session.no_autoflush:
            rows = session.execute(select(Run.id, Run.project_id).where(Run.id.in_(set(steps.values()))))
            projects = dict(rows.all())
        for step_id, run_id in steps.items():
            pending[ChangeType.STEP, step_id] = (projects.get(run_id), run_id)


def _project_names(session: Session, pending: Pending) -> dict[int, str]:
    ids = {p for p, _ in pending.values() if p is not None}
    if not ids:
        return {}
    with session.no_autoflush:
        return dict(session.execute(select(Project.id, Project.name).where(Project.id.in_(ids))).all())


def session_class(broker: Publisher) -> type[Session]:
    """Make a `Session` subclass whose commits publish to `broker` (the app's, or a `Forwarder`); others are untouched."""
    cls = type("BrokerSession", (Session,), {})
    names: dict[int, str] = {}

    def before_commit(session: Session) -> None:
        session.flush()  # what is still pending must be collected before the commit
        pending: Pending = session.info.get(PENDING, {})
        missing = {p for p, _ in pending.values() if p is not None and p not in names}
        if missing:
            names.update(_project_names(session, {k: v for k, v in pending.items() if v[0] in missing}))

    def after_commit(session: Session) -> None:
        pending: Pending = session.info.pop(PENDING, {})
        for (kind, row_id), (project_id, run_id) in pending.items():
            project = names.get(project_id) if project_id else None
            broker.publish(ChangeEvent(type=kind, id=row_id, project=project, run=run_id))

    def after_rollback(session: Session) -> None:
        session.info.pop(PENDING, None)

    event.listen(cls, "after_flush", _after_flush)
    event.listen(cls, "before_commit", before_commit)
    event.listen(cls, "after_commit", after_commit)
    event.listen(cls, "after_rollback", after_rollback)
    return cls

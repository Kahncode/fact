"""
What `/stream` carries and to whom (`fact.api.events`): change hints, the topics a client names and its scope.
"""

import asyncio
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Self

from fact.core.logging import get_logger
from pydantic import BaseModel

log = get_logger(__name__)

QUEUE_MAX = 1000  # a subscriber this far behind is dropped; its client reconnects and refetches
HOME = "home"
NOTIFICATIONS = "notifications"


class ChangeType(StrEnum):
    RUN = "run"
    STEP = "step"
    NOTIFICATION = "notification"
    PROJECT = "project"
    TASK = "task"  # its row in the task mirror, `id` its key: what a list or its page shows of it changed
    CHAT = "chat"  # its agent or fact said something in it, `id` its run: a card where the person uses fact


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

    - `project:<name>`: every hint of that project (its runs, their steps, its notifications, its tasks, the project itself).
    - `run:<id>`: that run and its steps (its notifications come with `notifications`).
    - `home`: the cross-project rows Home, the Runs and Projects pages and the global inbox show: every hint (a run
      row shows its current stage and cost, which its steps change).
    - `notifications`: every notification hint and chat reply, and nothing else, for what the shell shows on any page.

    A person hears only of their own projects whatever the topic (`Scope`, from `listed`).
    """

    topic_type: str
    value: str = ""

    @classmethod
    def parse(cls, text: str) -> Self | None:
        """Return the topic `text` names, or None for an unknown one."""
        if text in {HOME, NOTIFICATIONS}:
            return cls(topic_type=text)
        topic_type, sep, value = text.partition(":")
        if sep and value and topic_type in {"project", "run"}:
            return cls(topic_type=topic_type, value=value)
        return None

    def matches(self, change: ChangeEvent) -> bool:
        match self.topic_type:
            case "project":
                return change.project == self.value
            case "run":
                return change.type in {ChangeType.RUN, ChangeType.STEP} and change.run == self.value
            case "notifications":
                return change.type in {ChangeType.NOTIFICATION, ChangeType.CHAT}
            case _:
                return True


@dataclass(frozen=True)
class Scope:
    """
    The projects a subscriber may hear of: `projects` by name (None: every one), and hints about no project or not.

    A person's is what `listed` lets through (`fact.api.auth.access`); the service's and an anonymous visitor's
    (one public project's topic) is every hint its topics match.
    """

    projects: frozenset[str] | None = None
    unaddressed: bool = True

    def allows(self, change: ChangeEvent) -> bool:
        if self.projects is None:
            return True
        return self.unaddressed if change.project is None else change.project in self.projects


EVERYTHING = Scope()


class Subscription:
    """One `/stream` client's topics, scope and queue; None in the queue means it fell behind and should end."""

    def __init__(self, topics: Iterable[Topic], scope: Scope = EVERYTHING) -> None:
        self.topics = frozenset(topics)
        self.scope = scope
        self.queue: asyncio.Queue[ChangeEvent | None] = asyncio.Queue(QUEUE_MAX + 1)

    def wants(self, change: ChangeEvent) -> bool:
        return self.scope.allows(change) and any(topic.matches(change) for topic in self.topics)

    def put(self, item: ChangeEvent) -> None:
        if self.queue.qsize() >= QUEUE_MAX:
            log.warning("stream_subscriber_dropped", queued=self.queue.qsize())
            while not self.queue.empty():
                self.queue.get_nowait()
            self.queue.put_nowait(None)
            return
        self.queue.put_nowait(item)

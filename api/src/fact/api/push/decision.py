"""
What a device is sent, from what waits on its person and what it was last sent (`docs/spec/notifications.md`, On a device).

A device holds one notification per group at most, one for the chats and one for everything else, each decided alone.
One alerts for something new: a chat's reply at once, anything else once it waited a minute, and later still on a
device that is not the one its person last used (`others_wait`). Something new alerts no one while its person already
has it before them: fact is in use, or the chat is in view. It is then `known`, so it does not alert later either, but
the notification counts it. What was dealt with only updates its notification, without an alert, and closes it once
nothing of its group waits.
"""

import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal, get_args

from fact.api.push.waiting import Waiting
from fact.api.push.waiting_chats import CHAT_KEY
from fact.api.push_checks import WAITS_FOR

type Group = Literal["chats", "tasks"]  # `tasks`: everything that is no chat
GROUPS: tuple[Group, ...] = get_args(Group.__value__)
PAGES: dict[Group, str] = {"chats": "/chats", "tasks": "/inbox"}  # what lists all a group counts

NAMED = 5  # the things the notification names; it counts the others
LINE_CHARS = 120  # of each title: a push service takes 4 KB in all
OTHERS_WAIT = timedelta(minutes=5)  # what the person's other devices wait after the one they last used


@dataclass(frozen=True)
class InView:
    """What the person has before them, on any of their devices."""

    chats: frozenset[str] = frozenset()  # the runs of the chats in view
    in_use: bool = False
    browser: str | None = None  # of the views in use, the last used one's: it shows the cards

    def has(self, each: Waiting) -> bool:
        return self.in_use or each.chat_run_id in self.chats


@dataclass(frozen=True)
class Message:
    """One group's notification as the device is to show it, for `web/public/sw.js`."""

    group: Group
    body: bytes
    alert: bool


@dataclass(frozen=True)
class Decision:
    """The device's next state, what to send it, and when to look at it again (None: once something happens)."""

    known: list[str]
    shown: list[str]
    messages: tuple[Message, ...] = ()
    look_at: datetime | None = None


def group_of(key: str) -> Group:
    """Return the group of the thing `key` tells (`Waiting.keys`)."""
    return "chats" if key.startswith(CHAT_KEY) else "tasks"


def of_group(keys: Iterable[str], group: Group) -> list[str]:
    return [key for key in keys if group_of(key) == group]


def decide(  # noqa: PLR0913 - what a device is decided from
    waiting: Sequence[Waiting],
    known: Sequence[str],
    shown: Sequence[str],
    view: InView,
    now: datetime,
    *,
    others_wait: timedelta = timedelta(),
) -> Decision:
    """
    Return what the device that knows `known` and holds notifications of `shown` is sent now.

    `others_wait`: how much longer it waits than the device the person last used; nothing for that one.
    """
    parts = [
        _decide_group(
            group,
            [each for each in waiting if group_of(each.key) == group],
            of_group(known, group),
            of_group(shown, group),
            (view, now, others_wait),
        )
        for group in GROUPS
    ]
    return Decision(
        [key for part in parts for key in part.known],
        [key for part in parts for key in part.shown],
        tuple(message for part in parts for message in part.messages),
        min((part.look_at for part in parts if part.look_at is not None), default=None),
    )


def _decide_group(
    group: Group,
    waiting: Sequence[Waiting],
    known: Sequence[str],
    shown: Sequence[str],
    when: tuple[InView, datetime, timedelta],
) -> Decision:
    view, now, others_wait = when
    keys = {key for each in waiting for key in each.keys}
    kept = keys.intersection(known)
    new = [each for each in waiting if not kept.issuperset(each.keys)]
    arrived = [each for each in new if each.chat_run_id or each.since + WAITS_FOR <= now]
    seen = [each for each in arrived if view.has(each)]
    unseen = [each for each in arrived if not view.has(each)]
    if any(not others_wait or _due_at(each, others_wait) <= now for each in unseen):
        everything = [key for each in waiting for key in each.keys]
        return Decision(everything, everything, (_message(group, waiting, alert=True),))
    look_at = min((_due_at(each, others_wait) for each in unseen), default=None)
    kept |= {key for each in seen for key in each.keys}
    counted = [each for each in waiting if not kept.isdisjoint(each.keys)]
    left = [key for each in counted for key in each.keys if key in kept]
    if not set(shown) - keys:
        return Decision(left, list(shown), look_at=look_at)
    return Decision(left, left, (_message(group, counted, alert=False),), look_at)


def _due_at(each: Waiting, others_wait: timedelta) -> datetime:
    return each.since + (timedelta() if each.chat_run_id else WAITS_FOR) + others_wait


def _line(each: Waiting) -> str:
    title = each.title if len(each.title) <= LINE_CHARS else f"{each.title[: LINE_CHARS - 1]}…"
    return f"{title}: {each.state}" if each.state else title


def _message(group: Group, waiting: Sequence[Waiting], *, alert: bool) -> Message:
    """Write what the group's notification shows; a `count` of 0 closes it."""
    count = len(waiting)
    title, body, url = f"{count} {group} need you", "", PAGES[group]
    if count == 1:
        title, body, url = _line(waiting[0]), waiting[0].detail, waiting[0].url
    elif count > 1:
        newest = list(reversed(waiting))
        lines = [_line(each) for each in newest[:NAMED]]
        body = "\n".join([*lines, f"and {count - NAMED} more"] if count > NAMED else lines)
    shown = {"group": group, "count": count, "title": title, "body": body, "url": url, "alert": alert}
    return Message(group, json.dumps(shown, ensure_ascii=False, separators=(",", ":")).encode(), alert)

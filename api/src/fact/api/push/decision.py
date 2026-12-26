"""
What a device is sent, from what waits on its person and what it was last sent (`docs/spec/notifications.md`, On a device).

A device's one notification alerts for something new: a chat's reply at once, anything else once it waited a minute.
Something new alerts no one while its person already has it before them: the chat is in view, or fact is in use. It is
then `known`, so it does not alert later either, but the notification counts it. What was dealt with only updates the
notification, without an alert, and closes it once nothing waits.
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from fact.api.push.checks import WAITS_FOR
from fact.api.push.waiting import Waiting

NAMED = 5  # the things the notification names; it counts the others
LINE_CHARS = 120  # of each: a push service takes 4 KB in all


@dataclass(frozen=True)
class InView:
    """What the person has before them, on any of their devices."""

    chats: frozenset[str] = frozenset()  # the runs of the chats in view
    in_use: bool = False


@dataclass(frozen=True)
class Decision:
    """The device's next state, and what to send it (None: nothing)."""

    known: list[str]
    shown: list[str]
    message: bytes | None = None
    alert: bool = False


def decide(
    waiting: Sequence[Waiting], known: Sequence[str], shown: Sequence[str], view: InView, now: datetime
) -> Decision:
    """Return what the device that knows `known` and holds a notification of `shown` is sent now."""
    keys = {key for each in waiting for key in each.keys}
    kept = keys.intersection(known)
    due = [
        each
        for each in waiting
        if not kept.issuperset(each.keys) and (each.chat_run_id or each.since + WAITS_FOR <= now)
    ]
    if any(not _before_them(each, view) for each in due):
        everything = [key for each in waiting for key in each.keys]
        return Decision(everything, everything, _message(waiting, alert=True), alert=True)
    kept |= {key for each in due for key in each.keys}
    counted = [each for each in waiting if not kept.isdisjoint(each.keys)]
    left = [key for each in counted for key in each.keys if key in kept]
    if not set(shown) - keys:
        return Decision(left, list(shown))
    return Decision(left, left, _message(counted, alert=False))


def _before_them(each: Waiting, view: InView) -> bool:
    return each.chat_run_id in view.chats if each.chat_run_id else view.in_use


def _line(text: str) -> str:
    return text if len(text) <= LINE_CHARS else f"{text[: LINE_CHARS - 1]}…"


def _message(waiting: Sequence[Waiting], *, alert: bool) -> bytes:
    """Write what the notification shows, for `web/public/sw.js`; a `count` of 0 closes it."""
    count, url = len(waiting), "/"
    title, body = f"fact: {count} need you", ""
    if count == 1:
        title, body, url = _line(waiting[0].title), _line(waiting[0].detail), waiting[0].url
    elif count > 1:
        newest = list(reversed(waiting))
        lines = [_line(each.title) for each in newest[:NAMED]]
        body = "\n".join([*lines, f"and {count - NAMED} more"] if count > NAMED else lines)
    shown = {"count": count, "title": title, "body": body, "url": url, "alert": alert}
    return json.dumps(shown, ensure_ascii=False, separators=(",", ":")).encode()

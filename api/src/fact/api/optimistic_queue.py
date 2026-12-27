"""
The optimistic queue: the held tasks that join Next up after those the scheduler would start now (Queue, `ui-tasks.md`).

It reads the preview's tasks alone, a project's first ones in start order. A task joins when only tasks it waits on hold
it, and each of those runs, is next up or already joined: it would start as the queue runs, assuming each finishes and
merges first. A task a person, the failure cap, a chat or a parent not marked ready holds never joins, nor does one
waiting on a task elsewhere. A paused project's tasks that nothing else holds join too, waiting on nothing: they start
once it resumes.
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass

from fact.api.scheduler_preview import WAITING_TURN
from fact.core.scheduler import Hold, PlannedTask, ReadyTask
from fact.core.start_queue import start_order


@dataclass(frozen=True)
class Joined:
    task: ReadyTask
    position: int  # it goes on from the last task next up
    after: tuple[str, ...]  # the tasks it comes after


def _may_join(entry: PlannedTask) -> bool:
    own = entry.task.task_hold
    if entry.task.waits_on_hidden:  # nothing tells when that one is done
        return False
    return own == Hold.DEPENDENCY or (own is None and entry.hold == Hold.PAUSED)


def optimistic_queue(planned: Sequence[PlannedTask], running: Collection[str]) -> list[Joined]:
    """Return the tasks of one project's preview that join its queue, in the order they would start."""
    next_up = [entry.task.task_key.lower() for entry in planned if entry.hold in WAITING_TURN]
    settled = {key.lower() for key in running} | set(next_up)
    waiting = sorted((entry.task for entry in planned if _may_join(entry)), key=start_order)
    joined: list[Joined] = []
    while (first := next((t for t in waiting if {k.lower() for k in t.waiting_on} <= settled), None)) is not None:
        joined.append(Joined(first, len(next_up) + len(joined) + 1, tuple(first.waiting_on)))
        settled.add(first.task_key.lower())
        waiting.remove(first)
    return joined

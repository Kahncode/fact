"""
What the mirror stores of each task beyond the tracker's fields: what it waits on, its gate, its effective priority.

The rules are the GitHub Issues source's (`fact.core.tasks.github_issues`), read from the mirror instead of GitHub:

- A task's dependencies are its blocked-by links and `Depends on` lines, its open sub-issues, and every ancestor's
  blocked-by links and `Depends on` lines. One is done when its row is closed as completed (or with no reason); a
  dependency the mirror lacks, or has not read yet, is not done. An internal task's `waiting_on` is as stored.
- An issue's `gated_by` is its nearest ancestor not marked ready (`not_ready_ancestor`): its label gates the issue.
- `waits_on_open` and `waits_on_sub_issues` say of `waiting_on` what a query cannot read of a JSON list: whether one of
  them is still open, and whether all are the task's own open sub-issues.
- A task's effective priority is the highest of its own and that of every ready task (open, `fact:ready`) of its
  project waiting on it, directly or through other tasks (`fact.core.scheduler.effective_priorities`).

`recompute` applies them to the rows given; `fact.api.mirror.derived.refresh` decides which rows those are. What a task
is by the rows' columns (marked ready, blocked, its state) is written in SQL in `fact.api.mirror.conditions`.
"""

import json
from collections.abc import Iterator

from fact.api.mirror.issue import TRUSTED
from fact.core.benchmarks import is_benchmark_task
from fact.core.scorers import is_scorer_task
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import is_analyze_task, is_gate_chat_task, is_internal, is_issue, is_session_task
from fact.core.tasks.github_fields import IDEA_LABEL, READY_LABEL, is_human_task, unique_keys
from fact.core.types import PRIORITIES
from sqlalchemy import ColumnElement, String, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

MAX_ANCESTORS = 16  # GitHub nests sub-issues 8 levels deep; the bound only guards against a cycle

Rows = dict[str, MirroredTask]  # by lower-cased key


def has_label(row: MirroredTask, name: str) -> bool:
    return name.lower() in (n.lower() for n in row.labels or [])


def is_marked_ready(row: MirroredTask) -> bool:
    """
    Tell whether the row is an open task marked ready, as a person sees it, whether its text is trusted or not.

    A `fact:ready` issue, a due scheduled task (its fire no run consumed yet), or an open internal task fact created (no
    cron: ready from its creation until it is closed), but a planning session task, which only runs its planning and
    never queues. An issue labeled `fact:idea` never is, whatever else it carries: fact never runs an idea. Nor is a
    human task (`type:human`), which only a person does.
    """
    if row.minimal or row.state != "open":
        return False
    if is_internal(row.key):
        if is_scorer_task(row.key) or is_benchmark_task(row.key):  # background runs only (`scoring_starts`, ...)
            return False
        if is_analyze_task(row.key):  # started by Analyze or its experiment's cron alone (`fact.api.analyses`)
            return False
        if is_gate_chat_task(row.key):  # started by Chat on its gate's card alone (`fact.api.gate_chats`)
            return False
        return (row.cron is None and not is_session_task(row.key)) or row.due_since is not None
    return is_issue(row.key) and not is_human(row) and has_label(row, READY_LABEL) and not has_label(row, IDEA_LABEL)


def is_human(row: MirroredTask) -> bool:
    """Whether the row is a human task (`type:human`): only a person does it, Done closes it."""
    return is_issue(row.key) and is_human_task(row.labels or [])


def is_ready(row: MirroredTask) -> bool:
    """
    Tell whether the row is an open task fact may run once nothing holds it: marked ready and, for an issue, trusted.

    An issue whose text is untrusted (`fact.core.tasks.issue_trust`), or not decided yet, never is: the scheduler never
    offers it.
    """
    return is_marked_ready(row) and (not is_issue(row.key) or row.trust == TRUSTED)


def is_done(row: MirroredTask | None) -> bool:
    return row is not None and row.state == "closed" and row.close_reason in {"completed", None}


def ancestors(row: MirroredTask, rows: Rows) -> Iterator[str]:
    """Keys of the row's ancestors, nearest first; the chain stops at a parent the mirror lacks."""
    seen = {row.key.lower()}
    current: MirroredTask | None = row
    for _ in range(MAX_ANCESTORS):
        parent = current.parent if current else None
        if parent is None or parent.lower() in seen:
            return
        seen.add(parent.lower())
        yield parent
        current = rows.get(parent.lower())


def not_ready_ancestor(row: MirroredTask, rows: Rows) -> str | None:
    """Return the nearest ancestor without `fact:ready` (or not mirrored as a task); None when every one has it."""
    for key in ancestors(row, rows):
        parent = rows.get(key.lower())
        if parent is None or parent.minimal or not has_label(parent, READY_LABEL):
            return key
    return None


def human_waits_on(row: MirroredTask, rows: Rows) -> list[str]:
    """
    Return what a human task waits on before it is due: its nearest ancestor not ready, then each dependency still open.

    Empty once it is due (`docs/spec/planning.md`, Human tasks). A dependency closed without completing (not planned,
    a duplicate) no longer holds it: the person decides whether the task still makes sense (`closed_unfinished`).
    """
    gate = not_ready_ancestor(row, rows)
    open_deps = [k for k in row.waiting_on or [] if (dep := rows.get(k.lower())) is None or dep.state != "closed"]
    return [*([gate] if gate else []), *open_deps]


def human_waits(row: MirroredTask, rows: Rows) -> bool:
    """Whether the row is a human task not due yet: it shows planned, and sends no `task_held` until it is due."""
    return is_human(row) and bool(human_waits_on(row, rows))


def closed_unfinished(row: MirroredTask, rows: Rows) -> list[str]:
    """Return the task's dependencies closed without completing (not planned, a duplicate)."""
    return [k for k in row.waiting_on or [] if (dep := rows.get(k.lower())) is not None and dep.state == "closed"]


def _own(row: MirroredTask | None) -> list[str]:
    return [*row.blockers, *row.depends_on] if row is not None else []


def dependencies(row: MirroredTask, rows: Rows) -> list[str]:
    """Own blockers and `Depends on`, open sub-issues, then every ancestor's blockers and `Depends on`."""
    inherited = [k for a in ancestors(row, rows) for k in _own(rows.get(a.lower()))]
    deps = unique_keys([*_own(row), *open_subs(row, rows), *inherited])
    return [d for d in deps if d.lower() != row.key.lower()]


def computed_waiting_on(row: MirroredTask, rows: Rows) -> list[str]:
    if not is_issue(row.key):
        return list(row.waiting_on or [])  # an internal task's, as stored
    return [d for d in dependencies(row, rows) if not is_done(rows.get(d.lower()))]


def effective_priorities(full: list[MirroredTask], waiting: dict[str, list[str]], rows: Rows) -> dict[str, str]:
    rank = {r.key.lower(): PRIORITIES.index(r.priority) for r in full}
    for waiter in (r for r in full if is_ready(r)):
        own, seen = rank[waiter.key.lower()], {waiter.key.lower()}
        stack = list(waiting[waiter.key.lower()])
        while stack:
            key = stack.pop().lower()
            blocker = rows.get(key)
            if key in seen or blocker is None or blocker.minimal or blocker.project != waiter.project:
                continue
            seen.add(key)
            rank[key] = min(rank[key], own)
            stack.extend(waiting[key])
    return {key: PRIORITIES[r] for key, r in rank.items()}


def open_subs(row: MirroredTask, rows: Rows) -> list[str]:
    """Return the row's sub-issues not closed; one the mirror lacks counts as open."""
    return [k for k in row.sub_issues or [] if (sub := rows.get(k.lower())) is None or sub.state != "closed"]


def set_blocking(row: MirroredTask, rows: Rows) -> None:
    """Set what blocks the row (`waiting_on`, `gated_by`, `waits_on_*`), assigning only values that changed."""
    waiting = computed_waiting_on(row, rows)
    subs = {k.lower() for k in open_subs(row, rows)}
    values = {
        "waiting_on": waiting,
        "gated_by": not_ready_ancestor(row, rows) if is_issue(row.key) else None,
        "waits_on_open": any((dep := rows.get(k.lower())) is None or dep.state != "closed" for k in waiting),
        "waits_on_sub_issues": bool(waiting) and all(k.lower() in subs for k in waiting),
    }
    for name, value in values.items():
        if getattr(row, name) != value:
            setattr(row, name, value)


def recompute(rows: Rows) -> None:
    """Set what blocks every full row and its `effective_priority`, assigning only values that changed."""
    full = [r for r in rows.values() if not r.minimal]
    for row in full:
        set_blocking(row, rows)
    effective = effective_priorities(full, {r.key.lower(): list(r.waiting_on or []) for r in full}, rows)
    for row in full:
        if row.effective_priority != effective[row.key.lower()]:
            row.effective_priority = effective[row.key.lower()]


def labels_name(label: str) -> ColumnElement[bool]:
    """Whether the row carries `label`, compared case-insensitively: the labels' JSON text holds it quoted."""
    text = cast(MirroredTask.labels, String)
    # the text escapes a letter outside ASCII, which no case folding reaches: the label as given is matched too
    lowered = func.lower(text).contains(json.dumps(label.lower()), autoescape=True)
    return lowered if label.isascii() else or_(lowered, text.contains(json.dumps(label), autoescape=True))


async def load(session: AsyncSession) -> Rows:
    return {r.key.lower(): r for r in await session.scalars(select(MirroredTask))}

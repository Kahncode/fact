"""
What a task is, as SQL over its mirror row: marked ready, offered, blocked, its state (the one place that writes them).

Each condition is the SQL of a rule in Python, which decides the same of a row already read: `marked_ready`, `human` and
`human_waits` are `fact.api.mirror.compute`'s `is_marked_ready`, `is_human` and `human_waits`;
`task_state` is `fact.core.tasks.views.open_state`. A list filters and counts by these, so it reads only the rows it
shows; `api/tests/test_task_states.py` checks that both agree over the same rows. What blocks a task is stored on its row
(`gated_by`, `waiting_on`, `waits_on_open`: `compute.set_blocking`), so no condition walks other tasks; whether it has sub-issues is a lookup in its links.
"""

from collections.abc import Sequence
from typing import Any

from fact.api.mirror.compute import labels_name
from fact.api.mirror.issue import TRUSTED
from fact.api.mirror.links import has_link
from fact.core import benchmarks, scorers
from fact.core.enums import OPEN_RUN_STATUSES, RunTrigger
from fact.core.holds import NEEDS_HUMAN
from fact.core.models import Run
from fact.core.task_mirror_models import MirroredTask, TaskLinkType
from fact.core.tasks import TaskState
from fact.core.tasks.analysis_keys import ANALYZE_TASK_KEY
from fact.core.tasks.base import (
    GATE_CHAT_TASK_KEY,
    GITHUB_PREFIX,
    INTERNAL_PREFIX,
    SESSION_TASK_KEY,
)
from fact.core.tasks.github_fields import HUMAN_LABEL, IDEA_LABEL, READY_LABEL
from fact.core.tasks.results_keys import RESULTS_CHAT_KEY
from fact.core.types import PRIORITIES
from sqlalchemy import ColumnElement, SQLColumnExpression, String, and_, case, cast, func, not_, or_, select

Condition = ColumnElement[bool]

# the internal tasks fact runs by itself: no list shows them and the scheduler never offers them
_BACKGROUND_KEYS = (
    scorers.TASK_KEY,
    benchmarks.TASK_KEY,
    ANALYZE_TASK_KEY,
    GATE_CHAT_TASK_KEY,
    RESULTS_CHAT_KEY,
)


def empty(column: SQLColumnExpression[Any]) -> Condition:
    """Whether a JSON list column is empty: stored `[]` (or null, which the rules read as empty)."""
    return or_(column.is_(None), cast(column, String).in_(["[]", "null"]))


def holds_text(columns: Sequence[SQLColumnExpression[str]], text: str) -> Condition:
    """Whether one of the columns holds `text`, in any case (a letter SQLite does not fold, as it is written)."""
    folded = [func.lower(column).contains(text.lower(), autoescape=True) for column in columns]
    return or_(*folded, *(column.contains(text, autoescape=True) for column in columns if not text.isascii()))


def is_issue() -> Condition:
    return MirroredTask.key.startswith(GITHUB_PREFIX, autoescape=True)


def is_internal() -> Condition:
    return MirroredTask.key.startswith(INTERNAL_PREFIX, autoescape=True)


def is_session() -> Condition:
    """Whether the row is a planning session's own task."""
    return and_(is_internal(), MirroredTask.key.regexp_match(SESSION_TASK_KEY.pattern))


def is_background() -> Condition:
    """Whether the row is a task fact runs by itself: a scorer's, a benchmark's, an analysis's or a chat's on a gate or results."""
    return and_(is_internal(), or_(*(MirroredTask.key.regexp_match(key.pattern) for key in _BACKGROUND_KEYS)))


def running() -> Condition:
    """Whether the task has a work run queued, running or waiting; a chat's planning run goes beside it and is none."""
    active = select(func.lower(Run.task_key)).where(Run.status.in_(OPEN_RUN_STATUSES), Run.trigger != RunTrigger.PLAN)
    return func.lower(MirroredTask.key).in_(active)


def human() -> Condition:
    return and_(is_issue(), labels_name(HUMAN_LABEL))


def idea() -> Condition:
    """Whether the row is an idea: labeled `fact:idea` and not marked ready, which wins."""
    return and_(labels_name(IDEA_LABEL), not_(marked_ready()))


def waits() -> Condition:
    """Whether the row waits on a dependency not done, or on a link GitHub does not show."""
    return or_(not_(empty(MirroredTask.waiting_on)), MirroredTask.waits_on_hidden.is_(True))


def blocked() -> Condition:
    """Whether an ancestor not marked ready or a dependency not done holds the row."""
    return or_(MirroredTask.gated_by.is_not(None), waits())


def human_waits() -> Condition:
    """Whether the row is a human task not due yet: gated, or waiting on a dependency still open."""
    open_dependency = func.coalesce(MirroredTask.waits_on_open, waits())
    return and_(human(), or_(MirroredTask.gated_by.is_not(None), open_dependency))


def needs_human() -> Condition:
    """Whether a person holds the row: labeled `fact:needs-human`, but a human task not due yet."""
    return and_(labels_name(NEEDS_HUMAN), not_(human_waits()))


def marked_ready() -> Condition:
    """Whether the row is an open task marked ready, its text trusted or not."""
    issue = and_(is_issue(), labels_name(READY_LABEL), not_(labels_name(HUMAN_LABEL)))
    created = and_(MirroredTask.cron.is_(None), not_(is_session()))
    internal = and_(is_internal(), or_(created, MirroredTask.due_since.is_not(None)), not_(is_background()))
    return and_(MirroredTask.minimal.is_(False), func.coalesce(MirroredTask.state, "") == "open", or_(issue, internal))


def offered() -> Condition:
    """
    Whether the scheduler offers the row, held or not, once no work run of it goes.

    Marked ready, an issue's text trusted, and not a parent without a work type, which the task sync closes.
    """
    trusted = or_(is_internal(), func.coalesce(MirroredTask.trust, "") == TRUSTED)
    works = or_(is_internal(), not_(has_link(TaskLinkType.SUB_ISSUE)), MirroredTask.work_type.is_not(None))
    return and_(marked_ready(), trusted, works)


def task_state() -> ColumnElement[str]:
    """Return the row's state as `open_state` decides it, in the same order."""
    return case(
        (MirroredTask.state == "closed", TaskState.closed.value),
        (needs_human(), TaskState.needs_human.value),
        (running(), TaskState.running.value),
        (idea(), TaskState.idea.value),
        (not_(marked_ready()), TaskState.planned.value),
        (blocked(), TaskState.blocked.value),
        else_=TaskState.ready.value,
    )


def priority_rank() -> SQLColumnExpression[int]:
    """Return the task's priority as its place in `PRIORITIES`, the highest first."""
    return case({p: i for i, p in enumerate(PRIORITIES)}, value=MirroredTask.priority, else_=len(PRIORITIES))


def start_order_sql() -> list[SQLColumnExpression[Any]]:
    """
    `fact.core.start_queue.start_order` in SQL: priority, a due scheduled task first, another internal task after every issue, then the key.

    Within a repository a key's length then its text is the issue number's order; across repositories it is close
    enough, as the candidates are put in `start_order` again once read.
    """
    rank = priority_rank()
    due = case((MirroredTask.due_since.is_not(None), 0), else_=1)
    internal = case((is_internal(), 1), else_=0)
    return [rank, due, internal, func.length(MirroredTask.key), MirroredTask.key]

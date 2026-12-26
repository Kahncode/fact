"""`TaskFilter` as SQL over the task mirror: what the list matches, and its orders. `fact.api.task_list` reads by them."""

from collections.abc import Collection, Sequence
from datetime import UTC
from typing import Any

from fact.api.mirror.compute import labels_name
from fact.api.mirror.conditions import (
    Condition,
    human,
    is_background,
    is_internal,
    is_session,
    start_order_sql,
    task_state,
)
from fact.api.task_facts import ProjectFacts
from fact.api.task_filter import CLOSED_SHOWN, QueueGroup, TaskFilter, TaskSort
from fact.api.task_groups import among, queue_group, shown_state
from fact.core.models import Run
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import TaskState
from fact.core.types import COMPLEXITIES, HUMAN_TYPE
from sqlalchemy import ColumnElement, SQLColumnExpression, and_, case, func, not_, or_, select

Order = SQLColumnExpression[Any]

# as `fact.core.tasks.github_fields` reads an issue without the label
_DEFAULT_TYPE, _DEFAULT_COMPLEXITY = "feature", "standard"
_LAST = 99  # the rank of what the queue does not hold


def open_condition() -> Condition:
    return MirroredTask.state == "open"


def closed_condition(filters: TaskFilter) -> Condition:
    """Match the closed tasks, without the closed session tasks unless the filter asks for what closed tasks alone are."""
    closed = MirroredTask.state == "closed"
    asked = filters.scope == "all" or filters.state == TaskState.closed or filters.shown_state in CLOSED_SHOWN
    return closed if asked else and_(closed, not_(is_session()))


def _complexity() -> ColumnElement[str]:
    """Return the task's complexity: its own (an internal task's), else its label's."""
    labels = [(labels_name(f"complexity:{name}"), name) for name in COMPLEXITIES]
    return func.coalesce(MirroredTask.complexity, case(*labels, else_=_DEFAULT_COMPLEXITY))


def _shown_type(name: str) -> Condition:
    """Match `human` for a task only a person does, which has no work type, else the work type."""
    if name == HUMAN_TYPE:
        return human()
    return and_(not_(human()), func.coalesce(MirroredTask.work_type, _DEFAULT_TYPE) == name)


def _text(words: str) -> Condition:
    """Match `words` in the key or the title, in any case (a letter SQLite does not fold, as it is written)."""
    columns = (MirroredTask.key, MirroredTask.title)
    folded = [func.lower(column).contains(words.lower(), autoescape=True) for column in columns]
    return or_(*folded, *(column.contains(words, autoescape=True) for column in columns if not words.isascii()))


def _fields(filters: TaskFilter) -> list[Condition]:
    found: list[Condition] = []
    if filters.key:
        found.append(among({key.lower() for key in filters.key}))
    if filters.type is not None:
        found.append(_shown_type(filters.type.lower()))
    if filters.complexity is not None:
        found.append(_complexity() == filters.complexity.lower())
    if filters.priority is not None:
        found.append(MirroredTask.priority == filters.priority.lower())
    if filters.label is not None:
        found.append(labels_name(filters.label))
    if filters.text:
        found.append(_text(filters.text))
    if filters.scheduled is not None:
        scheduled = MirroredTask.cron.is_not(None)
        found.append(scheduled if filters.scheduled else not_(scheduled))
    if filters.closed_since is not None:
        since = filters.closed_since
        found.append(MirroredTask.closed_at >= (since if since.tzinfo else since.replace(tzinfo=UTC)).astimezone(UTC))
    return found


def listed(project: str, filters: TaskFilter, facts: ProjectFacts, joined: Collection[str] = ()) -> list[Condition]:
    """Match the project's tasks the filter keeps, whatever its `scope`; `joined`: those Next up lists optimistically."""
    found = [MirroredTask.project == project, MirroredTask.minimal.is_(False), not_(is_background())]
    if filters.state is not None:
        found.append(task_state() == filters.state.value)
    if filters.shown_state is not None:
        found.append(shown_state(facts) == filters.shown_state.value)
    if filters.queue_group is not None:
        found.append(queue_group(facts, joined) == filters.queue_group.value)
    return found + _fields(filters)


def _queue_rank(facts: ProjectFacts) -> Order:
    ranks = {group.value: 2 for group in QueueGroup} | {
        QueueGroup.asking.value: 0,
        QueueGroup.running.value: 0,
        QueueGroup.next.value: 1,
    }
    return case(ranks, value=queue_group(facts), else_=_LAST)


def _cost() -> ColumnElement[Any]:
    runs = select(func.sum(Run.cost_usd)).where(Run.task_key == MirroredTask.key)
    return func.coalesce(runs.scalar_subquery(), 0)


def ordered(sort: TaskSort, facts: ProjectFacts, first: Sequence[str] = ()) -> list[Order]:
    """Return the list's order; `first`: the lower-cased keys that come before the others, in their order."""
    start = start_order_sql()
    if first:
        places = {key: place for place, key in enumerate(first)}
        return [case(places, value=func.lower(MirroredTask.key), else_=len(places)), *start]
    internal, length = case((is_internal(), 1), else_=0), func.length(MirroredTask.key)
    closed = [MirroredTask.closed_at.is_(None), MirroredTask.closed_at.desc(), MirroredTask.key]
    orders: dict[TaskSort, list[Order]] = {
        TaskSort.queue: [case((open_condition(), 0), else_=1), _queue_rank(facts), *start],
        TaskSort.priority: start,
        TaskSort.newest: [internal.desc(), length.desc(), MirroredTask.key.desc()],
        TaskSort.oldest: [internal, length, MirroredTask.key],
        TaskSort.title: [func.lower(MirroredTask.title), MirroredTask.key],
        TaskSort.cost: [_cost().desc(), *start],
        TaskSort.closed: closed,
    }
    return orders[sort]

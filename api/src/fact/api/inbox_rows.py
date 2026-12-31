"""
The Inbox's rows, one per task, grouped, filtered, searched, ordered, counted and paged in SQL.

A row is what one task has open, else what it had (`docs/spec/ui-inbox.md`, The list): a notification about no task is
with its run's others, else a row of its own. Its newest item is the one it shows and the one its filter follows. The
rows are read a page at a time, however many notifications a project has. Home reads its first rows that ask something
of a person (`InboxQuery.asks`).
"""

from collections.abc import Collection, Sequence
from enum import StrEnum
from typing import Annotated, Any, NamedTuple

from fact.api.human_needs import GATE_KEY
from fact.api.mirror.conditions import Condition, holds_text, is_background, priority_rank
from fact.api.notification_out import NotificationOut, notifications_out
from fact.api.project_problem_items import is_problem
from fact.core.enums import (
    INFORMATIONAL_NOTIFICATION_TYPES,
    HumanNeed,
    NotificationSeverity,
    NotificationType,
    StepExecutor,
)
from fact.core.models import Notification, Project, Run, Step
from fact.core.task_mirror_models import MirroredTask
from fact.core.types import PRIORITIES
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import (
    CTE,
    ColumnElement,
    Select,
    SQLColumnExpression,
    String,
    and_,
    case,
    cast,
    func,
    literal,
    not_,
    or_,
    select,
)
from sqlalchemy.ext.asyncio import AsyncSession

ROWS_DEFAULT = 30
ROWS_MAX = 100


class InboxFilter(StrEnum):
    """The filters of the Inbox besides All: each row is under exactly one, by its newest item (`_row_filter`)."""

    ACTION = "action"
    INSTRUCTION = "instruction"
    REVIEW = "review"
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


class InboxSort(StrEnum):
    PRIORITY = "priority"  # the task's, then the newest first; a row without a mirrored task last
    NEWEST = "newest"


class InboxQuery(BaseModel):
    """What a page of the Inbox lists."""

    # every word of it is in the task's key or title, or in the newest item's title
    q: Annotated[str, StringConstraints(max_length=300)] = ""
    filter: InboxFilter | None = None  # None: All
    sort: InboxSort = InboxSort.PRIORITY
    # only what asks something of a person, chosen before the grouping: a question with news after it is still a row
    asks: bool = False
    resolved: bool = False  # the resolved rows too, of tasks with nothing open, after the open ones
    item: int | None = None  # only the row that holds this notification: whether the list has it, on whatever page
    limit: Annotated[int, Field(ge=1, le=ROWS_MAX)] = ROWS_DEFAULT
    offset: Annotated[int, Field(ge=0)] = 0


class InboxRow(BaseModel):
    """One row: a task's open notifications, or its resolved ones when it has none open."""

    key: str
    item: NotificationOut  # the newest, which the row shows
    item_ids: list[int]  # every one of the row's, the newest first
    unread: bool  # whether one of them is not read
    task_title: str | None  # from the task mirror; None when it does not hold the task
    priority: str | None


class InboxCounts(BaseModel):
    """How many open rows match the search under each filter, whatever filter is chosen."""

    all: int
    action: int
    instruction: int
    review: int
    error: int
    warning: int
    info: int


class InboxPage(BaseModel):
    rows: list[InboxRow]
    total: int  # how many rows the list has over every page
    counts: InboxCounts


def row_key() -> ColumnElement[str]:
    """Return what the Inbox groups a notification by, its run joined: its task, else its run, else itself."""
    return func.coalesce(
        "task:" + func.lower(func.coalesce(Notification.task_key, Run.task_key)),
        literal("run:") + Notification.run_id,
        literal("notification:") + cast(Notification.id, String),
    )


def asks() -> Condition:
    """Match the notifications that ask something of a person: every type but the informational ones."""
    return Notification.notification_type.not_in(sorted(INFORMATIONAL_NOTIFICATION_TYPES))


def _asks_action() -> Condition:
    """Whether a `gate_waiting`'s gate asks for an action, as its gate step's details say (`fact.api.human_needs`)."""
    gate_key = Step.run_id + GATE_KEY + Step.outputs["gate_id"].as_string()
    return (
        select(Step.id)
        .where(
            Step.run_id == Notification.run_id,
            Step.executor == StepExecutor.GATE,
            gate_key == Notification.dedupe_key,
            Step.outputs["details"]["human_need"].as_string() == HumanNeed.ACTION,
        )
        .exists()
    )


def _row_filter() -> ColumnElement[str]:
    """Return the one filter an item is under: what it needs from a person, a review, else its severity."""
    item = Notification
    gate = case((_asks_action(), InboxFilter.ACTION.value), else_=InboxFilter.INSTRUCTION.value)
    held = case((item.run_id.is_(None), InboxFilter.ACTION.value), else_=InboxFilter.INSTRUCTION.value)
    severities = [NotificationSeverity.ERROR, NotificationSeverity.WARNING]
    return case(
        (item.notification_type == NotificationType.GATE_WAITING, gate),
        (item.notification_type == NotificationType.TASK_HELD, held),
        (item.notification_type == NotificationType.DEPLOYMENT_APPROVAL, InboxFilter.ACTION.value),
        (item.notification_type == NotificationType.PRS_READY, InboxFilter.REVIEW.value),
        (item.severity.in_(severities), item.severity),
        else_=InboxFilter.INFO.value,
    )


def _items(visible: Condition | None, *, resolved: bool, asking: bool) -> CTE:
    """
    Return the scope's items, each with its row and its place in it (1: the one the row shows).

    An open item comes before every resolved one, so a row is of resolved items only when its task has nothing open.
    """
    key, is_done = row_key(), Notification.resolved_at.is_not(None)
    order = (case((is_done, 1), else_=0), Notification.created_at.desc(), Notification.id.desc())
    query = (
        select(
            Notification.id.label("id"),
            key.label("key"),
            is_done.label("done"),
            func.row_number().over(partition_by=key, order_by=order).label("place"),
        )
        .outerjoin(Run, Run.id == Notification.run_id)
        .where(not_(is_problem()))
    )
    if visible is not None:
        query = query.where(visible)
    if not resolved:
        query = query.where(Notification.resolved_at.is_(None))
    if asking:
        query = query.where(asks())
    return query.cte("items")


class _List(NamedTuple):
    """The rows a search leaves, before the filter: its FROM and WHERE, and the columns its readers use."""

    items: CTE
    matching: Select[Any]
    row_filter: ColumnElement[str]


def _matching(visible: Condition | None, query: InboxQuery) -> _List:
    items = _items(visible, resolved=query.resolved, asking=query.asks)
    task_key = func.coalesce(Notification.task_key, Run.task_key)
    # the task of the item's own project, as its lists show it: never another project's title
    mirrored = and_(
        func.lower(MirroredTask.key) == func.lower(task_key),
        MirroredTask.project == Project.name,
        MirroredTask.minimal.is_(False),
        not_(is_background()),
    )
    matching = (
        select(Notification)
        .join(items, items.c.id == Notification.id)
        .outerjoin(Run, Run.id == Notification.run_id)
        .outerjoin(Project, Project.id == Notification.project_id)
        .outerjoin(MirroredTask, mirrored)
        .where(items.c.place == 1)
    )
    columns: list[SQLColumnExpression[str]] = [task_key, MirroredTask.title, Notification.title]
    for word in query.q.split():
        matching = matching.where(holds_text(columns, word))
    if query.item is not None:
        held = items.alias("held")
        same = and_(held.c.id == query.item, held.c.key == items.c.key, held.c.done == items.c.done)
        matching = matching.where(select(held.c.id).where(same).exists())
    return _List(items, matching, _row_filter())


def _ordered(items: CTE, query: InboxQuery) -> list[SQLColumnExpression[Any]]:
    """
    Order the items about no project first, the open before the resolved, then by the sort; resolved by newest.

    With `asks` those about no project have no place of their own: Home has no Factory section to group them in.
    """
    last = len(PRIORITIES) + 1
    rank = case((or_(items.c.done, MirroredTask.id.is_(None)), last), else_=priority_rank())
    return [
        *([] if query.asks else [case((Notification.project_id.is_(None), 0), else_=1)]),
        case((items.c.done, 1), else_=0),
        *([rank] if query.sort == InboxSort.PRIORITY else []),
        Notification.created_at.desc(),
        Notification.id.desc(),
    ]


async def _counted(session: AsyncSession, found: _List, chosen: InboxFilter | None) -> tuple[int, InboxCounts]:
    """Return how many rows the list has, and the open ones under each filter."""
    each = found.matching.with_only_columns(
        found.row_filter.label("filter"), found.items.c.done.label("done")
    ).subquery()
    query = select(each.c.filter, each.c.done, func.count()).group_by(each.c.filter, each.c.done)
    total, counts = 0, dict.fromkeys(InboxFilter, 0)
    for name, done, count in (await session.execute(query)).all():
        if chosen is None or name == chosen:
            total += count
        if not done:
            counts[InboxFilter(name)] = count
    return total, InboxCounts(all=sum(counts.values()), **{name.value: count for name, count in counts.items()})


class _Held(NamedTuple):
    """A row's items: their ids, the newest first, and whether one is not read."""

    ids: list[int]
    unread: bool


async def _held(session: AsyncSession, items: CTE, keys: Collection[str], done: Sequence[str]) -> dict[str, _Held]:
    """Return the items of each of the page's rows; `done`: the rows of resolved items."""
    query = (
        select(items.c.key, items.c.id, Notification.read_at.is_(None))
        .join(Notification, Notification.id == items.c.id)
        .where(items.c.key.in_(keys), or_(not_(items.c.done), items.c.key.in_(done)))
        .order_by(items.c.key, items.c.place)
    )
    found: dict[str, _Held] = {}
    for key, item_id, unread in (await session.execute(query)).all():
        before = found.get(key, _Held([], unread=False))
        found[key] = _Held([*before.ids, item_id], before.unread or unread)
    return found


async def inbox_page(session: AsyncSession, visible: Condition | None, query: InboxQuery) -> InboxPage:
    """Return a page of the rows of the notifications `visible` matches (None: every one)."""
    found = _matching(visible, query)
    total, counts = await _counted(session, found, query.filter)
    page = found.matching.add_columns(found.items.c.key, found.items.c.done, MirroredTask.title, MirroredTask.priority)
    if query.filter is not None:
        page = page.where(found.row_filter == query.filter)
    page = page.order_by(*_ordered(found.items, query)).offset(query.offset).limit(query.limit)
    rows = (await session.execute(page)).all()
    shown = await notifications_out(session, *(row[0] for row in rows))
    held = await _held(session, found.items, [row[1] for row in rows], [row[1] for row in rows if row[2]])
    listed = []
    for item, (_, key, _done, title, priority) in zip(shown, rows, strict=True):
        # an item resolved since the page was read is in no row any more
        ids, unread = held.get(key, _Held([item.id], item.read_at is None))
        row = InboxRow(key=key, item=item, item_ids=ids, unread=unread, task_title=title, priority=priority)
        listed.append(row)
    return InboxPage(rows=listed, total=total, counts=counts)

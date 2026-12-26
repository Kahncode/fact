"""
What waits on a person (`docs/spec/notifications.md`, On a device): one function over the state.

Three things wait: the unresolved notifications of the types that ask for something (`checks.ASKING_TYPES`), each project
with a problem to fix (Home's row, `fact.api.project_problem_rows`), and the chats whose turn it is for a person who
wrote in them. All only in the projects the person may act in: those they are at
least a member of, and for a factory admin the internal ones, with the notifications about no project.

A pause waits on no one, whoever or whatever set it.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import quote

from fact.api.auth.access import NEEDS, RANK, Action, Viewer, lists_unaddressed
from fact.api.authors import author_name
from fact.api.project_problem_items import is_problem
from fact.api.project_problem_rows import to_fix
from fact.api.push.checks import ASKING_TYPES
from fact.api.run_counts import ACTIVE
from fact.core.access_models import User
from fact.core.conversation import AuthorType
from fact.core.conversation_models import TaskMessage
from fact.core.enums import NotificationType, RunTrigger
from fact.core.models import MirroredTask, Notification, Project, Run, RunOutputRow
from fact.core.run_output_keys import PROPOSAL_KEY, SETTLED_PROPOSALS
from fact.core.tasks import is_gate_chat_task
from sqlalchemy import case, exists, false, func, not_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

ASKS_CHARS = 200  # read of what a gate asks: the device's line is shorter (`decision.LINE_CHARS`)


@dataclass(frozen=True)
class Waiting:
    """One thing that waits on the person."""

    key: str  # what tells it from another: a notification's id, or a chat's last message
    title: str
    detail: str  # what the notification says under the title when it is the only one
    url: str  # its page, a path of the UI
    since: datetime
    chat_run_id: str | None = None  # a chat's run
    holds: tuple[str, ...] = ()  # a project's problems to fix, the one it shows first

    @property
    def keys(self) -> tuple[str, ...]:
        """What a device must know of to have heard of all of it."""
        return self.holds or (self.key,)


def acts_in(viewer: Viewer) -> frozenset[int]:
    """Return the projects the person's pages list and they may act in."""
    needed = RANK[NEEDS[Action.WRITE]]
    return frozenset(p for p, role in viewer.roles.items() if RANK[role] >= needed) | viewer.internal


async def waiting_on(session: AsyncSession, user: User, viewer: Viewer) -> list[Waiting]:
    """Return everything that waits on the person (`viewer`: `user`, with their roles), oldest first."""
    projects = acts_in(viewer)
    names = dict((await session.execute(select(Project.id, Project.name).where(Project.id.in_(projects)))).all())
    items = await _notifications(session, names, unaddressed=lists_unaddressed(viewer))
    items += [*await _problems(session, names), *await _chats(session, names, author_name(user))]
    return sorted(items, key=lambda each: (each.since, each.key))


async def _notifications(session: AsyncSession, names: Mapping[int, str], *, unaddressed: bool) -> list[Waiting]:
    # what a gate asks goes under its title; no other body is read
    asks = case(
        (
            Notification.notification_type == NotificationType.GATE_WAITING,
            func.substr(Notification.body, 1, ASKS_CHARS),
        ),
        else_="",
    )
    query = select(Notification.id, Notification.title, asks, Notification.project_id, Notification.created_at).where(
        Notification.resolved_at.is_(None),
        Notification.notification_type.in_(ASKING_TYPES),
        not_(is_problem()),
        or_(Notification.project_id.in_(names), Notification.project_id.is_(None) if unaddressed else false()),
    )
    found = []
    for item_id, title, asked, project_id, created_at in await session.execute(query):
        project = names.get(project_id)
        page = f"/projects/{quote(project, safe='')}/inbox" if project else "/inbox"
        where = project or "The factory"
        detail = f"{where}: {' '.join(asked.split())}" if asked.strip() else where
        found.append(Waiting(_item(item_id), title, detail, f"{page}?item={item_id}", since=created_at))
    return found


async def _problems(session: AsyncSession, names: Mapping[int, str]) -> list[Waiting]:
    """Return each project with a problem to fix as one thing, as Home's row is, new again with each new problem."""
    return [
        Waiting(
            _item(each.problems[0].id),
            each.problems[0].title,
            each.project,
            f"/projects/{quote(each.project, safe='')}",
            since=max(problem.since for problem in each.problems),
            holds=tuple(_item(problem.id) for problem in each.problems),
        )
        for each in await to_fix(session, names)
    ]


def _item(notification_id: int) -> str:
    return f"item:{notification_id}"


async def _chats(session: AsyncSession, names: Mapping[int, str], author: str) -> list[Waiting]:
    """Return the open chats `author` wrote in where the agent spoke last, as `fact.api.chats` tells whose turn it is."""
    said = aliased(TaskMessage)
    last = select(said.id).where(said.run_id == Run.id).order_by(said.at.desc(), said.id.desc()).limit(1)
    wrote = exists().where(
        said.project_id == Run.project_id,
        said.task_key == Run.task_key,
        said.author_type == AuthorType.PERSON,
        said.author == author,
    )
    settled = exists().where(
        RunOutputRow.run_id == Run.id, RunOutputRow.key == PROPOSAL_KEY, RunOutputRow.state.in_(SETTLED_PROPOSALS)
    )
    query = (
        select(
            Run.id, Run.task_key, Run.project_id, TaskMessage.id, TaskMessage.at, MirroredTask.title, MirroredTask.state
        )
        .select_from(Run)
        .join(TaskMessage, TaskMessage.id == last.correlate(Run).scalar_subquery())
        .outerjoin(MirroredTask, func.lower(MirroredTask.key) == func.lower(Run.task_key))
        .where(
            Run.trigger == RunTrigger.PLAN,
            Run.status.in_(ACTIVE),
            Run.project_id.in_(names),
            TaskMessage.author_type != AuthorType.PERSON,
            wrote,
            ~settled,
        )
    )
    found = []
    for run_id, task_key, project_id, message_id, at, title, state in await session.execute(query):
        if is_gate_chat_task(task_key) and state != "open":  # its gate was answered: settled
            continue
        project = names[project_id]
        url = f"/projects/{quote(project, safe='')}/chats/{quote(task_key, safe='')}"
        since = at if at.tzinfo else at.replace(tzinfo=UTC)  # SQLite drops the zone; fact writes UTC only
        found.append(Waiting(f"chat:{message_id}", title or task_key, f"{project}: your turn", url, since, run_id))
    return found

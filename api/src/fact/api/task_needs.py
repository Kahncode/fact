"""
What a task or a run needs from a person, as far as fact knows, for the task's page and the run's page.

The newest open notification of the task (its own, such as the hold of a task fact did not hold, or one of its runs')
or of the run that asks for something: every notification type but the informational ones (`INFORMATIONAL_NOTIFICATION_TYPES`). Both pages
render it with the inbox's Needs you card. The runs list says only whether something asks (`needing_you`), and the task
list filters on it (`task_needing_you`): both read the notifications `_waiting` selects.
"""

from collections.abc import Collection
from typing import Any

from fact.api.human_needs import ItemNeed, gate_id_of, human_needs
from fact.api.inbox_rows import asks
from fact.api.project_problem_items import is_problem
from fact.api.run_schemas import TaskNeeds
from fact.core.enums import INFORMATIONAL_NOTIFICATION_TYPES, NotificationType
from fact.core.models import Notification, Project, Run
from fact.core.task_mirror_models import MirroredTask
from sqlalchemy import ColumnElement, Select, SQLColumnExpression, and_, func, not_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

# named, not "all but the informational": an older row may hold a type fact no longer has, which `TaskNeeds` cannot show
_ASKING = [each for each in NotificationType if each not in INFORMATIONAL_NOTIFICATION_TYPES]


def _needs(found: Notification, need: ItemNeed) -> TaskNeeds:
    return TaskNeeds(
        notification_id=found.id,
        run_id=found.run_id,
        notification_type=found.notification_type,
        title=found.title,
        body=found.body,
        task_key=found.task_key,
        link=found.link,
        gate_id=gate_id_of(found),
        held_reason=found.held_reason,
        review_reasons=found.review_reasons,
        **need._asdict(),
    )


async def _newest(session: AsyncSession, about: ColumnElement[bool]) -> TaskNeeds | None:
    query = (
        select(Notification)
        .where(
            about,
            Notification.resolved_at.is_(None),
            Notification.notification_type.in_(_ASKING),
        )
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(1)
    )
    found = await session.scalar(query)
    if found is None:
        return None
    return _needs(found, (await human_needs(session, [found])).get(found.id, ItemNeed()))


async def task_needs(session: AsyncSession, task_key: str, run_ids: list[str]) -> TaskNeeds | None:
    """Return what the task or these runs of it need from a person; None when nothing asks."""
    return await _newest(
        session, or_(func.lower(Notification.task_key) == task_key.lower(), Notification.run_id.in_(run_ids))
    )


async def run_needs(session: AsyncSession, run_id: str) -> TaskNeeds | None:
    """Return what the run needs from a person; None when nothing asks."""
    return await _newest(session, Notification.run_id == run_id)


# the task a notification is about, lower-cased: the one it names, else its run's; NULL when it is about none
_TASK_KEY = func.lower(func.coalesce(Notification.task_key, Run.task_key))


def _waiting(*columns: SQLColumnExpression[Any]) -> Select[*tuple[Any, ...]]:
    """Select `columns` of the open notifications that ask something of a person and are no project problem."""
    query = select(*columns).select_from(Notification).outerjoin(Run, Run.id == Notification.run_id)
    return query.where(Notification.resolved_at.is_(None), asks(), not_(is_problem()))


def task_needing_you(project: str) -> ColumnElement[bool]:
    """Whether the mirrored task of `project` waits on a person, as `needing_you` says of its runs."""
    of_project = Notification.project_id.in_(select(Project.id).where(Project.name == project))
    # a NULL among the keys would make the condition's negation match nothing
    return func.lower(MirroredTask.key).in_(_waiting(_TASK_KEY).where(of_project, _TASK_KEY.is_not(None)))


async def needing_you(session: AsyncSession, runs: Collection[Run]) -> set[str]:
    """
    Return the ids of the runs that wait on a person: an open notification of the run, or of its task, asks something.

    A task's are those that name it and those of any of its runs, of the run's own project alone: another project may
    follow the same issue, and the viewer may not see that one.
    """
    if not runs:
        return set()
    of_tasks = and_(
        Notification.project_id.in_({run.project_id for run in runs}),
        _TASK_KEY.in_({run.task_key.lower() for run in runs}),
    )
    query = _waiting(Notification.run_id, Notification.project_id, _TASK_KEY).where(
        or_(Notification.run_id.in_([run.id for run in runs]), of_tasks)
    )
    found = (await session.execute(query)).all()
    waiting_runs = {run_id for run_id, _, _ in found}
    waiting_tasks = {(project_id, key) for _, project_id, key in found}
    return {run.id for run in runs if run.id in waiting_runs or (run.project_id, run.task_key.lower()) in waiting_tasks}

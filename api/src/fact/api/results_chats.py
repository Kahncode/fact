"""
Chats on results (`docs/spec/experiments.md`, A chat on the results): a comparison, an experiment or a benchmark task.

A person talks a subject through with an agent that has read its results, and may decide there. The chat's task is an
internal task of the subject's project, `fact:<project>/results-<subject>.<name>.<n>` (`fact.core.tasks`), whose
workflow is fact's built-in `results`; its runs are the project's own (`runs.built_in`). A subject has one chat at a
time, its newest open task (`open_chat`), in one of an AI edit's states (`fact.api.ai_edit.Edit`): `none`, `running`,
`draft`, `open_pr`, or `ended` once its task closed: its PR merged or closed, it was discarded, or the runs it asked
for started. The next chat of the subject is a new task, so on a work branch of its own.

The ending its agent proposes and the one a person took are in `fact.api.results_endings`.
"""

from fact.api.ai_edit import CREATE_ATTEMPTS, Edit, ended_edit, open_edit
from fact.api.benchmark_tasks import benchmark_task
from fact.api.experiments import declared, exposed_names
from fact.api.internal_tasks import InternalTaskExistsError, create_internal_task
from fact.api.mirror.store import find
from fact.api.projects import ref_of
from fact.core.builtin_workflows import RESULTS_CHAT_WORKFLOW
from fact.core.comparisons import Comparison
from fact.core.models import Project, Run, RunOutputRow
from fact.core.results_endings import ENDING_KEY, EndingName, ProposedEnding, ResultsAnswer, TakenEnding
from fact.core.run_output_keys import PROPOSAL_KEY, SETTLED_PROPOSALS
from fact.core.settings import Settings
from fact.core.setups import named
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import (
    ResultsSubject,
    internal_key,
    results_chat_name,
    results_chat_of,
    results_chats_prefix,
)
from fastapi import HTTPException, status
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer


async def comparison_of(session: AsyncSession, project: Project, name: str) -> Comparison:
    """Return the project's comparison named by its id; 404 for none, or another project's."""
    row = await session.get(Comparison, int(name)) if name.isascii() and name.isdigit() else None
    if row is None or row.project_id != project.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Project {project.name} has no comparison {name}")
    return row


def _comparison_title(row: Comparison) -> str:
    """Return its title, the one its page shows: `sonnet, haiku and opus against default`."""
    names = [setup.name for setup in named(row.setups)]
    reference = names.pop(row.reference)
    *first, last = names
    return f"{' and '.join([', '.join(first), last] if first else [last])} against {reference}"


async def subject_title(
    settings: Settings, session: AsyncSession, project: Project, subject: ResultsSubject, name: str
) -> str:
    """Return the subject's title; 404 when the project has none such."""
    if subject == ResultsSubject.COMPARISON:
        row = await comparison_of(session, project, name)
        return _comparison_title(row)
    if subject == ResultsSubject.BENCHMARK:
        _, task = await benchmark_task(session, project, internal_key(project.name, name))
        return task.title or name
    known = await declared(settings, ref_of(project)) or {}
    if name not in known and name not in await exposed_names(session, project):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Project {project.name} has no experiment {name}")
    return name


async def open_chat(session: AsyncSession, project: str, subject: ResultsSubject, name: str) -> MirroredTask | None:
    """Return the task of the subject's open chat, the newest; None without one."""
    start = internal_key(project, results_chats_prefix(subject, name))
    query = (
        select(MirroredTask)
        .where(MirroredTask.project == project, MirroredTask.key.startswith(start, autoescape=True))
        .where(MirroredTask.state == "open")
        .order_by(MirroredTask.id.desc())
        .limit(1)
        .options(undefer(MirroredTask.body))
    )
    return await session.scalar(query)


async def chat_state(session: AsyncSession, project: str, task: MirroredTask) -> Edit:
    """Read where the chat of `task` is (module docstring)."""
    return await (open_edit(session, project, task) if task.state == "open" else ended_edit(session, task))


async def create_chat(
    session: AsyncSession, project: str, subject: ResultsSubject, name: str, title: str
) -> MirroredTask:
    """Create (and commit) the task of the subject's next chat, or return the one another start opened meanwhile."""
    for _ in range(CREATE_ATTEMPTS):
        number = await _next_number(session, project, subject, name)
        # read after the number: another start's task is seen here, or takes this number and fails the insert
        if (row := await open_chat(session, project, subject, name)) is not None:
            return row
        try:
            return await create_internal_task(
                session,
                project,
                results_chat_name(subject, name, number),
                title=title,
                body="",
                work_type="chore",
                workflow=RESULTS_CHAT_WORKFLOW,
            )
        except InternalTaskExistsError, IntegrityError:
            await session.rollback()  # the next try returns the other start's task
    raise HTTPException(status.HTTP_409_CONFLICT, f"Could not open a chat on {subject} {name}")


async def _next_number(session: AsyncSession, project: str, subject: ResultsSubject, name: str) -> int:
    """Return one past the subject's highest chat number, its runs' tasks counted, so none is used twice."""
    start = internal_key(project, results_chats_prefix(subject, name))
    rows = await session.scalars(select(MirroredTask.key).where(MirroredTask.key.startswith(start, autoescape=True)))
    runs = await session.scalars(select(Run.task_key).where(Run.task_key.startswith(start, autoescape=True)).distinct())
    return max((chat.number for key in [*rows, *runs] if (chat := results_chat_of(key)) is not None), default=0) + 1


async def taken_ending(session: AsyncSession, key: str) -> TakenEnding | None:
    """Return the ending a person took in the chat of task `key`, if any."""
    query = (
        select(RunOutputRow.data)
        .join(Run, Run.id == RunOutputRow.run_id)
        .where(func.lower(Run.task_key) == key.lower(), RunOutputRow.key == ENDING_KEY)
        .order_by(RunOutputRow.id.desc())
        .limit(1)
    )
    data = await session.scalar(query)
    return TakenEnding.model_validate(data) if data else None


def can_take(taken: TakenEnding | None, name: EndingName) -> bool:
    """Whether a person may take ending `name`: none was taken, or the session never confirmed that same one."""
    return taken is None or (taken.unconfirmed and taken.name == name)


async def proposed_ending(session: AsyncSession, run_id: str) -> ProposedEnding | None:
    """Return the ending the agent last proposed in run `run_id`; None when it proposes none, or its chat is settled."""
    query = select(RunOutputRow.data).where(
        RunOutputRow.run_id == run_id,
        RunOutputRow.key == PROPOSAL_KEY,
        RunOutputRow.state.is_(None) | RunOutputRow.state.not_in(SETTLED_PROPOSALS),
    )
    data = await session.scalar(query)
    try:
        return ResultsAnswer.model_validate(data).ending if data else None
    except ValidationError:  # an earlier version's
        return None


async def find_chat(session: AsyncSession, project: str, key: str) -> MirroredTask:
    """Return the project's results chat task `key`; 404 for any other."""
    row = await find(session, key) if results_chat_of(key) is not None else None
    if row is None or row.project != project:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{project} has no chat {key}")
    return row

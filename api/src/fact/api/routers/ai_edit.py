"""
A project's AI edit (`docs/spec/ui-chats.md`, AI edit; `fact.api.ai_edit`): start or continue it, read it, discard it.

`POST /projects/{project}/edit` (`{message?}`, the project's admins) starts the project's edit, or continues the one it
has: a draft resumes (its run gets the message, if any, as its first prompt, `RunInput.resume_message`); an edit
whose PR is open starts a new session on the same task and work branch, its first context the conversation, the PR's
link and its review comments (`RunInput.opening_context`; the task's body stays the person's first message) and the
message as an instruction; otherwise a new edit task of the project, `fact:<project>/edit-<n>`, the message its body
(empty: the agent speaks first). The run is a person's start (`start_task` with `plan`): fact's built-in `edit`
workflow, a run of the project on its runner pool, at its cost. 409 while an edit runs, and while AI edit is not
offered (`offered`): the project's `.fact/project.yaml` does not read, or no runner of its pool is connected.

`GET /projects/{project}/edit` reads the project's current edit: none, a draft, an open PR (its number and URL), or
running (its run); with `?key=`, its edit of that task, the current one or one that ended (its PR merged or closed). `POST /projects/{project}/edit/discard` discards its draft as planning's Discard does
(`fact.api.routers.planning_drafts.discard`), the work branch deleted from the home. Each write is audited.

An onboarding project's edit is its setup (`docs/spec/onboarding.md`): its page uses these same routes, and a new one
starts the factory's `onboard` workflow with New project's choices, on the factory's pool.

A start of an edit whose task exists takes the session prepared while the person typed (`POST
/projects/{project}/edit/prepare`, `fact.api.routers.chat_prepare`), when there is one: its run id.
"""

from typing import Annotated

from fact.api import audit, prepared_sessions
from fact.api.ai_edit import (
    Edit,
    EditState,
    continuation,
    create_setup_task,
    create_task,
    current_edit,
    edit_of,
)
from fact.api.ai_edit_offer import offered
from fact.api.auth import USER
from fact.api.auth.policy import project
from fact.api.auth.resolvers import by_project
from fact.api.authors import author_of
from fact.api.deps import get_session
from fact.api.onboarding import setup_choices
from fact.api.planning_sessions import session_not_started
from fact.api.projects import is_onboarding
from fact.api.routers.planning_drafts import DraftDiscarded, discard
from fact.api.routers.run_start import RunStart, RunStarted, start_task
from fact.api.run_instructions import INSTRUCTIONS_MAX_CHARS
from fact.core.conversation import MESSAGE_MAX_CHARS
from fact.core.enums import ChangeSetState
from fact.core.factory_project import is_factory
from fact.core.logging import get_logger
from fact.core.models import Project
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import parse_key
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)
router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]


class EditIn(BaseModel):
    message: str = Field(default="", max_length=MESSAGE_MAX_CHARS)  # the first message; empty: the agent speaks first


class EditPR(BaseModel):
    repo: str
    number: int
    url: str
    state: ChangeSetState = ChangeSetState.OPEN  # merged or closed once its edit ended


class CurrentEdit(BaseModel):
    """A project's current AI edit: its state, its session task, its last run and the PR it opened."""

    state: EditState
    key: str | None = None  # its session task, `fact:_factory/edit-<n>`
    run_id: str | None = None  # its last run: the running one, the draft's, the one that opened the PR
    pr: EditPR | None = None  # its open PR, once a run opened it


class EditStarted(BaseModel):
    key: str  # the edit's session task
    run: RunStarted  # its new run
    resumed: bool  # a draft resumed, or a new session on an open PR's branch, rather than a new edit


def _current(edit: Edit) -> CurrentEdit:
    pr = None
    if edit.pr is not None:
        pr = EditPR(repo=edit.pr.repo, number=edit.pr.number, url=edit.pr.url, state=edit.pr_state)
    return CurrentEdit(
        state=edit.state,
        key=edit.task.key if edit.task is not None else None,
        run_id=edit.run.id if edit.run is not None else None,
        pr=pr,
    )


async def _project(session: AsyncSession, name: str) -> Project:
    row = await session.scalar(select(Project).where(Project.name == name))
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown project: {name}")
    if is_factory(row.name):
        raise HTTPException(status.HTTP_409_CONFLICT, "The factory project's .fact/ ships with fact: it has no AI edit")
    return row


async def start_session(  # noqa: PLR0913 - the start's own parts
    request: Request,
    session: AsyncSession,
    key: str,
    *,
    instructions: str = "",
    opening_context: str = "",
    message: str = "",
    prepared: str | None = None,
) -> RunStarted:
    if len(instructions) > INSTRUCTIONS_MAX_CHARS:  # a message continuing an edit is the run's instruction
        detail = f"A message continuing an edit is at most {INSTRUCTIONS_MAX_CHARS} characters"
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail)
    body = RunStart(task_key=key, project=parse_key(key).project, override_deps=True, instructions=instructions)
    author = await author_of(request, session)
    return await start_task(
        request.app.state,
        body,
        session,
        plan=True,
        user=request.state.viewer.user_id,
        author=author,
        opening_context=opening_context,
        message=message,
        run_id=prepared,
    )


async def _new_task(session: AsyncSession, row: Project, message: str) -> MirroredTask:
    """Create the project's next edit task: its setup's while it is onboarding, with the choices it was created with."""
    if is_onboarding(row):
        return await create_setup_task(session, row.name, message, await setup_choices(session, row.name))
    return await create_task(session, row.name, message)


@router.post(
    "/projects/{project}/edit",
    dependencies=[project("admin", by_project())],
    status_code=status.HTTP_201_CREATED,
)
async def start_edit(project: str, body: EditIn, request: Request, session: Session) -> EditStarted:
    """Start or continue the project's AI edit (module docstring); 409 while it runs."""
    row = await _project(session, project)
    if not is_onboarding(row):  # a setup runs on the factory's pool: the project has no runner yet
        await offered(request.app.state.settings, session, row)
    edit = await current_edit(session, row.name)
    if edit.state == "running" and edit.run is not None:
        detail = f"{row.name} has an AI edit running: run {edit.run.id} ({edit.task.key if edit.task else ''})"
        raise HTTPException(status.HTTP_409_CONFLICT, detail)
    user, key = request.state.viewer.user_id, edit.task.key if edit.task is not None else None
    prepared = await prepared_sessions.take(session, row.name, user, "edit", key) if key is not None else None
    if edit.state == "draft" and edit.task is not None:  # Resume: its saved session picks up the new message
        run = await start_session(request, session, edit.task.key, message=body.message.strip(), prepared=prepared)
        started = EditStarted(key=edit.task.key, run=run, resumed=True)
    elif edit.state == "open_pr" and edit.task is not None and edit.pr is not None:
        # the task's body stays the person's first message; the new message joins the conversation as an instruction
        context = await continuation(request.app.state.settings, session, edit.task, edit.pr)
        run = await start_session(
            request, session, edit.task.key, instructions=body.message, opening_context=context, prepared=prepared
        )
        started = EditStarted(key=edit.task.key, run=run, resumed=True)
    else:
        task = edit.task or await _new_task(session, row, body.message)
        if edit.task is not None:  # an open edit task that never ran: it takes this message
            task.body = body.message
            await session.commit()
        key, setup = task.key, is_onboarding(row)  # read now: a refusal's rollback expires the row
        try:
            run = await start_session(request, session, key, prepared=prepared)
        except Exception:  # a refusal, Temporal down or anything else: a new edit task got no run, so it goes
            await session.rollback()
            if not setup:  # a setup's stays: it holds New project's choices, and starting reuses it
                await session_not_started(session, key)
            raise
        started = EditStarted(key=key, run=run, resumed=False)
    detail = {"run_id": started.run.run_id, "resumed": started.resumed, "state": edit.state}
    await audit.record(session, request, "edit.start", started.key, project=row, detail=detail)
    await session.commit()
    log.info("edit_started", project=row.name, task_key=started.key, run_id=started.run.run_id, was=edit.state)
    return started


@router.get("/projects/{project}/edit", dependencies=[project("read", by_project(), anonymous=True)])
async def read_edit(project: str, session: Session, key: str | None = None) -> CurrentEdit:
    """
    Read the project's current AI edit: none, a draft, an open PR, or running.

    With `key`, its edit of that task (a chat's own page): the current one, or one that ended, with its PR merged or
    closed; 404 when the project has no edit of that task.
    """
    row = await _project(session, project)
    if key is None:
        return _current(await current_edit(session, row.name))
    edit = await edit_of(session, row.name, key)
    if edit is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{row.name} has no AI edit {key}")
    return _current(edit)


@router.post("/projects/{project}/edit/discard", dependencies=[project("admin", by_project())])
async def discard_edit(project: str, request: Request, session: Session) -> DraftDiscarded:
    """
    Discard the project's AI edit draft, as planning's Discard does (`planning_drafts.discard`).

    Its run is cancelled if open, its work branch deleted from the home and its session task closed `dropped`; 409
    with no draft or with its PR open.
    """
    row = await _project(session, project)
    edit = await current_edit(session, row.name)
    if edit.task is None or edit.state not in {"draft", "running"}:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{row.name} has no AI edit draft to discard")
    owner = parse_key(edit.task.key).project  # the factory's, for a setup
    owner_id = row.id if owner == row.name else await session.scalar(select(Project.id).where(Project.name == owner))
    if owner_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown project: {owner}")
    discarded = await discard(request, session, owner_id, edit.task.key, [row.home_repo])
    detail = {"run_id": discarded.run_id, "deleted": discarded.deleted_branches}
    await audit.record(session, request, "edit.discard", edit.task.key, project=row, detail=detail)
    await session.commit()
    return discarded

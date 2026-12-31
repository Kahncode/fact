"""
The task's conversation: its messages, recorded by the workflow and read by the UI, and the files they show.

The workflow records each message through `record_message` (`PUT /runs/{id}/messages/{key}`, `runner(run)`: a run token
of that run), its files stored before it (`docs/spec/chat-files.md`). A file is an agent's own work, so it is served
shut in: never sniffed, and a page or an SVG under `FILE_POLICY`, which lets its inline scripts run and gives it no
origin, no network and no other file, whether the UI frames it or its address is opened directly. A file a person
attached is a picture, a text or a download, never a page (`fact.api.chat_uploads`). A text is served as plain text.
"""

import asyncio
from datetime import datetime
from typing import Annotated, Literal

from fact.api.auth import RUNNER, USER
from fact.api.auth.policy import project, runner
from fact.api.auth.resolvers import by_run
from fact.api.auth.scope import require_run_pool
from fact.api.chat_answered import tell_answered
from fact.api.deps import get_session
from fact.api.events import ChangeType, changed
from fact.api.lookups import run_or_404
from fact.api.notification_resolve import message_recorded
from fact.api.push.delivery import deliver_soon
from fact.api.routers.artifacts import Store, stored_file
from fact.core.attached_files import attached_key
from fact.core.chat_files import ANY_TYPE, PAGE_TYPE, PICTURE_TYPES, SVG_TYPE, TEXT_TYPE, ChatFile, chat_file_key
from fact.core.chat_questions import ChatQuestion, QuestionAnswer
from fact.core.conversation import AUTHOR_MAX_CHARS, AuthorType, MessageSource
from fact.core.conversation_models import TaskMessage
from fact.core.enums import RunTrigger
from fact.core.models import Run
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Path, Query, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1")

Session = Annotated[AsyncSession, Depends(get_session)]
Key = Annotated[str, Path(max_length=100)]
MAX_ID = 2**31 - 1  # an `Integer` column's: Postgres refuses to compare it with more
FILE_POLICY = (
    "sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
    "img-src data: blob:; font-src data: blob:; base-uri 'none'; form-action 'none'; frame-ancestors 'self'"
)


class RecordedMessageIn(BaseModel):
    author_type: AuthorType
    author: str = Field(max_length=AUTHOR_MAX_CHARS)
    source: MessageSource
    body: str
    stage_id: str | None = Field(default=None, max_length=100)
    questions: list[ChatQuestion] = Field(default_factory=list)
    answers: list[QuestionAnswer] = Field(default_factory=list)
    files: list[ChatFile] = Field(default_factory=list)
    at: datetime


class MessageOut(BaseModel):
    """One message of a task's conversation, with its author and source."""

    id: int
    run_id: str
    key: str  # unique within its run, and the message's name in its files' addresses
    stage_id: str | None
    author_type: AuthorType
    author: str
    source: MessageSource
    body: str
    questions: list[ChatQuestion]  # what the agent asks with this reply
    answers: list[QuestionAnswer]  # a person's, each to its question; `body` says them too
    files: list[ChatFile]  # what it shows, and what it names that is not shown, with why
    files_deleted: bool  # the run's files were deleted (`Run.files_deleted_at`): none of `files` opens any more
    at: datetime


@router.put("/runs/{run_id}/messages/{key}", dependencies=[RUNNER, runner(run=True)])
async def record_message(  # noqa: PLR0913 - the route's parameters
    run_id: str, key: Key, body: RecordedMessageIn, *, request: Request, session: Session, background: BackgroundTasks
) -> MessageOut:
    """
    Add a message to the run's task's conversation, once per key: recording it again returns the first.

    A new message is its run's change hint on `/stream`: the conversation is read again (no hint otherwise reaches it
    once the session waits). It is on the devices of who wrote in the chat at once (`fact.api.push`).
    """
    run = await run_or_404(session, run_id)
    await require_run_pool(request, session, run)
    deleted_at = run.files_deleted_at  # read now: a rollback below expires the run
    row = await _message(session, run_id, key)
    if row is None:
        row = TaskMessage(project_id=run.project_id, task_key=run.task_key, run_id=run_id, key=key, **body.model_dump())
        session.add(row)
        try:
            await session.flush()  # before any other query; no savepoint: its release would publish the hints early
        except IntegrityError:  # the same message recorded at the same moment: the first one stands
            await session.rollback()
            row = await _message(session, run_id, key)
            if row is None:
                raise
            return _out(row, deleted_at)
        changed(session, ChangeType.RUN, [run_id], run.project_id)  # the page showing its conversation reads it again
        if body.author_type != AuthorType.PERSON:
            changed(session, ChangeType.CHAT, [run_id], run.project_id, run_id)
        await message_recorded(session, run.task_key)  # someone wrote in the chat: its `chat_open` no longer applies
        await session.commit()
        background.add_task(deliver_soon, request.app.state)
        if body.author_type != AuthorType.PERSON and run.trigger == RunTrigger.PLAN:  # its turn waits for no answer now
            background.add_task(tell_answered, request.app.state, run_id, replied=True)
    return _out(row, deleted_at)


@router.get("/runs/{run_id}/conversation", dependencies=[USER, project("read", by_run(), anonymous=True)])
async def conversation(
    run_id: str,
    session: Session,
    after: Annotated[int | None, Query(ge=0, le=MAX_ID, description="The highest message id the reader has")] = None,
    held: Annotated[int, Query(ge=0, description="With `after`: how many messages the reader has")] = 0,
    held_deleted: Annotated[
        int, Query(ge=0, description="With `after`: how many of them it has with `files_deleted`")
    ] = 0,
) -> list[MessageOut]:
    """
    Read the run's task's conversation, across all its runs, oldest first: whole, or what the reader does not have.

    The marker is the highest id the reader has, not a time: a message recorded late has an earlier `at` but a higher
    id. An id alone still misses two changes, so the reader also says what it counts up to it: two messages recorded at
    once may commit in the other order of their ids (`held` is then one short, and everything is answered), and a run's
    files are deleted long after its messages (`held_deleted` differs, and the messages without files are answered
    again). The reader joins the answer to what it has by id, the answer's message winning.
    """
    run = await run_or_404(session, run_id)
    of_task = (TaskMessage.project_id == run.project_id, TaskMessage.task_key == run.task_key)
    query = (
        select(TaskMessage, Run.files_deleted_at)
        .join(Run, Run.id == TaskMessage.run_id)
        .where(*of_task)
        .order_by(TaskMessage.at, TaskMessage.id)
    )
    if after is not None:
        counts = (
            select(func.count(TaskMessage.id), func.count(Run.files_deleted_at))
            .join(Run, Run.id == TaskMessage.run_id)
            .where(*of_task, TaskMessage.id <= after)
        )
        recorded, deleted = (await session.execute(counts)).one()
        if recorded == held:
            later = TaskMessage.id > after
            query = query.where(later if deleted == held_deleted else or_(later, Run.files_deleted_at.is_not(None)))
    return [_out(row, deleted_at) for row, deleted_at in (await session.execute(query)).all()]


@router.get(
    "/runs/{run_id}/messages/{key}/files/{file_id}",
    dependencies=[USER, project("read", by_run(), anonymous=True)],
    response_class=Response,
    responses={200: {"description": "The file", "content": {"application/octet-stream": {}}}},
)
async def message_file(run_id: str, key: Key, file_id: str, store: Store, session: Session) -> Response:
    """
    Read one file of a message, for whoever may read its conversation: a picture, a text or an agent's page inline.

    A text is plain text, a person's HTML and SVG included, and an agent's page is HTML. Anything else is a download.

    404 for a file its message does not show, and once its run's files are deleted.
    """
    row = await _message(session, run_id, key)
    files = [ChatFile.model_validate(each) for each in row.files] if row is not None else []
    file = next((each for each in files if each.id == file_id and each.media_type is not None), None)
    if file is None or file.media_type is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File not found")
    headers = {"X-Content-Type-Options": "nosniff", "Content-Security-Policy": FILE_POLICY}
    person = row is not None and row.author_type == AuthorType.PERSON
    media, disposition = _served(file.media_type, person=person)
    key_of = attached_key if person else chat_file_key
    return await asyncio.to_thread(
        stored_file,
        store,
        key_of(run_id, file.id, file.name),
        media,
        headers,
        disposition=disposition,
        as_stored=person,  # as they sent it
        name=file.name,
    )


def _served(media: str, *, person: bool) -> tuple[str, Literal["inline", "attachment"]]:
    """Return the media type and the disposition a file is served with: a page and an SVG are drawn only of an agent's."""
    if media in PICTURE_TYPES:
        return media, "inline"
    if media == TEXT_TYPE or (media in {PAGE_TYPE, SVG_TYPE} and not person):
        return f"{media}; charset=utf-8", "inline"
    return ANY_TYPE, "attachment"


async def _message(session: AsyncSession, run_id: str, key: str) -> TaskMessage | None:
    return await session.scalar(select(TaskMessage).where(TaskMessage.run_id == run_id, TaskMessage.key == key))


def _out(row: TaskMessage, files_deleted_at: datetime | None) -> MessageOut:
    return MessageOut.model_validate(
        {
            **{name: getattr(row, name) for name in MessageOut.model_fields if name != "files_deleted"},
            "files_deleted": files_deleted_at is not None,
        }
    )

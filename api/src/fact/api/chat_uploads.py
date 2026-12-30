"""
The files a person attaches to a chat's message (`docs/spec/chat-files.md`), from their upload to their message.

A file is uploaded before its message, and before any run (`fact.api.routers.chat_uploads`). Every route that takes a
chat's message takes their ids (`FileIds`) and sends inside `sending`: each file is the sender's own, of the message's
project and sent once. It is taken first, so two messages at once never share one, and given back when the message is
refused. `store_with_run` copies the bytes under the message's run before the workflow hears of them, since its turn
reads them there at once; the upload goes once the message is taken. A copy whose message was refused stays with the
run's files: whether a call that timed out reached the workflow is not known.

A day later the upload goes, sent or not (`fact.api.sync.chat_uploads`).
"""

import asyncio
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from http import HTTPStatus
from typing import Annotated, NoReturn

from fact.core.artifacts import ArtifactStore
from fact.core.attached_files import ATTACHED_MAX_FILES, attached_key, upload_key, upload_prefix
from fact.core.chat_files import AttachedFile, ChatFile
from fact.core.conversation import AuthorType
from fact.core.conversation_models import ChatUpload, TaskMessage
from fact.core.db import changed_rows
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.models import Project, Run
from fastapi import HTTPException, Request
from pydantic import Field
from sqlalchemy import String, cast, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)

# the ids of the uploads a message sends, beside its text or its answers
FileIds = Annotated[list[Annotated[str, Field(max_length=32)]], Field(default_factory=list)]


def _refuse(detail: str) -> NoReturn:
    raise HTTPException(HTTPStatus.UNPROCESSABLE_CONTENT, detail)


def file_of(row: ChatUpload) -> ChatFile:
    """Return the upload as the record of a message's file."""
    return ChatFile(id=row.id, name=row.name, media_type=row.media_type, size=row.size)


async def _take(session: AsyncSession, project: str, user: int | None, ids: list[str]) -> list[ChatFile]:
    """Mark the uploads sent, in the order given, and commit; 422 naming the first that cannot be."""
    query = (
        select(ChatUpload)
        .join(Project, Project.id == ChatUpload.project_id)
        .where(ChatUpload.id.in_(ids), func.lower(Project.name) == project.lower())
    )
    rows = {row.id: row for row in await session.scalars(query)}
    for each in ids:
        row = rows.get(each)
        if row is None or row.user_id != user:  # another's file is not told apart from none
            _refuse(f"File {each} is not one you attached in {project}, or it was deleted: attach it again")
        if row.sent_at is not None:
            _refuse(f"{row.name} was already sent: attach it again")
    marked = update(ChatUpload).where(ChatUpload.id.in_(ids), ChatUpload.sent_at.is_(None)).values(sent_at=utcnow())
    if await changed_rows(session, marked.execution_options(synchronize_session=False)) != len(ids):
        await session.rollback()
        _refuse("A file was sent by another message at the same moment: attach it again")
    await session.commit()
    return [file_of(rows[each]) for each in ids]


@asynccontextmanager
async def sending(
    request: Request, session: AsyncSession, project: str, ids: Sequence[str]
) -> AsyncGenerator[list[ChatFile]]:
    """Take the uploads `ids` for one message and yield their records; a message that is refused gives them back."""
    if not ids:
        yield []
        return
    if len(ids) > ATTACHED_MAX_FILES:
        _refuse(f"A message has at most {ATTACHED_MAX_FILES} files: this one has {len(ids)}")
    wanted = list(dict.fromkeys(ids))
    files = await _take(session, project, request.state.viewer.user_id, wanted)
    try:
        yield files
    except BaseException:
        await session.rollback()
        given_back = update(ChatUpload).where(ChatUpload.id.in_(wanted)).values(sent_at=None)
        await session.execute(given_back.execution_options(synchronize_session=False))
        await session.commit()
        raise
    for each in wanted:
        await forget_upload(request.app.state.artifacts, each)


async def store_with_run(store: ArtifactStore, run_id: str, files: Sequence[ChatFile]) -> None:
    """Copy a message's uploads to their place under its run; again for the same message writes the same objects."""
    for each in files:
        try:
            await asyncio.to_thread(
                store.copy, upload_key(each.id, each.name), attached_key(run_id, each.id, each.name)
            )
        except FileNotFoundError:
            _refuse(f"{each.name} was deleted: attach it again")


async def attached_before(session: AsyncSession, project_id: int, task_key: str) -> list[AttachedFile]:
    """Return the files people attached in the task's conversation, oldest first, each saying whether it was deleted."""
    query = (
        select(TaskMessage.run_id, TaskMessage.files, Run.files_deleted_at)
        .join(Run, Run.id == TaskMessage.run_id)
        .where(TaskMessage.project_id == project_id, TaskMessage.task_key == task_key)
        .where(TaskMessage.author_type == AuthorType.PERSON, cast(TaskMessage.files, String) != "[]")
        .order_by(TaskMessage.at, TaskMessage.id)
    )
    return [
        AttachedFile.model_validate({**each, "run_id": run_id, "deleted": deleted_at is not None})
        for run_id, files, deleted_at in (await session.execute(query)).all()
        for each in files
    ]


async def forget_upload(store: ArtifactStore, file: str) -> bool:
    """Delete an upload's bytes; False when the store failed, which the daily pass makes up for."""
    try:
        await asyncio.to_thread(store.delete_prefix, upload_prefix(file))
    except Exception as exc:  # noqa: BLE001 (whatever the store raised: the daily pass deletes it)
        log.warning("chat_upload_delete_failed", file_id=file, error=str(exc))
        return False
    return True

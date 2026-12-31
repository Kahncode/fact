"""
Uploading a file for a chat's message (`docs/spec/chat-files.md`, What a person attaches; `fact.api.chat_uploads`).

`POST /projects/{project}/chat/files?name=` takes one file, its bytes the request's body and its media type the
`Content-Type`, from whoever may send a message in the project's chats, before the message and before any run. It is kept
as sent, unscrubbed. `DELETE` drops one its person takes back.
"""

from collections.abc import AsyncIterator
from http import HTTPStatus
from typing import Annotated

from fact.api import audit
from fact.api.auth import USER
from fact.api.auth.chat_acts import ChatLevel, chat_act
from fact.api.auth.policy import project
from fact.api.auth.resolvers import by_project
from fact.api.chat_uploads import file_of, forget_upload
from fact.api.deps import get_session
from fact.api.lookups import project_or_404
from fact.api.routers.artifacts import Store
from fact.core.attached_files import ATTACHED_MAX_BYTES, attached_type, safe_name, upload_key
from fact.core.chat_files import ChatFile, TextCheck
from fact.core.conversation_models import ChatUpload
from fact.core.logging import get_logger
from fact.core.model_columns import new_id, utcnow
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)
router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]
BODY = {
    "requestBody": {
        "required": True,
        "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}},
    }
}


def _too_large(name: str) -> HTTPException:
    detail = f"{name} is larger than {ATTACHED_MAX_BYTES // 1024 // 1024} MB"
    return HTTPException(HTTPStatus.CONTENT_TOO_LARGE, detail)


class _Counted:
    """The request's body as it is read, counted, checked for a text, and refused past the limit."""

    def __init__(self, request: Request, name: str) -> None:
        self._request, self._name = request, name
        self.size = 0
        self.text = TextCheck()

    async def chunks(self) -> AsyncIterator[bytes]:
        async for chunk in self._request.stream():
            self.size += len(chunk)
            if self.size > ATTACHED_MAX_BYTES:
                raise _too_large(self._name)
            self.text.feed(chunk)
            yield chunk


@router.post(
    "/projects/{project}/chat/files",
    dependencies=[project("write", by_project()), chat_act(ChatLevel.NEVER)],
    status_code=HTTPStatus.CREATED,
    openapi_extra=BODY,
)
async def upload_file(
    project: str,
    name: Annotated[str, Query(min_length=1, max_length=1000)],
    request: Request,
    store: Store,
    session: Session,
) -> ChatFile:
    """Keep a file for a message its sender has not sent yet: at most 20 MB (413), deleted after a day unsent."""
    row = await project_or_404(session, project)
    named = safe_name(name)
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > ATTACHED_MAX_BYTES:
        raise _too_large(named)
    file, body = new_id(), _Counted(request, named)
    await store.put_stream(upload_key(file, named), body.chunks(), scrub=False)
    upload = ChatUpload(
        id=file,
        project_id=row.id,
        user_id=request.state.viewer.user_id,
        name=named,
        media_type=attached_type(named, request.headers.get("content-type", ""), text=body.text.is_text()),
        size=body.size,
        created_at=utcnow(),
    )
    session.add(upload)
    try:
        detail = {"media_type": upload.media_type, "size": upload.size}
        await audit.record(session, request, "chat_file.upload", file, detail=detail)
        await session.commit()
    except Exception:
        await forget_upload(store, file)  # no row would ever name it
        raise
    log.info("chat_file_uploaded", file_id=file, project=row.name, media_type=upload.media_type, size=body.size)
    return file_of(upload)


@router.delete(
    "/projects/{project}/chat/files/{file_id}",
    dependencies=[project("write", by_project()), chat_act(ChatLevel.NEVER)],
    status_code=HTTPStatus.NO_CONTENT,
)
async def delete_file(project: str, file_id: str, request: Request, store: Store, session: Session) -> None:
    """Drop a file its person takes back before sending it; 404 for any other's, and one already sent."""
    row = await project_or_404(session, project)
    upload = await session.get(ChatUpload, file_id)
    mine = upload is not None and (upload.project_id, upload.user_id) == (row.id, request.state.viewer.user_id)
    if upload is None or not mine or upload.sent_at is not None:
        raise HTTPException(HTTPStatus.NOT_FOUND, "File not found")
    await session.delete(upload)
    await audit.record(session, request, "chat_file.delete", file_id)
    await session.commit()
    await forget_upload(store, file_id)

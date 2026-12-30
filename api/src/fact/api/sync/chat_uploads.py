"""
The day-old uploads of chats' messages are deleted (`docs/spec/chat-files.md`), once a day (`fact.api.sync.daily`).

On both stores, never sent or sent: a sent one's bytes are its run's, and its row was kept only to say so.
"""

from datetime import datetime, timedelta

from fact.api.chat_uploads import forget_upload
from fact.api.sync.budget import Deadline
from fact.core.conversation_models import ChatUpload
from sqlalchemy import delete, select
from starlette.datastructures import State

UPLOAD_KEPT = timedelta(days=1)
UPLOADS_PER_BATCH = 200


async def delete_old_uploads(state: State, deadline: Deadline, now: datetime) -> int:
    """Delete the uploads a day old, bytes then row, batch after batch; return how many. A failed one waits a day."""
    deleted, after = 0, ""
    while not deadline.passed():
        query = (
            select(ChatUpload.id)
            .where(ChatUpload.created_at < now - UPLOAD_KEPT, ChatUpload.id > after)
            .order_by(ChatUpload.id)
            .limit(UPLOADS_PER_BATCH)
        )
        async with state.sessions() as session:
            ids = list(await session.scalars(query))
            if not ids:
                break
            after = ids[-1]
            gone = [each for each in ids if await forget_upload(state.artifacts, each)]
            await session.execute(delete(ChatUpload).where(ChatUpload.id.in_(gone)))
            await session.commit()
        deleted += len(gone)
    return deleted

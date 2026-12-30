"""What `store_chat_files` takes and gives back: the files a chat's reply names (`fact.core.chat_files`)."""

from uuid import UUID

from fact.core.chat_files import ChatFile
from fact.core.types import WorkspaceHandle
from pydantic import BaseModel, ConfigDict


class StoreChatFilesInput(BaseModel):
    """The files a turn's reply names, to store under its run (`store_chat_files`)."""

    model_config = ConfigDict(frozen=True)

    run_id: str
    handle: WorkspaceHandle
    reply_id: UUID  # the workflow's, one per reply: a retry gives each file the same id and key
    names: list[str]


class StoredChatFiles(BaseModel):
    """What became of each file the reply names, in the reply's order."""

    files: list[ChatFile]

"""The bodies of the Chats list (`fact.api.chats`)."""

from datetime import datetime
from typing import Literal

from fact.core.conversation import AuthorType
from pydantic import BaseModel

ChatState = Literal["answering", "your_turn", "ready_to_commit", "ready_for_pr", "in_review", "draft"]
ChatWorkflow = Literal["plan", "edit", "gate", "improve"]


class ChatOut(BaseModel):
    """One chat of the list: its task, project, workflow, state and last message, and whether the reader read it."""

    key: str  # its task: a session task, an issue being planned, an AI edit's `fact:<project>/edit-<n>`
    title: str
    project: str  # the project it is about: its task's
    workflow: ChatWorkflow  # `edit` an AI edit, `gate` a gate's chat, `improve` a chat on results
    state: ChatState
    run_id: str  # its last run: the open one, or the draft's
    last_message: str  # the last message's first characters (the task's body before any)
    last_author_type: AuthorType
    last_at: datetime  # when it was said
    unread: bool  # the reader has not opened it since its last message


class ChatCount(BaseModel):
    """How many chats of the list are the person's turn (`your_turn`): the count of the Chats tabs."""

    your_turn: int

"""The bodies of the Chats list (`fact.api.chats`) and its History (`fact.api.chat_history`)."""

from datetime import datetime
from typing import Literal

from fact.core.conversation import AuthorType
from fact.core.pool_pause import RunPause
from pydantic import BaseModel

ChatState = Literal[
    "answering",
    "your_turn",
    "ready_to_commit",
    "committing_plan",
    "ready_for_pr",
    "opening_pr",
    "saving_draft",
    "paused",
    "in_review",
    "draft",
]
# what a chat whose turn it is asks of the person
ReadyState = Literal["your_turn", "ready_to_commit", "ready_for_pr"]
ChatWorkflow = Literal["plan", "edit", "gate", "improve"]
# how a chat ended: its plan was committed and created tasks, only edited some, or only changed the spec; its task or
# gate was answered; its PR merged or closed; a person ended it, with nothing to write (`ended`); it started the runs it
# proposed; or its task closed or went on without it
ChatOutcome = Literal[
    "planned", "updated", "committed", "answered", "pr_merged", "pr_closed", "ended", "runs_started", "closed"
]


class ChatOut(BaseModel):
    """One chat of the list: its task, project, workflow, state and last message, and whether the reader read it."""

    key: str  # its task: a session task, an issue being planned, a gate's or a results chat's
    title: str
    project: str  # the project it is about: its task's
    workflow: ChatWorkflow  # `edit` it changes `.fact/` alone, `gate` a gate's chat, `improve` a chat on results
    state: ChatState
    paused: RunPause | None = None  # what paused its run, while its state is `paused`
    run_id: str  # its last run: the open one, or the draft's
    last_message: str  # the last message's first characters (the task's body before any)
    last_author_type: AuthorType
    last_at: datetime  # when it was said
    unread: bool  # the reader has not opened it since its last message


class ChatCount(BaseModel):
    """How many chats of the list are the person's turn (`your_turn`): the count of the Chats tabs."""

    your_turn: int


class ReadyChatOut(BaseModel):
    """A chat the person wrote in that waits on them, and whether its last reply shows as a card where they asked from."""

    key: str
    title: str
    project: str
    run_id: str
    message_id: int  # its last reply: a newer one is another
    state: ReadyState
    said_s_ago: float  # by the API's clock: a browser's own may be wrong
    card: bool  # they use fact in that browser, last of all theirs, and have the chat in view nowhere


class EndedChatOut(BaseModel):
    """One chat of the History: its task, project and workflow, how it ended, and its last message or what a search found."""

    key: str
    title: str
    project: str
    workflow: ChatWorkflow
    run_id: str  # its last session run; the page after this row starts `after` it
    outcome: ChatOutcome
    count: int | None  # how many tasks a `planned` chat created, or an `updated` one edited; else null
    last_message: str  # the last message's first characters (the task's body before any)
    passage: str | None  # the words around the match, when a search found it by a message; null when by its title
    ended_at: datetime  # when its last session ended


class ChatHistoryPage(BaseModel):
    """A page of the History, newest ended first, and whether more chats follow it."""

    chats: list[EndedChatOut]
    more: bool

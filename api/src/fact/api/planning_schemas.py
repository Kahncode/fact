"""The bodies of the routes that start a planning session (`fact.api.routers.planning`)."""

from fact.api.chat_about_schemas import ChatAboutIn
from fact.api.chat_uploads import FileIds
from fact.api.question_answers import Answers
from fact.api.start_task import RunStarted
from fact.core.conversation import MESSAGE_MAX_CHARS
from pydantic import BaseModel, Field


class SessionIn(BaseModel):
    # the person's first message, the task's body: blank only with `files`
    message: str = Field(default="", max_length=MESSAGE_MAX_CHARS)
    files: FileIds
    choice: str | None = Field(default=None, max_length=100)  # the pick of the composer's model picker; None: default
    about: ChatAboutIn | None = None  # what the chat was opened on; None: nothing in particular


class PlanIn(BaseModel):
    message: str = Field(default="", max_length=MESSAGE_MAX_CHARS)  # a chat's message: the new run's first prompt
    answers: Answers  # instead of a message, to what a draft's agent asked
    files: FileIds
    choice: str | None = Field(
        default=None, max_length=100
    )  # the pick of the composer's model picker; None: the draft's


class PlanningStarted(BaseModel):
    key: str  # the task the planning run works on: a new session task `fact:<project>/plan-<n>` for New task
    run: RunStarted  # its planning run

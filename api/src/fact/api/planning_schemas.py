"""The bodies of the routes that start a chat (`fact.api.routers.planning`)."""

from fact.api.chat_about_schemas import ChatAboutIn
from fact.api.chat_uploads import FileIds
from fact.api.question_answers import Answers
from fact.api.start_task import RunStarted
from fact.core.conversation import MESSAGE_MAX_CHARS
from fact.core.tasks import ResultsSubject
from pydantic import BaseModel, Field, model_validator


class ResultsAbout(BaseModel):
    """The results a chat that may end in one of their endings is on."""

    subject: ResultsSubject
    # a comparison's id, an experiment's name, a benchmark task's `bench-<n>`
    name: str = Field(min_length=1, max_length=100)


class SessionIn(BaseModel):
    # the person's first message, the task's body: blank only with `files`
    message: str = Field(default="", max_length=MESSAGE_MAX_CHARS)
    files: FileIds
    choice: str | None = Field(default=None, max_length=100)  # the pick of the composer's model picker; None: default
    about: ChatAboutIn | None = None  # what the chat was opened on; None: nothing in particular
    results: ResultsAbout | None = None  # the results it is on, a chat of theirs; None: a session task's

    @model_validator(mode="after")
    def _one_subject(self) -> SessionIn:
        if self.about is not None and self.results is not None:
            msg = "A chat is about a thing (`about`) or on results (`results`), not both"
            raise ValueError(msg)
        return self


class PlanIn(BaseModel):
    message: str = Field(default="", max_length=MESSAGE_MAX_CHARS)  # a chat's message: the new run's first prompt
    answers: Answers  # instead of a message, to what a draft's agent asked
    files: FileIds
    choice: str | None = Field(
        default=None, max_length=100
    )  # the pick of the composer's model picker; None: the draft's


class PlanningStarted(BaseModel):
    key: str  # the task the chat's run works on: a new session task `fact:<project>/plan-<n>` for New chat
    run: RunStarted  # its run

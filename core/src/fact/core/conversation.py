"""
The task's conversation: every message a person, an agent or fact said about a task, across all its runs.

Each message keeps its author and its source (`docs/spec/asking-a-person.md`, The task's conversation; the trust rule of
`docs/spec/security.md`). An interactive step (`fact.sdk.interactive`) records each one through the
`record_message` control activity, which stores it by run and key (`PUT /api/v1/runs/{id}/messages/{key}`), so a
retried attempt records it once.
"""

from datetime import datetime
from enum import StrEnum

from fact.core.chat_files import ChatFile
from fact.core.chat_questions import ChatQuestion, QuestionAnswer
from pydantic import BaseModel, ConfigDict, Field

MESSAGE_MAX_CHARS = 16000  # of a person's message; an agent's reply is kept whole
AUTHOR_MAX_CHARS = 200


class AuthorType(StrEnum):
    PERSON = "person"  # a person, named by their sign-in (`author`)
    AGENT = "agent"  # the agent of a step, named by its stage's label
    FACT = "fact"  # fact itself, such as what a commit wrote


class MessageSource(StrEnum):
    """Where a message was given; the Inbox, the issue and approval notes join later."""

    SESSION = "session"  # an interactive step
    INSTRUCTIONS = "instructions"  # instructions for the next run, given on Done, Reschedule or Run now
    STEERING = "steering"  # Add instruction on a running run: delivered to its running agent session, or its next
    # a command the agent ran by itself in an interactive turn (`/compact`), or one refused in a chat: shown as a notice
    COMMAND = "command"
    ENDING = "ending"  # the ending of a results chat the person took (`fact.core.results_endings`): shown as a step


class RecordMessageInput(BaseModel):
    """A message joins the task's conversation: stored once per run and `key`."""

    model_config = ConfigDict(frozen=True)

    run_id: str
    key: str = Field(max_length=100)  # unique within the run, such as `m3`
    author_type: AuthorType
    author: str = Field(max_length=AUTHOR_MAX_CHARS)
    source: MessageSource
    body: str
    stage_id: str | None = None  # the step it was said in, if any
    questions: list[ChatQuestion] = Field(default_factory=list)  # what the agent asks with its reply
    answers: list[QuestionAnswer] = Field(default_factory=list)  # a person's, to those questions: `body` says them too
    files: list[ChatFile] = Field(
        default_factory=list
    )  # what it shows or its person attached, stored before it is recorded
    at: datetime  # when it was said, the workflow's clock


class RunInstruction(BaseModel):
    """
    Instructions a person gave for the task's next run (Done, Reschedule, Run now): every agent session of it gets them.

    The run that takes them gets them in `RunInput.instructions`, oldest first (`docs/spec/asking-a-person.md`,
    Instructions).
    """

    model_config = ConfigDict(frozen=True)

    author: str
    at: datetime
    text: str
    answers: list[QuestionAnswer] = Field(default_factory=list)  # a chat's message that answers its draft's questions
    files: list[ChatFile] = Field(default_factory=list)  # a chat's message's (`fact.core.attached_files`)


class InstructionSource(StrEnum):
    """Where an instruction an agent step received was given."""

    NEXT_RUN = "next_run"  # instructions for the next run, given on Done, Reschedule or Run now (`RunInstruction`)
    ADD_INSTRUCTION = "add_instruction"  # Add instruction on the running run (the `instruct` signal)


class InstructionDelivery(StrEnum):
    """How an instruction reached the step's session."""

    CONTEXT = "context"  # in its context, at its start
    RUNNING_SESSION = "running_session"  # a user message while it ran


class StepInstruction(BaseModel):
    """
    One instruction an agent step's session received, as recorded on its row (`steps.instructions`).

    `text` is the person's text as the session got it, whole, under the heading fact puts above it.
    """

    model_config = ConfigDict(frozen=True)

    author: str
    at: datetime  # when the person gave it
    source: InstructionSource
    delivery: InstructionDelivery
    text: str

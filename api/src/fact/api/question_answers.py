"""
A chat's message that answers what the agent asked (`docs/spec/planning-sessions.md`, What the agent asks).

Every route that takes a chat's message takes the person's words or their `answers`, one per question. The answers become
the message's text here (`fact.core.chat_questions.answers_text`), which is what the agent, the audit log and the
chat list read; they stay beside it as data, for the page to show each question above its answer.
"""

from collections.abc import Sequence
from typing import Annotated

from fact.core.attached_files import file_names
from fact.core.chat_files import ChatFile
from fact.core.chat_questions import QUESTIONS_MAX, ChatQuestion, QuestionAnswer, answers_text, asked_text
from fact.core.conversation import MESSAGE_MAX_CHARS, AuthorType
from fact.core.conversation_models import TaskMessage
from fastapi import HTTPException, status
from pydantic import Field

# to the open questions, in order, a skipped one included; the message is then theirs and has no text of its own
Answers = Annotated[list[QuestionAnswer], Field(default_factory=list, max_length=QUESTIONS_MAX)]


def message_text(text: str, answers: Sequence[QuestionAnswer]) -> str:
    """Return the message's text, made of `answers` when it has some; 422 with both, or when it is too long."""
    if not answers:
        return text
    if text.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "A message has a text or answers, not both")
    said = answers_text(answers)
    if len(said) > MESSAGE_MAX_CHARS:
        detail = (
            f"The answers are {len(said)} characters with their questions: a message is at most {MESSAGE_MAX_CHARS}"
        )
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail)
    return said


def refuse_blank(text: str, files: Sequence[str]) -> None:
    """Refuse (422) a message with neither words nor files."""
    if not text.strip() and not files:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The message is blank")


def said_in(message: TaskMessage) -> str:
    """Return a message as a new session's agent reads it in the conversation: with what it asked or had attached."""
    said = asked_text(message.body, [ChatQuestion.model_validate(each) for each in message.questions])
    files = [ChatFile.model_validate(each) for each in message.files]
    if message.author_type != AuthorType.PERSON or not files:
        return said
    return f"{said}\n\n(Attached, and not in this workspace: {file_names(files)})".strip()

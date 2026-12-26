"""
What the agent asks in a chat, as data (`docs/spec/planning-sessions.md`, What the agent asks), and the person's answers.

A turn's answer holds its `questions` (`fact.sdk.interactive_turns.turn_schema`); the message that answers them holds one
`QuestionAnswer` each, stored with it, and its text (`answers_text`) is what the agent reads: each question with its
answer beside it. The page shows both from the data, never from the text.

A run's question at a gate (`fact.sdk.needs`) offers the same options, listed numbered (`numbered_options`).
"""

from collections.abc import Sequence
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

OPTIONS_MAX = 4  # a question has two to four options, or none
QUESTIONS_MAX = 20  # that a turn asks, and that one message answers


class ChatQuestionOption(BaseModel):
    """One answer the person may pick, by its label."""

    model_config = ConfigDict(frozen=True)

    label: str = Field(min_length=1, description="The answer in a few words, plain text.")
    meaning: str = Field(description="One line, plain text: what picking it means.")
    recommended: bool = Field(
        default=False,
        description="True on the option you recommend, for a decision; never when you ask for a fact.",
    )


class ChatQuestion(BaseModel):
    """A question of the agent's: with options to pick from, or open."""

    model_config = ConfigDict(frozen=True)

    text: str = Field(min_length=1, description="The question, one or two plain text sentences, without a number.")
    options: list[ChatQuestionOption] = Field(
        default_factory=list,
        max_length=OPTIONS_MAX,
        description="2 to 4 options, each with its own label; none for an open question.",
    )
    several: bool = Field(default=False, description="True when the person may pick several of the options.")

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        labels = [option.label for option in self.options]
        if len(labels) == 1:
            msg = "a question has 2 to 4 options, or none when it is open: this one has 1"
        elif len(set(labels)) < len(labels):
            msg = "two options of a question have the same label"
        elif self.several and not labels:
            msg = "`several` is for a question with options: this one has none"
        elif not self.several and sum(option.recommended for option in self.options) > 1:
            msg = "a question that takes one option recommends one at most"
        else:
            return self
        raise ValueError(msg)


def question_options(text: str, options: object) -> list[ChatQuestionOption]:
    """Return the options given with a question that takes one of them; none when they are not valid ones."""
    try:
        return ChatQuestion.model_validate({"text": text, "options": options}).options
    except ValidationError:
        return []


def option_text(option: ChatQuestionOption) -> str:
    """Return an option as an answer says it, on one line: its label, then what it means."""
    return " ".join(": ".join(filter(None, [option.label.strip(), option.meaning.strip()])).split())


def numbered_options(options: Sequence[ChatQuestionOption]) -> str:
    """Return the options as a numbered list, plain text and markdown alike, the recommended one marked."""
    marked = [
        option_text(
            each.model_copy(update={"label": f"{each.label.strip()} (recommended)"} if each.recommended else {})
        )
        for each in options
    ]
    return "\n".join(f"{number}. {line}" for number, line in enumerate(marked, 1))


def named_option(options: Sequence[ChatQuestionOption], said: str) -> ChatQuestionOption | None:
    """Return the option an answer names and says nothing beside: by its label, else by its number (`2`, `2.`)."""
    said = said.strip()
    if by_label := next((each for each in options if each.label.strip().lower() == said.lower()), None):
        return by_label
    numbers = {str(number): each for number, each in enumerate(options, 1)}
    return numbers.get(said.removesuffix("."))


class QuestionAnswer(BaseModel):
    """The person's answer to one question: the options they picked, their own words, both, or neither (skipped)."""

    model_config = ConfigDict(frozen=True)

    question: str = Field(min_length=1)  # its text
    chosen: list[str] = Field(default_factory=list, max_length=OPTIONS_MAX)  # the labels picked
    words: str = ""  # in their own words


NOT_ANSWERED = "(not answered)"


def answers_text(answers: Sequence[QuestionAnswer]) -> str:
    """Return the answers as the message the agent reads: each question, then its answer, or that it has none."""
    return "\n\n".join(f"Question: {each.question}\nAnswer: {_answer(each)}" for each in answers)


def _answer(answer: QuestionAnswer) -> str:
    return "\n".join(filter(None, ["; ".join(answer.chosen), answer.words.strip()])) or NOT_ANSWERED


def asked_text(body: str, questions: Sequence[ChatQuestion]) -> str:
    """Return a turn's reply followed by what it asked, for an agent that reads the conversation in a new session."""
    if not questions:
        return body
    lines = [_question(each) for each in questions]
    return "\n".join([body, "", "It asked:", *lines])


def _question(question: ChatQuestion) -> str:
    options = [f"{each.label}{' (recommended)' if each.recommended else ''}" for each in question.options]
    return f"- {question.text}{f' Options: {"; ".join(options)}.' if options else ''}"

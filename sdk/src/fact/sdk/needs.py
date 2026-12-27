"""
What a blocked session needs from a person, in words: read from its answer, asked, and told back to it once answered.

`need_of` reads the need from the session's structured answer, `need_details` and `gate_comment` ask it (in fact and on
the issue), `answer_context` gives it to the `answer` session, and `resume_context` resumes the blocked session.
A question may come with options (`fact.core.chat_questions.ChatQuestionOption`, as a chat's): they are listed numbered
wherever it is asked, and an answer that only names one, by its number or its label, becomes the option's label and
line (`answer_in_full`).

Plain functions of data only; `fact.sdk.asking` opens the gate and waits.
"""

from pydantic import BaseModel, ConfigDict, Field
from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.chat_questions import (
        ChatQuestionOption,
        named_option,
        numbered_options,
        option_text,
        question_options,
    )
    from fact.core.enums import HumanNeed, StepOutcome
    from fact.core.gate_details import GateDetails
    from fact.core.gates import GateAnswer
    from fact.core.payload_text import cut_text, limit_text
    from fact.core.review_inputs import Comment
    from fact.core.types import SUMMARY_MAX_BYTES, StepResult
    from fact.sdk.converse import comments_text
    from fact.sdk.failures import CONTEXT_MAX_BYTES

SUPERSEDED = "superseded"  # the output marking a session not resumed: the branch moved under its question


class Answered(BaseModel):
    """How a person answered a question: the gate's answer (its note: the instructions) and the thread it read."""

    model_config = ConfigDict(frozen=True)

    answer: GateAnswer
    thread: list[Comment] = Field(default_factory=list)


class Need(BaseModel):
    """What a blocked session asks a person: an action to take (its steps) or an instruction (its question)."""

    model_config = ConfigDict(frozen=True)

    human_need: HumanNeed
    text: str  # the steps to take (`action`), or the question (`instruction`)
    options: list[ChatQuestionOption] = Field(default_factory=list)  # the answers a question offers; none when open

    @property
    def asked(self) -> str:
        """What is asked, whole: the steps, or the question with its options numbered under it."""
        return f"{self.text}\n\n{numbered_options(self.options)}" if self.options else self.text


def _text(result: StepResult, field: str) -> str | None:
    value = result.outputs.get(field)
    return value.strip() if isinstance(value, str) and value.strip() else None


def need_of(result: StepResult) -> Need | None:
    """
    Return what a `blocked` agent answer needs from a person, or None when it asks nothing.

    `human_need: action` with its `action` steps is an action; else its `question` is an instruction, and without one
    its `blocker` (what stopped it and what would unblock it) is asked as it stands: a blocked session always needs a
    person, so it gets the one gate that reaches them, never a dead end. An instruction takes the answer's `options`.
    """
    if result.outcome != StepOutcome.NEEDS_HUMAN:
        return None
    if result.outputs.get("human_need") == HumanNeed.ACTION and (action := _text(result, "action")):
        return Need(human_need=HumanNeed.ACTION, text=action)
    if question := _text(result, "question"):
        return _instruction(question, result.outputs.get("options"))
    if blocker := _text(result, "blocker"):
        question = f"I am blocked and cannot go on: {blocker}\n\nHow should I proceed?"
        return _instruction(question, result.outputs.get("options"))
    return None


def _instruction(question: str, given: object) -> Need:
    """Return the question with its options; ones the card cannot show (a single one, two alike) go in its text."""
    options = question_options(question, given)
    if not options and isinstance(given, list):
        listed = [f"- {each.get('label')}: {each.get('meaning')}" for each in given if isinstance(each, dict)]
        question = "\n\n".join(filter(None, [question, "\n".join(listed)]))
    return Need(human_need=HumanNeed.INSTRUCTION, text=question, options=options)


def answer_in_full(need: Need, answer: GateAnswer) -> GateAnswer:
    """Return the answer with its note written out when it only names an option: the option's label and its line."""
    option = named_option(need.options, answer.note)
    return answer.model_copy(update={"note": option_text(option)}) if option else answer


def resume_context(need: Need, answered: Answered) -> str:
    """Build the context of the session resumed once a person answered: did what it asked, or answered its question."""
    if need.human_need == HumanNeed.ACTION:
        instructions = answered.answer.note or "No instructions."
        parts = [
            f"## A person did what you asked\n\nYou asked them to:\n\n{_quote(need.text)}",
            "They answered that it is done. Check what you can of it, then carry on with the task.",
            f"### Their instructions\n\n{instructions}",
        ]
    else:
        instructions = answered.answer.note or "No instructions: carry on with what you know now."
        parts = [
            f"## A person answered your question\n\nYou asked:\n\n{_quote(need.asked)}",
            f"### Instructions\n\n{instructions}",
        ]
    if answered.thread:
        parts.append(f"### The thread\n\n{comments_text(answered.thread)}")
    return cut_text("\n\n".join(parts), CONTEXT_MAX_BYTES)


def stopped_by(result: StepResult, need: Need, answered: Answered) -> StepResult:
    """Return the blocked step, once a person stopped the run instead of answering what it needed."""
    note = f": {answered.answer.note}" if answered.answer.note else ""
    summary = limit_text(f"{_asked(need)}; a person stopped the run{note}", SUMMARY_MAX_BYTES)
    return result.model_copy(update={"outcome": StepOutcome.NEEDS_HUMAN, "summary": summary})


def superseded(need: Need) -> StepResult:
    """
    Return the result of a session not resumed: a person answered its question, but the branch moved meanwhile.

    The run's fresh workspace merged the base before the resume, so what the session asked about (a CI result on the
    old head) is stale: the caller reads the branch and CI again instead. It passed, as nothing failed, and says why.
    """
    summary = limit_text(f"{_asked(need)}; answered, but the branch took the base meanwhile", SUMMARY_MAX_BYTES)
    return StepResult(outcome=StepOutcome.PASSED, summary=summary, outputs={SUPERSEDED: True})


def is_superseded(result: StepResult) -> bool:
    """Whether `result` is a session not resumed because the branch moved under it (`superseded`)."""
    return result.outputs.get(SUPERSEDED) is True


def _asked(need: Need) -> str:
    return f"asked a person to {need.text!r}" if need.human_need == HumanNeed.ACTION else f"asked {need.text!r}"


def _quote(text: str) -> str:
    return "\n".join(f"> {line}" for line in text.splitlines())


def need_details(stage_id: str, need: Need) -> GateDetails:
    """Return the gate's details: `human_need`, with the `action` steps or the `question` and its `options`."""
    if need.human_need == HumanNeed.ACTION:
        summary = f"{stage_id} needs you to act: {need.text}"
        return GateDetails(summary=summary, human_need=need.human_need, action=need.text, stage=stage_id)
    summary = f"{stage_id} asks: {need.text}"
    details = GateDetails(summary=summary, human_need=need.human_need, question=need.text, stage=stage_id)
    if need.options:
        details.options = need.options
    return details


def gate_comment(stage_id: str, need: Need, slug: str | None) -> str:
    """Return what fact asks on the issue (do this, then Done; or answer this question) and where to answer."""
    if need.human_need == HumanNeed.ACTION:
        how = (
            f"Once it is done, say so by mentioning @{slug} in a comment here, with any instructions, or choose"
            if slug
            else "Once it is done, choose"
        )
        return (
            f"the {stage_id} session needs a person to do this:\n\n{_quote(need.text)}\n\n{how} **Done** in fact's"
            " inbox (or **Stop** to end the run)."
        )
    by = f"with an option's number (`@{slug} 2`) or in your own words, " if need.options else ""
    how = f"Answer {by}by mentioning @{slug} in a comment here, or **Answer**" if slug else "**Answer**"
    return f"the {stage_id} session asks:\n\n{_quote(need.asked)}\n\n{how} it in fact's inbox (or **Stop** the run)."


def answer_context(need: Need) -> str:
    """Return the `answer` session's context: what the blocked session asked on the issue."""
    if need.human_need == HumanNeed.ACTION:
        return (
            "## The action\n\nA session of this run was blocked on work only a person can do, and asked on the issue"
            f" (`human_need: action`) for these steps to be done:\n\n{_quote(need.text)}\n\nThe comments answer it"
            " when they say it is done (`continue`, with any instructions they gave)."
        )
    number = "\n\nA comment that gives only a number picks the option of that number." if need.options else ""
    return (
        "## The question\n\nA session of this run was blocked and asked on the issue (`human_need: instruction`):"
        f"\n\n{_quote(need.asked)}{number}"
    )

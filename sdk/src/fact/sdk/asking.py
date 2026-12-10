"""
Asking on the task, a component of the run: a blocked agent's question goes to a person, whose answer resumes it.

An agent session that answers `blocked` with a `question` (or, without one, a `blocker`, asked as it stands) opens a `needs_human` gate: the question is posted on the
issue (`gate_opened`, which adds `fact:needs-human`), saying to answer by mentioning the App (`@<slug>`). While the
gate is open, `wait_for_answer` polls the issue (every 60 s, heartbeating, and at once when a `github_event` on the
issue wakes it, `fact.sdk.wakes`) for maintainers' comments mentioning the App
since the question; each time new ones arrive, an `answer` session (`converse`, prompt `answer`) reads the question and
every such comment since and decides: `continue` answers the gate (approve, `fact:needs-human` removed) and the blocked
session is resumed with its `instructions` and the thread; `ask` posts its `reply` and waits again; `stop` answers the
gate (reject), and the step stays `needs_human`. Approving or rejecting it in fact's inbox answers the gate too, and wins: the wait is
canceled and no `answer` session starts after it; its note is the instructions. An internal task (no issue), or an issue
fact cannot watch (no App, a permanent GitHub error, the wait's 30 days spent), waits on `answer_gate` only.

`AskSteps` uses the run's `input`, `conversations.converse`, `human` (its gates) and `activity`; `AgentSteps.session`
calls `ask_person`.
"""

import asyncio
import contextlib
import re

from pydantic import BaseModel, ConfigDict, Field
from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import (
        APP_SLUG,
        WAIT_FOR_ANSWER,
        AppSlugInput,
        Comment,
        WaitForAnswerInput,
    )
    from fact.core.enums import StepOutcome
    from fact.core.gates import NOTE_MAX_CHARS, GateAnswer, GateDecision, OpenGate, wake_target
    from fact.core.types import SUMMARY_MAX_BYTES, StepResult, cut_text, limit_text
    from fact.sdk.component import Component
    from fact.sdk.converse import comments_text
    from fact.sdk.failures import CONTEXT_MAX_BYTES

QUESTION_STAGE = "needs_human"  # the stage of the gate a question opens
ANSWER_STAGE = "answer"
ANSWER_DECISIONS = ("continue", "ask", "stop")
SUPERSEDED = "superseded"  # the output marking a session not resumed: the branch moved under its question
_ISSUE_KEY = re.compile(r"gh:([^/#\s]+/[^/#\s]+)#(\d+)")


class Answered(BaseModel):
    """How a person answered a question: the gate's answer (its note: the instructions) and the thread it read."""

    model_config = ConfigDict(frozen=True)

    answer: GateAnswer
    thread: list[Comment] = Field(default_factory=list)


def question_of(result: StepResult) -> str | None:
    """
    Return what a `blocked` agent answer asks a person, or None when it asks nothing.

    Its `question`; without one, its `blocker` (what stopped it and what would unblock it) is asked as it stands: a
    blocked session always needs a person, so it gets the one gate that reaches them, never a dead end.
    """
    if result.outcome != StepOutcome.NEEDS_HUMAN:
        return None
    question = result.outputs.get("question")
    if isinstance(question, str) and question.strip():
        return question.strip()
    blocker = result.outputs.get("blocker")
    if isinstance(blocker, str) and blocker.strip():
        return f"I am blocked and cannot go on: {blocker.strip()}\n\nHow should I proceed?"
    return None


def resume_context(question: str, answered: Answered) -> str:
    """Build the context of the session resumed once a person answered its question."""
    instructions = answered.answer.note or "No instructions: carry on with what you know now."
    parts = [
        f"## A person answered your question\n\nYou asked:\n\n{_quote(question)}",
        f"### Instructions\n\n{instructions}",
    ]
    if answered.thread:
        parts.append(f"### The thread\n\n{comments_text(answered.thread)}")
    return cut_text("\n\n".join(parts), CONTEXT_MAX_BYTES)


def stopped_by(result: StepResult, question: str, answered: Answered) -> StepResult:
    """Return the blocked step, once a person stopped the run instead of answering its question."""
    note = f": {answered.answer.note}" if answered.answer.note else ""
    summary = limit_text(f"asked {question!r}; a person stopped the run{note}", SUMMARY_MAX_BYTES)
    return result.model_copy(update={"outcome": StepOutcome.NEEDS_HUMAN, "summary": summary})


def superseded(question: str) -> StepResult:
    """
    Return the result of a session not resumed: a person answered its question, but the branch moved meanwhile.

    The run's fresh workspace merged the base before the resume, so what the session asked about (a CI result on the
    old head) is stale: the caller reads the branch and CI again instead. It passed, as nothing failed, and says why.
    """
    summary = limit_text(f"asked {question!r}; answered, but the branch took the base meanwhile", SUMMARY_MAX_BYTES)
    return StepResult(outcome=StepOutcome.PASSED, summary=summary, outputs={SUPERSEDED: True})


def is_superseded(result: StepResult) -> bool:
    """Whether `result` is a session not resumed because the branch moved under it (`superseded`)."""
    return result.outputs.get(SUPERSEDED) is True


def _quote(text: str) -> str:
    return "\n".join(f"> {line}" for line in text.splitlines())


def _issue(key: str) -> tuple[str, int] | None:
    if m := _ISSUE_KEY.fullmatch(key):
        return m.group(1), int(m.group(2))
    return None


class AskSteps(Component):
    async def ask_person(self, stage_id: str, question: str, session: str | None = None) -> Answered:
        """
        Ask `question` on the task (stage `stage_id` asked it, in `session`) and wait for the answer.

        The wait is long: the run gives its slot back and tears its workspace down, `session`'s file saved to put back
        in the next one (`fact.sdk.long_waits`); each `answer` session prepares a workspace again, as any work does.
        """
        issue = _issue(self.run.input.task.key)
        slug = await self._app_slug() if issue else None
        how = f"Answer by mentioning @{slug} in a comment here, or approve or reject" if slug else "Approve or reject"
        need = f"the {stage_id} session asks:\n\n{_quote(question)}\n\n{how} it in fact's inbox."
        details = {"summary": f"{stage_id} asks: {question}", "question": question, "stage": stage_id}
        gate, step_id = await self.run.human.open_gate(QUESTION_STAGE, details, need)
        thread: list[Comment] = []
        if issue and slug:
            thread = await self._watch_issue(gate, (stage_id, session), issue, question)
        if not self.run.human.gate_answered(gate.gate_id):  # an `answer` session's workspace serves the resume
            await self.run.long_waits.enter(stage_id, session)  # the resumed session asks for a slot and a workspace
        await workflow.wait_condition(lambda: self.run.human.gate_answered(gate.gate_id))
        return Answered(answer=await self.run.human.close_gate(gate, step_id), thread=thread)

    async def _watch_issue(
        self, gate: OpenGate, asker: tuple[str, str | None], issue: tuple[str, int], question: str
    ) -> list[Comment]:
        """Run an `answer` session on each new mentioning comment until the gate is answered; return the thread."""
        repo, number = issue
        handled: list[int] = []
        thread: list[Comment] = []
        context = f"## The question\n\nA session of this run was blocked and asked on the issue:\n\n{_quote(question)}"
        while not self.run.human.gate_answered(gate.gate_id):
            await self.run.long_waits.enter(*asker)  # the `answer` session below asks for a slot and a workspace again
            spec = WaitForAnswerInput(
                run_id=self.run.input.run_id,
                repo=repo,
                number=number,
                since=gate.opened_at,
                handled=handled,
            )
            new = await self._wait_or_answered(gate.gate_id, spec)
            if new is None:  # answered through `answer_gate`, or the issue cannot be watched
                return thread
            handled = [*handled, *(c.id for c in new)]
            conversation = await self.run.conversations.converse(
                ANSWER_STAGE,
                "answer",
                repo=repo,
                number=number,
                decisions=ANSWER_DECISIONS,
                pull_request=False,
                since=gate.opened_at,
                mentioning_app=True,
                context=context,
            )
            thread = conversation.comments or thread
            handled = list(dict.fromkeys([*handled, *(c.id for c in conversation.comments)]))
            if conversation.answer is not None and conversation.decision != "ask":
                decision = GateDecision.APPROVE if conversation.decision == "continue" else GateDecision.REJECT
                note = cut_text(conversation.answer.instructions, NOTE_MAX_CHARS)
                self.run.human.answer_own_gate(GateAnswer(gate_id=gate.gate_id, decision=decision, note=note))
        return thread

    async def _wait_or_answered(self, gate_id: str, spec: WaitForAnswerInput) -> list[Comment] | None:
        """Wait for new mentioning comments, or for the gate's answer, which wins: then None (the wait canceled)."""
        target = [wake_target(spec.repo, spec.number)]  # a comment on the issue wakes the poll (`fact.sdk.wakes`)
        comments = asyncio.ensure_future(
            self.run.wakes.race(target, lambda: self.run.activity(WAIT_FOR_ANSWER, spec, list[Comment]))
        )
        answered = asyncio.ensure_future(workflow.wait_condition(lambda: self.run.human.gate_answered(gate_id)))
        try:
            await asyncio.wait([comments, answered], return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in (comments, answered):
                task.cancel()
        if self.run.human.gate_answered(gate_id):
            with contextlib.suppress(asyncio.CancelledError, ActivityError):
                await comments
            return None
        try:
            return comments.result()
        except ActivityError as exc:  # no App, a permanent GitHub error, or 30 days: only the inbox answers now
            workflow.logger.warning("watching the issue failed, waiting on the gate only: %s", exc.cause or exc)
            return None

    async def _app_slug(self) -> str | None:
        """Return the App's slug, to mention; None when it cannot be read (then only the inbox answers)."""
        try:
            return await self.run.activity(APP_SLUG, AppSlugInput(run_id=self.run.input.run_id), str)
        except ActivityError as exc:
            workflow.logger.warning("reading the App's slug failed: %s", exc.cause or exc)
            return None

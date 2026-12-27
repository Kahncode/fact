"""
Asking on the task, a component of the run: what a blocked agent needs goes to a person, whose answer resumes it.

An agent session that answers `blocked` says what it needs from a person (`human_need`, `fact.core.enums.HumanNeed`):
`action` with the steps only a person can take (`action`), or `instruction` with a `question` (without either, its
`blocker`, asked as it stands). Either opens a `needs_human` gate whose details carry `human_need`: what fact asks is
posted on the issue (`gate_opened`, which adds `fact:needs-human`): do this, then answer; or answer this question,
saying to answer by mentioning the App (`@<slug>`). What it asks and what the session is then told are written in
`fact.sdk.needs`. An action gate's answer (Done) means the person did it: the session
is resumed told so, with their instructions, to check what it can and carry on. While the
gate is open, `wait_for_answer` polls the issue (every 60 s, heartbeating, and at once when a `github_event` on the
issue wakes it, `fact.sdk.wakes`) for maintainers' comments mentioning the App
since the question; each time new ones arrive, an `answer` session (`converse`, prompt `answer`) reads the question and
every such comment since and decides (for an action, whether the person says it is done): `continue` answers the gate (approve, `fact:needs-human` removed) and the blocked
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

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import APP_SLUG, WAIT_FOR_ANSWER
    from fact.core.gates import NOTE_MAX_CHARS, GateAnswer, GateDecision, OpenGate, wake_target
    from fact.core.payload_text import cut_text
    from fact.core.review_inputs import AppSlugInput, Comment, WaitForAnswerInput
    from fact.sdk.component import Component
    from fact.sdk.needs import Answered, Need, answer_context, answer_in_full, gate_comment, gate_details

QUESTION_STAGE = "needs_human"  # the stage of the gate a question opens
ANSWER_STAGE = "answer"
ANSWER_DECISIONS = ("continue", "ask", "stop")
_ISSUE_KEY = re.compile(r"gh:([^/#\s]+/[^/#\s]+)#(\d+)")


def _issue(key: str) -> tuple[str, int] | None:
    if m := _ISSUE_KEY.fullmatch(key):
        return m.group(1), int(m.group(2))
    return None


class AskSteps(Component):
    async def ask_person(self, stage_id: str, need: Need, session: str | None = None) -> Answered:
        """
        Ask a person on the task for `need` (stage `stage_id` needs it, in `session`) and wait for the answer.

        The gate's details carry `human_need`, the `action` steps or the `question`. The issue comment says what fact
        asks: do this, then answer (Done); or answer this question.

        The wait is long: the run gives its slot back and tears its workspace down, `session`'s file saved to put back
        in the next one (`fact.sdk.long_waits`); each `answer` session prepares a workspace again, as any work does.
        """
        if self.run.input.dry:  # asks no one, on the task or in fact (`fact.sdk.dry_runs`)
            raise self.run.dry_runs.refuse_person(stage_id, gate_details(stage_id, need))
        issue = _issue(self.run.input.task.key)
        slug = await self._app_slug() if issue else None
        gate, step_id = await self.run.human.open_gate(
            QUESTION_STAGE, gate_details(stage_id, need), gate_comment(stage_id, need, slug)
        )
        thread: list[Comment] = []
        if issue and slug:
            thread = await self._watch_issue(gate, (stage_id, session), issue, need)
        if not self.run.human.gate_answered(gate.gate_id):  # an `answer` session's workspace serves the resume
            await self.run.long_waits.enter(stage_id, session)  # the resumed session asks for a slot and a workspace
        await workflow.wait_condition(lambda: self.run.human.gate_answered(gate.gate_id))
        answer = await self.run.human.close_gate(gate, step_id)
        return Answered(answer=answer_in_full(need, answer), thread=thread)

    async def _watch_issue(
        self, gate: OpenGate, asker: tuple[str, str | None], issue: tuple[str, int], need: Need
    ) -> list[Comment]:
        """Run an `answer` session on each new mentioning comment until the gate is answered; return the thread."""
        repo, number = issue
        handled: list[int] = []
        thread: list[Comment] = []
        context = answer_context(need)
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

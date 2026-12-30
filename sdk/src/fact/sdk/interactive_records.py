"""
An `Interactive` step's state on the run, and what it records: the conversation's messages, the proposal, the timings.

The base of `InteractiveSteps` (`fact.sdk.interactive`): the session the run is in, the person's actions not taken
yet, the running turn's clock (`fact.sdk.turn_clock`), fed by the run's activities, and the background save of the
last turn (`fact.sdk.interactive_saves`). Every message is recorded through `record_message`, best effort.
"""

import asyncio
from collections.abc import Sequence
from datetime import datetime
from typing import TYPE_CHECKING

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import (
        AGENT_STEP,
        PREPARE_WORKSPACE,
        RECORD_MESSAGE,
        RECORD_STEP_OUTCOME,
        RESTORE_SESSION,
        SHELL_STEP,
    )
    from fact.core.chat_files import ChatFile
    from fact.core.chat_questions import ChatQuestion, QuestionAnswer
    from fact.core.conversation import AuthorType, MessageSource, RecordMessageInput
    from fact.core.gates import SessionAction, SessionPhase, SessionState
    from fact.core.step_inputs import StepOutcomeInput
    from fact.core.turn_timings import TIMINGS_KEY, TurnTimings
    from fact.core.types import StepResult
    from fact.sdk import interactive_turns as turns
    from fact.sdk.component import Component
    from fact.sdk.interactive_session import Session
    from fact.sdk.turn_clock import TurnClock

if TYPE_CHECKING:
    from fact.sdk.run import Run

# what a turn waits on while the run runs these activities (`Run.activity`); the agent step's heartbeat says the rest
_PHASES = {
    PREPARE_WORKSPACE: SessionPhase.PREPARING_WORKSPACE,
    SHELL_STEP: SessionPhase.PREPARING_WORKSPACE,  # the fresh workspace's setup
    RESTORE_SESSION: SessionPhase.RESTORING_SESSION,
    AGENT_STEP: SessionPhase.STARTING_AGENT,
}
_AFTER_AGENT = {SessionPhase.ANSWERING, SessionPhase.CHECKPOINTING}  # the turn has its reply: no activity goes back


class InteractiveRecords(Component):
    """The interactive step the run is in, its pending actions, its running turn's clock, and its records."""

    def __init__(self, run: Run) -> None:
        super().__init__(run)
        self._session: Session | None = None
        self._actions: list[SessionAction] = []
        self._ahead: list[SessionAction] | None = []  # a chat's messages before its step opened; None once it did
        self._messages = 0  # recorded in this run: each message's key
        self._clock: TurnClock | None = None  # the running turn's, from the person's message
        self._saving: asyncio.Task[None] | None = None  # the last turn's checkpoint and check, after its reply

    def note_phase(self, phase: SessionPhase) -> None:
        """Say where the running turn is (`SessionStatus.phase`): nothing when no turn runs."""
        session = self._session
        if session is not None and session.state == SessionState.THINKING:
            session.phase = phase

    def note_activity(self, name: str) -> None:
        """Take the phase activity `name` puts a running turn in (`Run.activity`, once it holds its slot)."""
        session = self._session
        if self._clock is not None:
            self._clock.calls(name)
        if (phase := _PHASES.get(name)) is not None and session is not None and session.phase not in _AFTER_AGENT:
            self.note_phase(phase)

    def note_ran(self, name: str, since: datetime) -> None:
        """Count activity `name`, run from `since` until now, in the running turn's timings (`Run.activity`)."""
        if self._clock is not None:
            self._clock.ran(name, since)

    def note_slot_wait(self, since: datetime) -> None:
        """Count the wait for a slot, from `since` until now, in the running turn's timings (`SlotSteps.acquire`)."""
        if self._clock is not None:
            self._clock.waited_for_slot(since)

    def note_container_start(self, ms: int | None) -> None:
        """Count the prepared workspace's container start in the running turn's timings."""
        if self._clock is not None:
            self._clock.container_started(ms)

    async def _store_proposal(self, session: Session) -> None:
        """Record a planning session's current output as the run's `proposal` output (unchanged, nothing is sent)."""
        if session.commit is not None and session.output is not None:
            await self.run.lifecycle.record_output(turns.proposal_output(session.output))

    async def _record_timings(self, clock: TurnClock, result: StepResult) -> None:
        """Record the turn's timings on its agent step (`outputs.timings`), with the agent step's own part."""
        step_id, agent = result.step_id, result.outputs.get(TIMINGS_KEY)
        if step_id is None or not isinstance(agent, dict):  # no step row, or the harness never answered
            return
        run = self.run
        timings = clock.timings(TurnTimings.model_validate(agent))
        recorded = {k: v for k, v in result.outputs.items() if k != TIMINGS_KEY}
        spec = StepOutcomeInput(
            run_id=run.input.run_id, step_id=step_id, outputs=recorded, timings=timings, project=run.input.project
        )
        await run.record(RECORD_STEP_OUTCOME, spec)
        last = run.last_step
        if last is not None and last.step_id == step_id:  # a later patch (an Apply's tasks) keeps them
            outputs = {**last.outputs, TIMINGS_KEY: timings.model_dump(mode="json", exclude_none=True)}
            run.last_step = last.model_copy(update={"outputs": outputs})

    async def _message(  # noqa: PLR0913 - the message's parts
        self,
        session: Session,
        author_type: AuthorType,
        author: str,
        body: str,
        source: MessageSource = MessageSource.SESSION,
        *,
        questions: Sequence[ChatQuestion] = (),
        answers: Sequence[QuestionAnswer] = (),
        files: Sequence[ChatFile] = (),
    ) -> None:
        await self._record_soon(
            session, author_type, author, body, source, questions=questions, answers=answers, files=files
        )

    def _record_soon(  # noqa: PLR0913 - the message's parts
        self,
        session: Session,
        author_type: AuthorType,
        author: str,
        body: str,
        source: MessageSource = MessageSource.SESSION,
        *,
        questions: Sequence[ChatQuestion] = (),
        answers: Sequence[QuestionAnswer] = (),
        files: Sequence[ChatFile] = (),
    ) -> asyncio.Task[None]:
        """
        Start recording a message now, at its time and key, and return its task: the caller goes on meanwhile.

        A person's message is recorded while its turn starts: nothing in the turn needs it recorded first, and the
        conversation reads by time, which is taken here.
        """
        self._messages += 1
        if author_type == AuthorType.PERSON:
            session.attached.add(self.run.input.run_id, files)
        message = RecordMessageInput(
            run_id=self.run.input.run_id,
            key=f"m{self._messages}",
            author_type=author_type,
            author=author,
            body=body,
            source=source,
            stage_id=session.step.id,
            questions=list(questions),
            answers=list(answers),
            files=list(files),
            at=workflow.now(),
        )
        return asyncio.create_task(self.run.record(RECORD_MESSAGE, message))

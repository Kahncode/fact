"""
A person's instructions to a running run, the steering part of `HumanSteps` (`fact.sdk.human`).

Steering (Add instruction, `docs/decisions/2026-12/10-1800-steering-reaches-the-running-session.md`): each instruction
is queued in workflow state with its author and time. While an agent step whose harness declares `steer` runs
(`while_running`), each queued one is handed to that session through `deliver_steering`, which returns once the
session took it; the step's end settles what was handed but not confirmed from the attempt's events file
(`steering_delivered`), so a worker restart neither loses nor repeats one. What no running session took goes at the end
of the next session's context (`with_steering`). Either way it is recorded once in the task's conversation (source
`steering`) and shows as delivered in the `status` query.
"""

import asyncio
from collections.abc import Awaitable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import (
        DELIVER_STEERING,
        RECORD_MESSAGE,
        STEERING_DELIVERED,
        AgentStepInput,
        DeliverSteeringInput,
        RecordMessageInput,
        SteeringDeliveredInput,
    )
    from fact.core.conversation import (
        AUTHOR_MAX_CHARS,
        AuthorType,
        InstructionDelivery,
        InstructionSource,
        MessageSource,
        StepInstruction,
    )
    from fact.core.gates import (
        STEER_MAX_CHARS,
        SteeringDelivery,
        SteeringInstruction,
        SteeringState,
        SteeringStatus,
    )
    from fact.core.types import StepResult, WorkspaceHandle
    from fact.sdk.component import Component

if TYPE_CHECKING:
    from fact.sdk.run import Run

STEERING_HEADING = "## Additional instructions"
UNKNOWN_AUTHOR = "unknown"  # the conversation's author of an instruction an older API sent without one


def steering_context(context: str, instructions: Sequence[StepInstruction]) -> str:
    """Append instructions given with Add instruction to a session's context, whole and oldest first."""
    if not instructions:
        return context
    extra = "\n\n".join(each.text for each in instructions)
    return f"{context}\n\n{STEERING_HEADING}\n\n{extra}".lstrip()


def steering_message(text: str) -> str:
    """Return the user message a running session gets for an instruction: under the same heading as in a context."""
    return f"{STEERING_HEADING}\n\n{text}"


@dataclass
class _Instruction:
    """An instruction a person sent the run, and where it is."""

    id: str
    text: str
    author: str
    at: datetime
    state: SteeringState = SteeringState.QUEUED
    delivery: SteeringDelivery | None = None
    stage_id: str | None = None
    attempt: int | None = None  # of the step whose session has it, once delivered
    delivered_at: datetime | None = None
    handed: tuple[str, int] | None = None  # handed to this running session (stage, attempt), not yet confirmed
    recorded: bool = False  # in the task's conversation

    def status(self) -> SteeringStatus:
        return SteeringStatus(
            id=self.id,
            text=self.text,
            author=self.author,
            at=self.at,
            state=self.state,
            delivery=self.delivery,
            stage_id=self.stage_id,
            attempt=self.attempt,
            delivered_at=self.delivered_at,
        )

    def received(self) -> StepInstruction:
        """Return it as the step whose session got it records it (`steps.instructions`)."""
        delivery = (
            InstructionDelivery.RUNNING_SESSION
            if self.delivery == SteeringDelivery.RUNNING_SESSION
            else InstructionDelivery.CONTEXT
        )
        return StepInstruction(
            author=self.author or UNKNOWN_AUTHOR,
            at=self.at,
            source=InstructionSource.ADD_INSTRUCTION,
            delivery=delivery,
            text=self.text,
        )


@dataclass
class _Running:
    """An agent step's session that takes instructions while it runs (`HumanSteps.while_running`)."""

    handle: WorkspaceHandle
    stage_id: str
    attempt: int
    max_duration: timedelta | None
    deliveries: list[asyncio.Future[None]] = field(default_factory=list)

    @property
    def key(self) -> tuple[str, int]:
        return self.stage_id, self.attempt


class SteeringSteps(Component):
    """The instructions a person sent the run: queued, handed to a running session or the next one, recorded."""

    def __init__(self, run: Run) -> None:
        super().__init__(run)
        self._steering: list[_Instruction] = []  # every instruction sent, in order

    def steer(self, instruction: SteeringInstruction | str) -> None:
        """
        Queue a person's instruction: the running agent session takes it (`while_running`), else the next one.

        The API refuses a text over `STEER_MAX_CHARS`; one that reaches the workflow some other way is dropped with a
        warning, never queued in part. A signal handler must not raise into the workflow task.
        """
        if isinstance(instruction, str):
            instruction = SteeringInstruction(text=instruction)
        text = instruction.text.strip()
        if not text:
            return
        if len(text) > STEER_MAX_CHARS:
            run = workflow.info().workflow_id if workflow.in_workflow() else "?"
            workflow.logger.warning(
                "run %s: dropped an instruction of %d characters, over the %d allowed", run, len(text), STEER_MAX_CHARS
            )
            return
        at = instruction.at or workflow.now()
        author = instruction.author.strip()[:AUTHOR_MAX_CHARS]
        self._steering.append(_Instruction(id=f"i{len(self._steering) + 1}", text=text, author=author, at=at))

    def _queued(self) -> list[_Instruction]:
        """Return the instructions no session has and none is being handed, oldest first."""
        return [i for i in self._steering if i.state == SteeringState.QUEUED and i.handed is None]

    async def with_steering(self, context: str, stage_id: str, attempt: int | None = None) -> str:
        """
        Append every queued instruction, whole and oldest first, to the context of stage `stage_id`'s next session.

        Each is then delivered (`next_session`) and recorded in the task's conversation.
        """
        return steering_context(context, await self.take_steering(stage_id, attempt))

    async def take_steering(self, stage_id: str, attempt: int | None = None) -> list[StepInstruction]:
        """
        Deliver every queued instruction to the next session of stage `stage_id` (at `attempt`); return them.

        They go at the end of its context (`steering_context`), whole and oldest first; each is delivered
        (`next_session`) and recorded in the task's conversation.
        """
        queued = self._queued()
        if not queued:
            return []
        for each in queued:
            self._deliver(each, SteeringDelivery.NEXT_SESSION, stage_id, attempt)
        await self._record_delivered()
        return [each.received() for each in queued]

    def delivered_while_running(self, stage_id: str, attempt: int) -> list[StepInstruction]:
        """Return the instructions the running session of stage `stage_id` at `attempt` took, in the order they came."""
        return [
            each.received()
            for each in self._steering
            if each.delivery == SteeringDelivery.RUNNING_SESSION
            and (each.stage_id, each.attempt) == (stage_id, attempt)
        ]

    async def while_running(
        self, spec: AgentStepInput, session: Awaitable[StepResult], max_duration: timedelta | None = None
    ) -> StepResult:
        """
        Run an agent step's `session`, handing every instruction queued meanwhile to it; return its result.

        Each instruction is handed once through `deliver_steering` and delivered (`running_session`) when the session
        took it. Once the step ended, an instruction handed but not confirmed is looked up in the attempt's events
        file (`steering_delivered`): taken, it is delivered; else it is queued again for the next session. A run
        stopped meanwhile settles nothing.
        """
        running = _Running(spec.handle, spec.stage_id, spec.attempt, max_duration)
        step = asyncio.ensure_future(session)
        feeder = asyncio.ensure_future(self._hand_over(running))
        try:
            result = await step
        except asyncio.CancelledError:
            await self._stop_handing(feeder, running)
            raise
        except BaseException:
            await self._stop_handing(feeder, running)
            await self._settle(running)
            raise
        await self._stop_handing(feeder, running)
        await self._settle(running)
        return result

    async def _hand_over(self, running: _Running) -> None:
        while True:
            await workflow.wait_condition(lambda: bool(self._queued()))
            for each in self._queued():
                each.handed = running.key
                running.deliveries.append(asyncio.ensure_future(self._hand(running, each)))

    async def _hand(self, running: _Running, instruction: _Instruction) -> None:
        spec = DeliverSteeringInput(
            run_id=self.run.input.run_id,
            handle=running.handle,
            stage_id=running.stage_id,
            attempt=running.attempt,
            steering_id=instruction.id,
            text=steering_message(instruction.text),
        )
        try:
            took = await self.run.activity(DELIVER_STEERING, spec, bool, max_duration=running.max_duration)
        except ActivityError as exc:  # the step's end decides, from the events file
            workflow.logger.warning("deliver_steering failed for %s: %s", instruction.id, exc.cause or exc)
            return
        if took:  # recorded in the task's conversation once the step ended (`_settle`): no record is cut short
            self._deliver(instruction, SteeringDelivery.RUNNING_SESSION, running.stage_id, running.attempt)

    @staticmethod
    async def _stop_handing(feeder: asyncio.Future[None], running: _Running) -> None:
        for task in [feeder, *running.deliveries]:
            task.cancel()
        await asyncio.gather(feeder, *running.deliveries, return_exceptions=True)

    async def _settle(self, running: _Running) -> None:
        """Deliver what the ended session took, from its events file, and queue again what it did not."""
        handed = [i for i in self._steering if i.handed == running.key]
        unconfirmed = [i for i in handed if i.state == SteeringState.QUEUED]
        took: list[str] = []
        if unconfirmed:
            spec = SteeringDeliveredInput(
                run_id=self.run.input.run_id, handle=running.handle, stage_id=running.stage_id, attempt=running.attempt
            )
            try:
                took = await self.run.activity(STEERING_DELIVERED, spec, list[str])
            except ActivityError as exc:  # unknown: queued again, so it may come twice but is never lost
                workflow.logger.warning("steering_delivered failed for %s: %s", running.stage_id, exc.cause or exc)
        for each in handed:
            each.handed = None
            if each.id in took:
                self._deliver(each, SteeringDelivery.RUNNING_SESSION, running.stage_id, running.attempt)
        await self._record_delivered()

    @staticmethod
    def _deliver(
        instruction: _Instruction, delivery: SteeringDelivery, stage_id: str, attempt: int | None = None
    ) -> None:
        if instruction.state == SteeringState.DELIVERED:
            return
        instruction.state, instruction.delivery, instruction.stage_id = SteeringState.DELIVERED, delivery, stage_id
        instruction.attempt = attempt
        instruction.delivered_at = workflow.now()

    async def _record_delivered(self) -> None:
        """Record each delivered instruction not yet in the task's conversation, once (by run and key)."""
        for each in self._steering:
            if each.state != SteeringState.DELIVERED or each.recorded:
                continue
            message = RecordMessageInput(
                run_id=self.run.input.run_id,
                key=f"steering-{each.id}",
                author_type=AuthorType.PERSON,
                author=each.author or UNKNOWN_AUTHOR,
                source=MessageSource.STEERING,
                body=each.text,
                stage_id=each.stage_id,
                at=each.at,
            )
            each.recorded = True
            await self.run.record(RECORD_MESSAGE, message)

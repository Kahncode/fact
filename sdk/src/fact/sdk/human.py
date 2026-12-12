"""
The person in the loop, a component of the run: gates, status, steering, notifications.

A gate waits on workflow state only, with no timer and no activity, so it costs nothing however long it stays open
and survives worker restarts. Its step (executor `gate`) is recorded through control activities, best effort: an API
outage must not lose a person's answer. Opening a gate also creates a `gate_waiting` notification, once per gate, and
reports `gate_opened` to the task's source (`fact:needs-human`); answering the last open one reports `gate_answered`.

A gate opened beside the run's other stages (`open_beside`, a `PendingGate`: onboarding's `connect`) leaves the run
`running` while they go on, and records its answer as soon as it comes; `PendingGate.wait` is where the run waits on
it, a long wait like any gate's.

`FactWorkflow` holds the Temporal handlers (the `answer_gate` update, the `status` query, the `instruct` and `steer`
signals), which call `answer`, `validate_answer`, `status` and `steer` here. `HumanSteps` uses the run's `input`,
`next_attempt`, `activity`, `record` and `tasks.report`.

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
from typing import TYPE_CHECKING, Any

from temporalio import workflow
from temporalio.exceptions import ActivityError, ApplicationError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import (
        DELIVER_STEERING,
        NOTIFY,
        RECORD_GATE_ANSWERED,
        RECORD_GATE_OPENED,
        RECORD_MESSAGE,
        STEERING_DELIVERED,
    )
    from fact.core.activity_inputs import (
        AgentStepInput,
        DeliverSteeringInput,
        GateAnsweredInput,
        GateOpenedInput,
        NotifyInput,
        SteeringDeliveredInput,
    )
    from fact.core.conversation import (
        AUTHOR_MAX_CHARS,
        AuthorType,
        InstructionDelivery,
        InstructionSource,
        MessageSource,
        RecordMessageInput,
        StepInstruction,
    )
    from fact.core.enums import NotificationSeverity, NotificationType, StepOutcome
    from fact.core.gates import (
        STEER_MAX_CHARS,
        GateAnswer,
        GateDecision,
        OpenGate,
        StageOutcome,
        SteeringDelivery,
        SteeringInstruction,
        SteeringState,
        SteeringStatus,
        WorkflowStatus,
    )
    from fact.core.types import PRRef, StepResult, WorkspaceHandle
    from fact.sdk.component import Component

if TYPE_CHECKING:
    from fact.sdk.run import Run
    from fact.sdk.stages import Stage

STEERING_HEADING = "## Additional instructions"
UNKNOWN_AUTHOR = "unknown"  # the conversation's author of an instruction an older API sent without one
TITLE_MAX_CHARS = 300
KEY_MAX_CHARS = 300  # `NotifyInput` refuses longer: a ValidationError would fail the workflow task


def gate_id(stage_id: str, attempt: int) -> str:
    """Return a gate's id: its stage and attempt, so every gate of a run has its own, however many share a stage."""
    return f"{stage_id}-{attempt}"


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


class HumanSteps(Component):
    def __init__(self, run: Run) -> None:
        super().__init__(run)
        self._open_gates: dict[str, OpenGate] = {}
        self._answers: dict[str, GateAnswer] = {}  # gates answered, by id; a closed gate never opens again
        self._steering: list[_Instruction] = []  # every instruction sent, in order
        self._stage: str | None = None
        self._stage_attempt: int | None = None
        self._outcomes: list[StageOutcome] = []
        self._waiting: str | None = None

    async def gate(self, stage: str | Stage, details: dict[str, Any] | None = None) -> GateAnswer:
        """
        Open a gate and wait for a person to answer it through the `answer_gate` update; return the answer.

        The gate's step is stage `stage` (a declared stage, or a library stage's id), numbered like any other stage;
        its id is unique within the run (`gate_id`).
        """
        gate, step_id = await self.open_gate(stage, details)
        await self.run.long_waits.enter()  # a long wait: no slot, no workspace; the next step that needs them asks
        await workflow.wait_condition(lambda: gate.gate_id in self._answers)
        return await self.close_gate(gate, step_id)

    async def open_beside(self, stage: str | Stage, details: dict[str, Any] | None = None) -> PendingGate:
        """
        Open a gate the run does not wait on yet: its other stages go on, and `PendingGate.wait` waits on it later.

        The run stays `running` meanwhile (the gate's step `waits` false); its answer is recorded as soon as it comes.
        """
        gate, step_id = await self.open_gate(stage, details, waits=False)
        return PendingGate(self, gate, step_id)

    async def open_gate(
        self, stage: str | Stage, details: dict[str, Any] | None = None, need: str = "", *, waits: bool = True
    ) -> tuple[OpenGate, str | None]:
        """
        Open a gate without waiting: record its step, notify, report `gate_opened`; return it and its step id.

        `need` is the task comment's text (by default the summary and where to answer: fact's inbox). Wait until
        `gate_answered(gate.gate_id)`, then call `close_gate`. `waits` false leaves the run `running`: its other stages
        go on.
        """
        stage_id = stage if isinstance(stage, str) else stage.id
        attempt = self.run.next_attempt(stage_id)
        gate = OpenGate(
            gate_id=gate_id(stage_id, attempt),
            stage=stage_id,
            stage_id=stage_id,
            attempt=attempt,
            details=details or {},
            opened_at=workflow.now(),
        )
        self._open_gates[gate.gate_id] = gate
        workflow.logger.info("gate %s (%s) is open", gate.gate_id, stage_id)
        step_id = await self.record_gate(RECORD_GATE_OPENED, self.opened_input(gate, waits=waits), str)
        await self._notify_gate(gate)
        await self.run.tasks.report("gate_opened", detail=need or self._gate_need(gate), event_key=gate.gate_id)
        return gate, step_id

    def gate_answered(self, gate_id: str) -> bool:
        return gate_id in self._answers

    def answer_own_gate(self, answer: GateAnswer) -> None:
        """Answer an open gate from the workflow itself (a person answered elsewhere, such as on the issue)."""
        if self._open_gates.pop(answer.gate_id, None) is not None:
            self._answers[answer.gate_id] = answer

    async def close_gate(self, gate: OpenGate, step_id: str | None, *, waits: bool = True) -> GateAnswer:
        """
        Record the answer of an answered gate; return the answer.

        Reports `gate_answered` once no other gate is open (one opened beside may still wait on a person).
        """
        answer = self._answers[gate.gate_id]
        outcome = StepOutcome.PASSED if answer.decision == GateDecision.APPROVE else StepOutcome.NEEDS_HUMAN
        self.note_outcome(gate.stage_id, gate.attempt, outcome)
        answered = self.answered_input(gate, answer, step_id, outcome).model_copy(update={"waits": waits})
        await self.record_gate(RECORD_GATE_ANSWERED, answered, type(None))
        if not self._open_gates:
            await self.run.tasks.report("gate_answered")
        return answer

    async def notify(  # noqa: PLR0913 - the notification's fields
        self,
        notification_type: NotificationType,
        title: str,
        body: str = "",
        link: str | None = None,
        key: str = "",
        *,
        severity: NotificationSeverity | None = None,
    ) -> None:
        """
        Tell a person through a notification, best effort: a failed one is logged, and the run goes on.

        One notification per run and `key` (`notification_type` if empty): calling again with the same one changes nothing.
        `severity` None is the notification type's default.
        """
        run_id = self.run.input.run_id
        spec = NotifyInput(
            run_id=run_id,
            notification_type=notification_type,
            severity=severity,
            title=title[:TITLE_MAX_CHARS],
            body=body,
            link=link or self.run.input.run_url or None,
            dedupe_key=f"{run_id}:{key or notification_type}"[:KEY_MAX_CHARS],
        )
        try:
            await self.run.activity(NOTIFY, spec, int)
        except ActivityError as exc:
            workflow.logger.warning("notify failed for %s: %s", spec.dedupe_key, exc.cause or exc)

    async def notify_prs_ready(
        self, prs: Sequence[PRRef], body: str = "", reasons: Sequence[str] = (), key: str = ""
    ) -> None:
        """Tell a person the PRs are ready for review (`prs_ready`), once per run and `key`, with why they need one."""
        count = f"{len(prs)} PR{'' if len(prs) == 1 else 's'}" if prs else "no PRs"
        title = f"{self.run.input.task.key}: {count} ready for review"
        link = prs[0].url if prs else None
        body = body or ", ".join(pr.url for pr in prs)
        if reasons:
            body += "\n\nWhy a review:\n" + "\n".join(f"- {r}" for r in reasons)
        await self.notify(NotificationType.PRS_READY, title, body, link, key)

    def _gate_need(self, gate: OpenGate) -> str:
        """Say what the gate needs, for the task's comment: its summary, and how to answer."""
        need = str(gate.details.get("summary", "")) or f"gate {gate.gate_id} ({gate.stage})"
        return f"{need} (approve or reject it in fact's inbox)"

    async def _notify_gate(self, gate: OpenGate) -> None:
        summary = str(gate.details.get("summary", ""))
        answer = "Approve or reject it in the inbox."
        body = f"{summary}\n\n{answer}" if summary else answer
        title = f"{self.run.input.task.key} waits for you at gate {gate.gate_id} ({gate.stage})"
        await self.notify(NotificationType.GATE_WAITING, title, body, key=f"gate:{gate.gate_id}")

    def answer(self, answer: GateAnswer) -> None:
        """Answer an open gate: approve or reject, with a note. The validator refuses any other gate id."""
        if self._open_gates.pop(answer.gate_id, None) is None:  # validated, but another answer got there first
            raise ApplicationError(self._not_open(answer.gate_id))
        self._answers[answer.gate_id] = answer

    def validate_answer(self, answer: GateAnswer) -> None:
        if answer.gate_id not in self._open_gates:
            raise ValueError(self._not_open(answer.gate_id))

    def status(self) -> WorkflowStatus:
        gate = next(reversed(self._open_gates.values()), None)  # the latest: one opened beside waits behind it
        return WorkflowStatus(
            stage=self._stage,
            attempt=self._stage_attempt,
            gate=gate,
            waiting=self._waiting,
            outcomes=list(self._outcomes),
            instructions=[i.text for i in self._steering if i.state == SteeringState.QUEUED],
            steering=[i.status() for i in self._steering],
        )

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

    def note_stage(self, stage_id: str, attempt: int) -> None:
        self._stage, self._stage_attempt = stage_id, attempt

    def position(self) -> tuple[str | None, int | None]:
        """Return the last stage the run reached and its attempt."""
        return self._stage, self._stage_attempt

    def note_waiting(self, reason: str | None) -> None:
        """Say why the run waits without a gate (the `status` query's `waiting`); None once it goes on."""
        self._waiting = reason

    def note_outcome(self, stage_id: str, attempt: int, outcome: StepOutcome) -> None:
        self._outcomes.append(StageOutcome(stage_id=stage_id, attempt=attempt, outcome=outcome))

    def _not_open(self, gate_id: str) -> str:
        if gate_id in self._answers:
            return f"gate {gate_id!r} is already closed: answered {self._answers[gate_id].decision}"
        open_ids = ", ".join(self._open_gates) or "none"
        return f"unknown gate {gate_id!r}; open gates: {open_ids}"

    def opened_input(self, gate: OpenGate, *, waits: bool = True) -> GateOpenedInput:
        return GateOpenedInput(
            run_id=self.run.input.run_id,
            stage_id=gate.stage_id,
            attempt=gate.attempt,
            gate_id=gate.gate_id,
            stage=gate.stage,
            details=gate.details,
            opened_at=gate.opened_at,
            waits=waits,
        )

    def answered_input(
        self, gate: OpenGate, answer: GateAnswer, step_id: str | None, outcome: StepOutcome
    ) -> GateAnsweredInput:
        answered_at = workflow.now()
        return GateAnsweredInput(
            run_id=self.run.input.run_id,
            step_id=step_id,
            stage_id=gate.stage_id,
            attempt=gate.attempt,
            gate_id=gate.gate_id,
            stage=gate.stage,
            details=gate.details,
            decision=answer.decision,
            note=answer.note,
            outcome=outcome,
            opened_at=gate.opened_at,
            answered_at=answered_at,
            wait_seconds=max((answered_at - gate.opened_at).total_seconds(), 0.0),
        )

    async def record_gate[T](
        self, name: str, arg: GateOpenedInput | GateAnsweredInput, result_type: type[T]
    ) -> T | None:
        """Best effort: the gate holds the run either way; a missing step only leaves the UI without it."""
        try:
            return await self.run.activity(name, arg, result_type)
        except ActivityError as exc:
            workflow.logger.warning("%s failed for gate %s: %s", name, arg.gate_id, exc.cause or exc)
            return None


class PendingGate:
    """
    A gate opened beside the run's other stages (`HumanSteps.open_beside`, `FactWorkflow.open_gate`).

    Its answer is recorded as soon as it comes, so its step ends then, while the run goes on. `wait` returns the
    answer, and when it has not come yet waits for it as `gate` does: the run `waiting`, its slot and workspace given
    back (a long wait).
    """

    def __init__(self, human: HumanSteps, gate: OpenGate, step_id: str | None) -> None:
        self.gate = gate
        self._human = human
        self._step_id = step_id
        self._waits = False  # the run waits on it (`wait`): its answer marks the run `running` again
        self._marking = False  # `wait` is marking the step and the run waiting: the answer is recorded after
        self._closed = asyncio.ensure_future(self._close_once_answered())

    @property
    def answered(self) -> bool:
        """Whether a person (or the API on their behalf) answered it."""
        return self._human.gate_answered(self.gate.gate_id)

    async def wait(self) -> GateAnswer:
        """Return the gate's answer, waiting for it (a long wait, the run `waiting`) if it has not come yet."""
        if not self.answered:
            self._waits, self._marking = True, True
            try:
                await self._human.record_gate(RECORD_GATE_OPENED, self._human.opened_input(self.gate), str)
            finally:
                self._marking = False
            await self._human.run.long_waits.enter()
        return await self._closed

    async def _close_once_answered(self) -> GateAnswer:
        await workflow.wait_condition(lambda: self.answered and not self._marking)
        return await self._human.close_gate(self.gate, self._step_id, waits=self._waits)

"""
The person in the loop, a component of the run: gates, status, steering, notifications.

A gate waits on workflow state only, with no timer and no activity, so it costs nothing however long it stays open
and survives worker restarts. Its step (executor `gate`) is recorded through control activities, best effort: an API
outage must not lose a person's answer. Opening a gate also creates a `gate_waiting` notification, once per gate, and
reports `gate_opened` to the task's source (`fact:needs-human`); answering the last open one reports `gate_answered`.

A gate opened beside the run's other stages (`open_beside`, a `PendingGate`: onboarding's `connect`) leaves the run
`running` while they go on, and records its answer as soon as it comes; `PendingGate.wait` is where the run waits on
it, a long wait like any gate's.

`FactWorkflow` holds the Temporal handlers (the `answer_gate` update, the `status` query, the `steer` signal), which
call `answer`, `validate_answer`, `status` and `steer` here. `HumanSteps` uses the run's `input`, `next_attempt`,
`activity` and `tasks.report`.
"""

import asyncio
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from temporalio import workflow
from temporalio.exceptions import ActivityError, ApplicationError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import (
        NOTIFY,
        RECORD_GATE_ANSWERED,
        RECORD_GATE_OPENED,
        GateAnsweredInput,
        GateOpenedInput,
        NotifyInput,
    )
    from fact.core.enums import NotificationSeverity, NotificationType, StepOutcome
    from fact.core.gates import (
        STEER_MAX_CHARS,
        GateAnswer,
        GateDecision,
        OpenGate,
        StageOutcome,
        WorkflowStatus,
    )
    from fact.core.types import PRRef
    from fact.sdk.component import Component

if TYPE_CHECKING:
    from fact.sdk.run import Run
    from fact.sdk.stages import Stage

STEERING_HEADING = "## Additional instructions"
TITLE_MAX_CHARS = 300
KEY_MAX_CHARS = 300  # `NotifyInput` refuses longer: a ValidationError would fail the workflow task


def gate_id(stage_id: str, attempt: int) -> str:
    """Return a gate's id: its stage and attempt, so every gate of a run has its own, however many share a stage."""
    return f"{stage_id}-{attempt}"


class HumanSteps(Component):
    def __init__(self, run: Run) -> None:
        super().__init__(run)
        self._open_gates: dict[str, OpenGate] = {}
        self._answers: dict[str, GateAnswer] = {}  # gates answered, by id; a closed gate never opens again
        self._steering: list[str] = []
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
            instructions=list(self._steering),
        )

    def steer(self, text: str) -> None:
        """
        Queue instructions for the next agent session; a running session is never interrupted.

        The API refuses a text over `STEER_MAX_CHARS`; one that reaches the workflow some other way is dropped with a
        warning, never queued in part. A signal handler must not raise into the workflow task.
        """
        text = text.strip()
        if not text:
            return
        if len(text) > STEER_MAX_CHARS:
            run = workflow.info().workflow_id if workflow.in_workflow() else "?"
            workflow.logger.warning(
                "run %s: dropped an instruction of %d characters, over the %d allowed", run, len(text), STEER_MAX_CHARS
            )
            return
        self._steering.append(text)

    def with_steering(self, context: str) -> str:
        """Append every queued instruction, whole and oldest first, to an agent session's context and clear them."""
        if not self._steering:
            return context
        extra = "\n\n".join(self._steering)
        self._steering.clear()
        return f"{context}\n\n{STEERING_HEADING}\n\n{extra}".lstrip()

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

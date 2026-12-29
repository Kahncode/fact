"""
The person in the loop, a component of the run: gates, status, steering, notifications.

A gate waits on workflow state only, with no timer and no activity, so it costs nothing however long it stays open
and survives worker restarts. Its step (executor `gate`) is recorded through control activities, best effort: an API
outage must not lose a person's answer. Opening a gate also creates a `gate_waiting` notification, once per gate, and
reports `gate_opened` to the task's source (`fact:needs-human`); answering the last open one reports `gate_answered`.

`FactWorkflow` holds the Temporal handlers (the `answer_gate` update, the `status` query, the `instruct`
signal), which call `answer`, `validate_answer`, `status` and `steer` here. `HumanSteps` uses the run's `input`,
`next_attempt`, `activity`, `record` and `tasks.report`.

Steering (Add instruction) is `SteeringSteps` (`fact.sdk.steering`), which `HumanSteps` builds on.
"""

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from temporalio import workflow
from temporalio.exceptions import ActivityError, ApplicationError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import NOTIFY, RECORD_GATE_ANSWERED, RECORD_GATE_OPENED
    from fact.core.activity_inputs import GateAnsweredInput, GateOpenedInput, NotifyInput
    from fact.core.enums import NotificationSeverity, NotificationType, StepOutcome
    from fact.core.gate_details import GateDetails
    from fact.core.gates import GateAnswer, GateDecision, OpenGate, StageOutcome, WorkflowStatus
    from fact.core.notification_titles import gate_need, gate_title, prs_ready_title, task_name
    from fact.core.types import PRRef
    from fact.sdk.steering import SteeringSteps

if TYPE_CHECKING:
    from fact.sdk.run import Run
    from fact.sdk.stages import Stage

TITLE_MAX_CHARS = 300
KEY_MAX_CHARS = 300  # `NotifyInput` refuses longer: a ValidationError would fail the workflow task


def gate_labels(details: GateDetails | dict[str, Any] | None, approve: str | None, decline: str | None) -> GateDetails:
    """Return the gate's details with the names its workflow gave its two buttons, those it gave."""
    labelled = GateDetails.model_validate(details or {}).model_copy()
    if approve:
        labelled.approve_label = approve
    if decline:
        labelled.decline_label = decline
    return labelled


def gate_id(stage_id: str, attempt: int) -> str:
    """Return a gate's id: its stage and attempt, so every gate of a run has its own, however many share a stage."""
    return f"{stage_id}-{attempt}"


class HumanSteps(SteeringSteps):
    def __init__(self, run: Run) -> None:
        super().__init__(run)
        self._open_gates: dict[str, OpenGate] = {}
        self._answers: dict[str, GateAnswer] = {}  # gates answered, by id; a closed gate never opens again
        self._stage: str | None = None
        self._stage_attempt: int | None = None
        self._outcomes: list[StageOutcome] = []
        self._waiting: str | None = None

    async def gate(
        self,
        stage: str | Stage,
        details: GateDetails | dict[str, Any] | None = None,
        *,
        approve: str | None = None,
        decline: str | None = None,
    ) -> GateAnswer:
        """
        Open a gate and wait for a person to answer it through the `answer_gate` update; return the answer.

        The gate's step is stage `stage` (a declared stage, or a library stage's id), numbered like any other stage;
        its id is unique within the run (`gate_id`). `approve` and `decline` name its two buttons (`gate_labels`).
        """
        gate, step_id = await self.open_gate(stage, gate_labels(details, approve, decline))
        await self.run.long_waits.enter()  # a long wait: no slot, no workspace; the next step that needs them asks
        await workflow.wait_condition(lambda: gate.gate_id in self._answers)
        return await self.close_gate(gate, step_id)

    async def open_gate(self, stage: str | Stage, details: GateDetails, need: str = "") -> tuple[OpenGate, str | None]:
        """
        Open a gate without waiting: record its step, notify, report `gate_opened`; return it and its step id.

        `need` is the task comment's text (by default the summary and where to answer: fact's inbox). Wait until
        `gate_answered(gate.gate_id)`, then call `close_gate`. A dry run opens none: it ends `needs_human` (`RunEnded`).
        """
        stage_id = stage if isinstance(stage, str) else stage.id
        if self.run.input.dry:  # asks no one: needing a person is its result (`fact.sdk.dry_runs`)
            raise self.run.dry_runs.refuse_person(stage_id, details)
        attempt = self.run.next_attempt(stage_id)
        gate = OpenGate(
            gate_id=gate_id(stage_id, attempt),
            stage=stage_id,
            stage_id=stage_id,
            attempt=attempt,
            details=details,
            opened_at=workflow.now(),
        )
        self._open_gates[gate.gate_id] = gate
        workflow.logger.info("gate %s (%s) is open", gate.gate_id, stage_id)
        step_id = await self.record_gate(RECORD_GATE_OPENED, self.opened_input(gate), str)
        await self._notify_gate(gate)
        await self.run.tasks.report("gate_opened", detail=need or gate_need(gate.details), event_key=gate.gate_id)
        return gate, step_id

    def gate_answered(self, gate_id: str) -> bool:
        return gate_id in self._answers

    def answer_own_gate(self, answer: GateAnswer) -> None:
        """Answer an open gate from the workflow itself (a person answered elsewhere, such as on the issue)."""
        if self._open_gates.pop(answer.gate_id, None) is not None:
            self._answers[answer.gate_id] = answer

    async def close_gate(self, gate: OpenGate, step_id: str | None) -> GateAnswer:
        """Record the answer of an answered gate, reporting `gate_answered` once no other is open; return the answer."""
        answer = self._answers[gate.gate_id]
        outcome = StepOutcome.PASSED if answer.decision == GateDecision.APPROVE else StepOutcome.NEEDS_HUMAN
        self.note_outcome(gate.stage_id, gate.attempt, outcome)
        answered = self.answered_input(gate, answer, step_id, outcome)
        await self.record_gate(RECORD_GATE_ANSWERED, answered, type(None))
        if not self._open_gates:
            await self.run.tasks.report("gate_answered")
        return answer

    @property
    def task_name(self) -> str:
        """What a notification calls the run's task."""
        return task_name(self.run.input.task.key, self.run.input.task.title)

    async def notify(  # noqa: PLR0913 - the notification's fields
        self,
        notification_type: NotificationType,
        title: str,
        body: str = "",
        link: str | None = None,
        key: str = "",
        *,
        severity: NotificationSeverity | None = None,
        held_reason: str | None = None,
        review_reasons: Sequence[str] = (),
    ) -> None:
        """
        Tell a person through a notification, best effort: a failed one is logged, and the run goes on.

        One notification per run and `key` (`notification_type` if empty): calling again with the same one changes nothing.
        `severity` None is the notification type's default. `held_reason` (a `task_held`'s) and `review_reasons` (a
        `prs_ready`'s) say why it asks, for what shows them apart from its text.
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
            held_reason=held_reason,
            review_reasons=list(review_reasons) or None,
        )
        try:
            await self.run.activity(NOTIFY, spec, int)
        except ActivityError as exc:
            workflow.logger.warning("notify failed for %s: %s", spec.dedupe_key, exc.cause or exc)

    async def notify_prs_ready(
        self, prs: Sequence[PRRef], body: str = "", reasons: Sequence[str] = (), key: str = ""
    ) -> None:
        """
        Tell a person the PRs are ready for review (`prs_ready`), once per run and `key`, with why they need one.

        The first time for a PR, its review is requested on GitHub too (`fact.sdk.review_requests`).
        """
        title = prs_ready_title(self.task_name, prs)
        link = prs[0].url if prs else None
        body = body or ", ".join(pr.url for pr in prs)
        if reasons:
            body += "\n\nWhy a review:\n" + "\n".join(f"- {r}" for r in reasons)
        await self.notify(NotificationType.PRS_READY, title, body, link, key, review_reasons=reasons)
        await self.run.reviews.request_first_reviews(prs)

    async def _notify_gate(self, gate: OpenGate) -> None:
        """Notify `gate_waiting` with the gate's summary alone: the Inbox card says how to answer it, by its need."""
        body = gate.details.summary
        title = gate_title(self.task_name, gate.details)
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
        gate = next(reversed(self._open_gates.values()), None)  # the latest
        return WorkflowStatus(
            stage=self._stage,
            attempt=self._stage_attempt,
            gate=gate,
            waiting=self._waiting,
            outcomes=list(self._outcomes),
            steering=[i.status() for i in self._steering],
        )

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

    def settled(self, stage_id: str, attempt: int) -> bool:
        """Whether the outcome of this attempt is known."""
        return any((o.stage_id, o.attempt) == (stage_id, attempt) for o in self._outcomes)

    def _not_open(self, gate_id: str) -> str:
        if gate_id in self._answers:
            return f"the gate is already closed: answered {self._answers[gate_id].decision}"
        open_ids = ", ".join(self._open_gates) or "none"
        return f"unknown gate {gate_id!r}; open gates: {open_ids}"

    def opened_input(self, gate: OpenGate) -> GateOpenedInput:
        return GateOpenedInput(
            run_id=self.run.input.run_id,
            stage_id=gate.stage_id,
            attempt=gate.attempt,
            gate_id=gate.gate_id,
            stage=gate.stage,
            details=gate.details.stored(),
            opened_at=gate.opened_at,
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
            details=gate.details.stored(),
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

"""The fakes and helpers the Add instruction tests on a running `Standard` run share."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime

from fact.core.activity_contract import (
    AGENT_INTERRUPTED,
    AGENT_STEP,
    DELIVER_STEERING,
    RECORD_MESSAGE,
    STEERING_DELIVERED,
)
from fact.core.conversation import (
    RecordMessageInput,
    RunInstruction,
)
from fact.core.enums import StepOutcome
from fact.core.gates import (
    SteeringInstruction,
)
from fact.core.step_inputs import AgentStepInput, DeliverSteeringInput, SteeringDeliveredInput
from fact.core.types import RunResult, StepResult
from gate_harness import until_seen
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import STANDARD, workers
from standard_inputs import run_input
from temporal_env import terminate_if_running, time_skipping_env
from temporalio import activity
from temporalio.client import WorkflowHandle
from temporalio.exceptions import ApplicationError

TEXT = "use the widget fixture"
AT = datetime(2026, 12, 10, 12, tzinfo=UTC)
INSTRUCTION = SteeringInstruction(text=TEXT, author="octo", at=AT)


@dataclass
class SteeringFakes(FakeActivities):
    """
    The first implement session runs until an instruction was handed to it, then ends (or its worker stops).

    `takes`: whether the running session takes what it is handed (`deliver_steering` sees it); `found`: what the
    attempt's events file says it took (`steering_delivered`), beside what it was seen taking.
    """

    takes: bool | None = True  # None: it is still waiting for the session when the step ends, and is canceled
    interrupted: bool = False  # the worker stops during the first implement session, after the instruction came
    found: list[str] = field(default_factory=list)
    running: asyncio.Event = field(default_factory=asyncio.Event)  # the first implement session started
    handed: asyncio.Event = field(default_factory=asyncio.Event)
    taken: list[str] = field(default_factory=list)
    settled: asyncio.Event = field(default_factory=asyncio.Event)  # the step ended: `steering_delivered` was asked

    @activity.defn(name=AGENT_STEP)
    async def agent_step(self, spec: AgentStepInput) -> StepResult:
        if spec.prompt_name != "implement" or spec.attempt != 1 or self.implement_script:
            return await super().agent_step(spec)
        self._call(AGENT_STEP, spec)
        self.running.set()
        await self.handed.wait()  # the person's instruction came while this session ran
        # It ends once the workflow saw the delivery's result. Ended the moment the delivery completes, the step's end
        # can reach the workflow first: it cancels the delivery it has not seen complete, and the legacy test server
        # rejects a cancel of an activity it just completed (ACTIVITY_UNKNOWN), so the run hangs. The workflow is
        # right either way: what a canceled delivery handed is settled from the events file (`steering_delivered`).
        if self.takes is not None and self.client is not None:
            await until_seen(self.client.get_workflow_handle(activity.info().workflow_id), DELIVER_STEERING)
        if self.interrupted:
            msg = "the worker stopped during the implement session"
            raise ApplicationError(msg, "s-1", type=AGENT_INTERRUPTED, non_retryable=True)
        outputs = {"title": "feat(widget): add the widget"}
        return StepResult(
            outcome=StepOutcome.PASSED, summary="done", outputs=outputs, step_id="st-implement", session_id="s-1"
        )

    @activity.defn(name=DELIVER_STEERING)
    async def deliver_steering(self, spec: DeliverSteeringInput) -> bool:
        self._call(DELIVER_STEERING, spec)
        if self.takes:
            self.taken.append(spec.steering_id)
        self.handed.set()
        if self.takes is None:  # until the step ended: the workflow canceled it before `steering_delivered`
            await self.settled.wait()
            return False
        return self.takes

    @activity.defn(name=STEERING_DELIVERED)
    async def steering_delivered(self, spec: SteeringDeliveredInput) -> list[str]:
        self._call(STEERING_DELIVERED, spec)
        self.settled.set()
        return [*self.taken, *self.found]

    @activity.defn(name=RECORD_MESSAGE)
    async def record_message(self, spec: RecordMessageInput) -> None:
        self._call(RECORD_MESSAGE, spec)


@asynccontextmanager
async def started(
    fakes: SteeringFakes,
    workflow_id: str,
    workflow_cls: type = STANDARD,
    *,
    cached: bool = True,
    instructions: list[RunInstruction] | None = None,
) -> AsyncIterator[WorkflowHandle]:
    env = await time_skipping_env()
    real = [fakes.deliver_steering, fakes.steering_delivered, fakes.record_message]
    async with workers(env.client, fakes, workflow_cls, real, cached=cached):
        fakes.client = env.client
        handle = await env.client.start_workflow(
            workflow_cls.run,
            run_input().model_copy(update={"instructions": instructions or []}),
            id=workflow_id,
            task_queue=WORKFLOW_QUEUE,
            result_type=RunResult,
        )
        try:
            yield handle
        finally:
            await terminate_if_running(handle)


async def _implement_running(fakes: SteeringFakes) -> None:
    await asyncio.wait_for(fakes.running.wait(), timeout=30)


def _with_text(fakes: FakeActivities) -> list[AgentStepInput]:
    return [s for s in fakes.of(AGENT_STEP) if TEXT in s.context]


def _recorded(fakes: FakeActivities) -> list[tuple[str, str, str, str | None, str]]:
    return [(m.key, m.author, m.source, m.stage_id, m.body) for m in fakes.of(RECORD_MESSAGE)]

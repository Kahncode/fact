"""
A person's instruction into an agent step's running session (`fact.sdk.human`, Steering), on the run's runner.

`deliver_steering` appends a `SteeringMessage` to the attempt's `FACT_HARNESS_STEERING` file (once: a retry finds its
line), then follows the attempt's events file until the harness says the session took it (a `user` `message` event
with its `steering_id`: True) or wrote its result without it (False). The workflow cancels it once the step ended,
then asks `steering_delivered` which instructions the session took, from the same events file, which outlives the
harness and the worker: a worker restart between the signal and the delivery neither loses nor repeats one.
"""

import asyncio

from fact.core.activity_contract import DELIVER_STEERING, STEERING_DELIVERED
from fact.core.activity_inputs import DeliverSteeringInput, SteeringDeliveredInput
from fact.core.harness_protocol import SteeringMessage
from fact.core.types import WorkspaceHandle
from fact.worker import harness_files
from fact.worker.harness_files import EventsFollower, delivered_steering
from fact.worker.runners import Runner, RunnerError
from temporalio import activity
from temporalio.exceptions import ApplicationError

POLL_INTERVAL_S = 2.0


class SteeringActivities:
    """`runner` holds the run's workspace, where the session's files are."""

    def __init__(self, runner: Runner, poll_interval_s: float = POLL_INTERVAL_S) -> None:
        self._runner = runner
        self._poll_interval_s = poll_interval_s

    @activity.defn(name=DELIVER_STEERING)
    async def deliver_steering(self, spec: DeliverSteeringInput) -> bool:
        runner, handle = self._runner, spec.handle
        path = harness_files.steering_path(runner, handle, spec.stage_id, spec.attempt)
        folder = harness_files.attempt_folder(runner, handle, spec.stage_id, spec.attempt)
        try:
            if not await self._appended(handle, path, spec.steering_id):
                line = SteeringMessage(id=spec.steering_id, text=spec.text).model_dump_json() + "\n"
                await harness_files.append_bytes(runner, handle, path, line.encode("utf-8"))
            events = EventsFollower(runner, handle, folder)
            while True:
                ended = await harness_files.read_bytes(runner, handle, harness_files.result_path(runner, folder))
                if spec.steering_id in delivered_steering(await events.poll()):
                    return True
                if ended is not None:  # the harness wrote its result: the session never took it
                    return False
                await asyncio.sleep(self._poll_interval_s)
        except RunnerError as exc:
            raise ApplicationError(str(exc)) from exc  # the runner's trouble: retried

    async def _appended(self, handle: WorkspaceHandle, path: str, steering_id: str) -> bool:
        """Whether an earlier attempt already appended this instruction."""
        data = await harness_files.read_bytes(self._runner, handle, path)
        for line in (data or b"").decode("utf-8", errors="replace").splitlines():
            try:
                if SteeringMessage.model_validate_json(line).id == steering_id:
                    return True
            except ValueError:
                continue
        return False

    @activity.defn(name=STEERING_DELIVERED)
    async def steering_delivered(self, spec: SteeringDeliveredInput) -> list[str]:
        folder = harness_files.attempt_folder(self._runner, spec.handle, spec.stage_id, spec.attempt)
        try:
            data = await harness_files.read_bytes(
                self._runner, spec.handle, harness_files.events_path(self._runner, folder)
            )
        except RunnerError as exc:
            raise ApplicationError(str(exc)) from exc
        return delivered_steering((data or b"").decode("utf-8", errors="replace").splitlines())

"""`deliver_steering` and `steering_delivered` on a workspace of this machine: the file the harness reads, its events."""

import asyncio
from pathlib import Path

from fact.core.activity_contract import DeliverSteeringInput, SteeringDeliveredInput
from fact.core.harness_protocol import MessageEvent, SteeringMessage, event_line
from fact.core.types import WorkspaceHandle
from fact.worker import harness_files
from fact.worker.activities.steering import SteeringActivities
from fact.worker.runners.base import RunnerCapabilities
from temporalio.testing import ActivityEnvironment


class _LocalPaths:
    """A runner whose paths are this machine's: all `harness_files` asks of it."""

    def capabilities(self) -> RunnerCapabilities:
        return RunnerCapabilities(name="local", isolation="none")


RUNNER = _LocalPaths()


def _handle(tmp_path: Path) -> WorkspaceHandle:
    return WorkspaceHandle(run_id="r1", root=str(tmp_path), task_queue="sandbox", repos={})


def _spec(tmp_path: Path, steering_id: str = "i1") -> DeliverSteeringInput:
    return DeliverSteeringInput(
        run_id="r1", handle=_handle(tmp_path), stage_id="implement", attempt=1, steering_id=steering_id, text="use it"
    )


def _events(tmp_path: Path) -> Path:
    folder = Path(harness_files.attempt_folder(RUNNER, _handle(tmp_path), "implement", 1))  # type: ignore[arg-type]
    folder.mkdir(parents=True, exist_ok=True)
    return folder / harness_files.EVENTS_FILE


def _inbox(tmp_path: Path) -> list[SteeringMessage]:
    path = Path(harness_files.steering_path(RUNNER, _handle(tmp_path), "implement", 1))  # type: ignore[arg-type]
    return [SteeringMessage.model_validate_json(line) for line in path.read_text(encoding="utf-8").splitlines()]


async def test_delivery_appends_once_and_returns_when_the_session_took_it(tmp_path: Path) -> None:
    activities = SteeringActivities(RUNNER, poll_interval_s=0.01)  # type: ignore[arg-type]
    events = _events(tmp_path)
    events.write_text(event_line(MessageEvent(role="assistant", text="working")) + "\n", encoding="utf-8")
    env = ActivityEnvironment()
    first = asyncio.create_task(env.run(activities.deliver_steering, _spec(tmp_path)))
    await asyncio.sleep(0.05)
    assert not first.done()  # waits for the session
    retry = asyncio.create_task(env.run(activities.deliver_steering, _spec(tmp_path)))  # an attempt after a restart
    await asyncio.sleep(0.05)
    assert _inbox(tmp_path) == [SteeringMessage(id="i1", text="use it")]  # appended once

    taken = MessageEvent(role="user", text="use it", steering_id="i1")
    with events.open("a", encoding="utf-8") as f:
        f.write(event_line(taken) + "\n")
    assert await asyncio.wait_for(first, 5) is True
    assert await asyncio.wait_for(retry, 5) is True


async def test_delivery_says_no_once_the_harness_ended_without_it(tmp_path: Path) -> None:
    activities = SteeringActivities(RUNNER, poll_interval_s=0.01)  # type: ignore[arg-type]
    _events(tmp_path).with_name(harness_files.RESULT_FILE).write_text("{}", encoding="utf-8")
    assert await ActivityEnvironment().run(activities.deliver_steering, _spec(tmp_path)) is False


async def test_what_the_session_took_is_read_from_its_events(tmp_path: Path) -> None:
    activities = SteeringActivities(RUNNER)  # type: ignore[arg-type]
    spec = SteeringDeliveredInput(run_id="r1", handle=_handle(tmp_path), stage_id="implement", attempt=1)
    env = ActivityEnvironment()
    assert await env.run(activities.steering_delivered, spec) == []  # no events file: the harness never started
    lines = [
        MessageEvent(role="user", text="the prompt"),
        MessageEvent(role="user", text="use it", steering_id="i2"),
        MessageEvent(role="assistant", text="ok"),
    ]
    _events(tmp_path).write_text("".join(event_line(e) + "\n" for e in lines) + "not json\n", encoding="utf-8")
    assert await env.run(activities.steering_delivered, spec) == ["i2"]

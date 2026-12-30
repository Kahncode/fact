"""A workflow's own notifications (`self.notify`, a `Script`'s `notify` event): what they carry and when none goes out."""

from typing import get_args

import pytest
from fact.core.activity_contract import NOTIFY
from fact.core.activity_inputs import NotifyInput
from fact.core.enums import NotificationType, RunOutcome
from fact.core.notices import NotificationIcon
from fact.core.types import RunInput, RunResult
from fact.worker.step_protocol import parse_events
from lifecycle_workflows import CHAT, PREVIEW, Tells
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import workers
from standard_inputs import RUN_URL, run_input
from temporal_env import time_skipping_env
from temporalio import activity


class FlakyApi:
    """The `notify` activity, whose first attempt fails after the API recorded it, as a lost answer does."""

    def __init__(self) -> None:
        self.sent: list[NotifyInput] = []

    @activity.defn(name=NOTIFY)
    async def notify(self, spec: NotifyInput) -> int:
        self.sent.append(spec)
        if len(self.sent) == 1:
            msg = "the answer was lost"
            raise RuntimeError(msg)
        return len(self.sent)


async def _run(fakes: FakeActivities, workflow_id: str, run: RunInput, *real: object) -> RunResult:
    env = await time_skipping_env()
    async with workers(env.client, fakes, Tells, real=real, cached=False):  # each task replays the run's history
        return await env.client.execute_workflow(
            Tells.run, run, id=workflow_id, task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )


async def test_each_call_sends_one_notification_whatever_is_replayed_or_retried() -> None:
    api = FlakyApi()

    await _run(FakeActivities(), "run-tells", run_input(), api.notify)

    lost, slow, up = api.sent
    assert lost == slow  # the retry has the same key, which the API keeps once
    assert slow.dedupe_key != up.dedupe_key
    assert (slow.notification_type, slow.title, slow.body) == (
        NotificationType.STEP_NOTICE,
        "Slow",
        "It took **40 min**.",
    )
    assert (slow.severity, slow.icon, slow.chat, slow.link) == ("warning", "time", CHAT, RUN_URL)
    assert (up.severity, up.icon, up.chat, up.link) == ("info", None, None, PREVIEW)


async def test_a_dry_run_sends_none() -> None:
    fakes = FakeActivities()

    await _run(fakes, "run-tells-dry", run_input().model_copy(update={"dry": True}))

    assert fakes.of(NOTIFY) == []


async def test_a_notification_the_api_refuses_does_not_fail_the_run() -> None:
    fakes = FakeActivities(broken=NOTIFY)

    result = await _run(fakes, "run-tells-refused", run_input())

    assert [n.title for n in fakes.of(NOTIFY)] == ["Slow", "Up"]  # it went on to the second
    assert result.outcome != RunOutcome.FAILED


async def test_a_title_too_long_is_refused_never_cut() -> None:
    with pytest.raises(ValueError, match="at most 300 characters"):
        await Tells().notify("x" * 301)


def test_a_notify_event_with_an_unknown_icon_is_refused_naming_the_allowed_ones() -> None:
    events = parse_events('{"notify": {"title": "Up", "icon": "rocket"}}')

    assert events.notices == []
    (error,) = events.errors
    assert all(f"'{icon}'" in error for icon in get_args(NotificationIcon))

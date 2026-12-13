"""
`ChangeSet`: a replaced `describe` slot writes the PR text, and its long waits hold no activity.

The wait for CI is a workflow timer between one-poll activities; the wait for review is one activity whose every
attempt is one round, Temporal's retry timer waiting between them, so neither holds a worker slot nor grows the
history per poll beyond that.
"""

from datetime import timedelta

import pytest
from fact.core.activity_contract import (
    CLASSIFY_SIGNALS,
    DESCRIBE_CHANGE_SET,
    OPEN_CHANGE_SET,
    WAIT_FOR_CI,
    WAIT_FOR_REVIEW,
)
from fact.core.activity_specs import REVIEW_POLL
from fact.core.enums import RunOutcome
from fact.core.types import RunResult
from fact.sdk.pull_requests import CI_POLL
from slot_workflows import OWN_TITLE, DescribedByTheProject
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import run_standard, workers
from standard_inputs import run_input
from temporal_env import time_skipping_env
from temporalio.api.enums.v1 import EventType
from temporalio.api.history.v1 import HistoryEvent

ONE_POLL = timedelta(minutes=10)  # what any attempt of a poll may take at most
PENDING = 3  # polls (or rounds) that find nothing yet before the wait ends


def _scheduled(events: list[HistoryEvent], name: str) -> list[HistoryEvent]:
    return [
        e
        for e in events
        if e.event_type == EventType.EVENT_TYPE_ACTIVITY_TASK_SCHEDULED
        and e.activity_task_scheduled_event_attributes.activity_type.name == name
    ]


async def test_a_replaced_describe_slot_writes_the_title_and_body_the_pr_opens_with() -> None:
    fakes = FakeActivities()
    env = await time_skipping_env()
    async with workers(env.client, fakes, DescribedByTheProject):
        result = await env.client.execute_workflow(
            DescribedByTheProject.run, run_input(), id="run-own-text", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )

    assert result.outcome == RunOutcome.SUCCEEDED
    (opened,) = fakes.of(OPEN_CHANGE_SET)
    assert (opened.title, opened.body) == (OWN_TITLE, "Our own words, from our own logic.")
    assert fakes.of(DESCRIBE_CHANGE_SET) == []  # the default slot never ran
    assert fakes.of(CLASSIFY_SIGNALS) == []  # `on_green="wait"`: straight to a person's review


async def test_the_wait_for_ci_is_a_timer_between_short_polls() -> None:
    fakes = FakeActivities(ci_pending_polls=PENDING)
    result, history = await run_standard(fakes, "run-ci-polls")

    assert result.outcome == RunOutcome.SUCCEEDED
    polls = fakes.of(WAIT_FOR_CI)
    assert [(p.attempt, p.poll, p.done_before) for p in polls] == [(1, n, False) for n in range(1, PENDING + 2)]
    waited = [n * CI_POLL.total_seconds() for n in range(PENDING + 1)]
    assert [p.waited_s for p in polls] == pytest.approx(waited, abs=1)  # in workflow time
    events = list(history.events)
    scheduled = _scheduled(events, WAIT_FOR_CI)
    assert len(scheduled) == PENDING + 1  # one activity per poll
    assert all(
        e.activity_task_scheduled_event_attributes.start_to_close_timeout.ToTimedelta() <= ONE_POLL for e in scheduled
    )
    timers = [e for e in events if e.event_type == EventType.EVENT_TYPE_TIMER_STARTED]
    assert [t.timer_started_event_attributes.start_to_fire_timeout.ToTimedelta() for t in timers] == [CI_POLL] * PENDING
    first, last = events.index(scheduled[0]), events.index(scheduled[-1])
    assert all(first < events.index(t) < last for t in timers)  # each timer between two polls


async def test_the_wait_for_review_is_a_retry_timer_between_short_rounds() -> None:
    fakes = FakeActivities(merges=False, review_pending_rounds=PENDING)  # GitHub refuses: a person merges
    result, history = await run_standard(fakes, "run-review-rounds")

    assert result.outcome == RunOutcome.SUCCEEDED
    assert len(fakes.of(WAIT_FOR_REVIEW)) == PENDING + 1  # one attempt per round
    events = list(history.events)
    (scheduled,) = _scheduled(events, WAIT_FOR_REVIEW)  # the rounds add nothing to the history
    attributes = scheduled.activity_task_scheduled_event_attributes
    assert attributes.start_to_close_timeout.ToTimedelta() <= ONE_POLL  # each round is short
    assert attributes.retry_policy.initial_interval.ToTimedelta() == REVIEW_POLL
    assert attributes.retry_policy.maximum_interval.ToTimedelta() == REVIEW_POLL
    (started,) = [
        e.activity_task_started_event_attributes
        for e in events
        if e.event_type == EventType.EVENT_TYPE_ACTIVITY_TASK_STARTED
        and e.activity_task_started_event_attributes.scheduled_event_id == scheduled.event_id
    ]
    assert started.attempt == PENDING + 1  # the rounds were its attempts
    assert [e for e in events if e.event_type == EventType.EVENT_TYPE_TIMER_STARTED] == []

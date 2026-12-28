"""agent_step while it runs: its heartbeats, the live transcripts, and a stop or a worker shutdown mid-session."""

# ruff: noqa: F811 - fixtures imported from agent_env by name
import asyncio
from http import HTTPStatus
from typing import Any

import httpx
import pytest
from agent_env import (
    EVENTS,
    RAW,
    STREAMED,
    USAGE,
    Env,
    FakeHarness,
    env,  # noqa: F401 - fixture
    handle,  # noqa: F401 - fixture
)
from fact.core.activity_contract import AGENT_INTERRUPTED
from fact.core.harness_protocol import MessageEvent, SessionEvent, TextDeltaEvent, UsageEvent
from fact.sdk.sessions import interrupted_session
from fact.worker.harness_session import Progress
from fact.worker.heartbeats import heartbeating
from fact.worker.reporting import StepContext
from httpx import AsyncClient
from temporalio.activity import ActivityCancellationDetails
from temporalio.exceptions import ActivityError, ApplicationError, RetryState, TimeoutType
from temporalio.exceptions import TimeoutError as TemporalTimeoutError
from temporalio.testing import ActivityEnvironment


async def test_heartbeat_details_name_the_session_to_resume(env: Env) -> None:
    """
    The step hands `(progress, session_id, phase)` to the framework's beats; a heartbeat timeout resumes that session.

    The phase goes from starting the agent to its request once the harness started its session.
    """
    activity_env = ActivityEnvironment()
    beats: list[tuple[Any, ...]] = []
    activity_env.on_heartbeat = lambda *details: beats.append(details)
    step = env.activities(FakeHarness(delay=0.5)).agent_step
    await activity_env.run(heartbeating, lambda: step(env.input()), 0.05)
    assert ("implement: 2 turns", "s-1", "requesting") in beats  # the turns and session id from the harness's events
    assert list(dict.fromkeys(beat[2] for beat in beats)) == ["starting_agent", "requesting"]
    timeout = TemporalTimeoutError("timed out", type=TimeoutType.HEARTBEAT, last_heartbeat_details=list(beats[-1]))
    died = ActivityError(
        "activity failed",
        scheduled_event_id=1,
        started_event_id=2,
        identity="test",
        activity_type="agent_step",
        activity_id="1",
        retry_state=RetryState.TIMEOUT,
    )
    died.__cause__ = timeout
    assert interrupted_session(died) == "s-1"


def test_the_phase_goes_from_the_request_to_the_answer_and_stays_there() -> None:
    progress = Progress("plan")
    phases = [progress.phase]
    for event in [
        SessionEvent(session_id="s-1"),
        MessageEvent(role="user", text="the prompt"),
        TextDeltaEvent(text="Two"),
        UsageEvent(usage=STREAMED),
        MessageEvent(role="user", text="a tool's result"),
    ]:
        progress.on_event(event)
        phases.append(progress.phase)
    assert phases == ["starting_agent", "requesting", "requesting", "answering", "answering", "answering"]


async def test_both_transcripts_are_readable_while_the_step_runs(env: Env) -> None:
    folder = f"runs/{env.handle.run_id}/implement/1"
    written = {f"{folder}/transcript.jsonl": RAW, f"{folder}/events.jsonl": EVENTS}
    # an upload between two lines sends only the first ones: a transcript is whole at the size of all its lines
    sizes = {key: str(sum(len(line.encode()) + 1 for line in lines)) for key, lines in written.items()}
    sent: set[str] = set()
    both_sent = asyncio.Event()  # set once a live upload sent each whole transcript
    real = env.client._transport  # noqa: SLF001

    class Watch(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            response = await real.handle_async_request(request)
            if request.method == "PUT" and response.is_success:
                size = request.headers.get("content-length")
                sent.update(key for key in sizes if request.url.path.endswith(key) and size == sizes[key])
                if sent == sizes.keys():
                    both_sent.set()
            return response

    async with AsyncClient(transport=Watch(), base_url="http://test", headers=env.client.headers) as watched:
        activities = env.activities(FakeHarness(delay=30), watched, live_interval=0.01)
        activity_env = ActivityEnvironment()
        task = asyncio.create_task(activity_env.run(activities.agent_step, env.input()))
        async with asyncio.timeout(10):
            await both_sent.wait()
        got = await env.client.get(f"/api/v1/artifacts/{folder}/transcript.jsonl")
        assert (got.status_code, got.text.splitlines()) == (HTTPStatus.OK, RAW)
        assert (await env.step())["status"] == "running"
        activity_env.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task


async def test_cancel_kills_the_harness_and_keeps_the_transcripts_and_the_reported_usage(env: Env) -> None:
    activity_env = ActivityEnvironment()
    task = env.start(activity_env, FakeHarness(delay=30))
    await env.started()
    activity_env.cancel()
    async with asyncio.timeout(20):  # returns only once the fake's process tree is killed
        with pytest.raises(asyncio.CancelledError):
            await task
    step = await env.step()
    assert step["outcome"] == "stopped"  # `cancel()` is a person's Stop: not a failure
    log_text = env.log_file("output.log").read_text("utf-8")
    assert "step stopped: the run was stopped" in log_text
    assert step["transcript_ref"] == f"runs/{env.handle.run_id}/implement/1/transcript.jsonl"
    # the tokens the events reported are kept; the cost was never reported, so it is NULL, not 0
    assert (step["tokens_in"], step["tokens_out"]) == (STREAMED.tokens_in, STREAMED.tokens_out)
    assert (step["turns"], step["peak_context_tokens"]) == (STREAMED.turns, 705)
    assert step["cost_usd"] is None
    assert step["usage_partial"] is True


async def test_worker_shutdown_fails_as_interrupted_with_the_session(env: Env) -> None:
    activity_env = ActivityEnvironment()
    task = env.start(activity_env, FakeHarness(delay=30))
    await env.started()
    activity_env.cancel(ActivityCancellationDetails(worker_shutdown=True))
    with pytest.raises(ApplicationError) as info:
        await task
    assert info.value.type == AGENT_INTERRUPTED
    assert list(info.value.details) == ["s-1"]
    assert info.value.non_retryable
    assert (await env.step())["outcome"] == "failed_error"


async def test_a_stop_after_the_session_ended_keeps_its_reported_usage(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def canceled(*_: object) -> None:
        raise asyncio.CancelledError

    monkeypatch.setattr(StepContext, "attach_transcript", canceled)  # the stop lands during the upload
    with pytest.raises(asyncio.CancelledError):
        await env.run(FakeHarness())
    step = await env.step()
    assert step["outcome"] == "failed_error"
    assert (step["tokens_in"], step["tokens_out"]) == (USAGE.tokens_in, USAGE.tokens_out)
    assert float(step["cost_usd"]) == USAGE.cost_usd  # the cost the harness reported, not lost
    assert step["usage_partial"] is False

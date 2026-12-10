"""agent_step running a fake harness program by the harness protocol, against the real API app."""

# ruff: noqa: F811, ASYNC240 - fixtures imported from agent_env by name; test files
import asyncio
import json
from http import HTTPStatus
from pathlib import Path
from typing import Any

import httpx
import pytest
from agent_env import (
    DONE,
    EVENTS,
    RAW,
    STREAMED,
    TOKEN,
    USAGE,
    Env,
    FakeHarness,
    env,  # noqa: F401 - fixture
    handle,  # noqa: F401 - fixture
    result,
)
from fact.core.activity_contract import AGENT_INTERRUPTED
from fact.core.harness_protocol import REQUEST_ENV, SESSION_END_OUTPUT, ProgressEvent, ToolDenial, event_line
from fact.sdk import harness as harness_value
from fact.sdk import secret
from fact.sdk.sessions import interrupted_session
from fact.worker.heartbeats import heartbeating
from fact.worker.prompts import BASE_OUTPUT_SCHEMA, task_block
from fact.worker.reporting import StepContext
from httpx import AsyncClient
from temporalio.activity import ActivityCancellationDetails
from temporalio.exceptions import ActivityError, ApplicationError, RetryState, TimeoutType
from temporalio.exceptions import TimeoutError as TemporalTimeoutError
from temporalio.testing import ActivityEnvironment


async def test_success_records_harness_model_usage_and_both_transcripts(env: Env) -> None:
    harness = FakeHarness()
    got = await env.run(harness)

    assert got.outcome == "passed"
    assert got.summary == "Added the thing."
    assert got.outputs == {**DONE, "step_id": (await env.step())["id"]}  # the row, for the workflow to correct
    assert (got.usage, got.session_id) == (USAGE, "s-1")

    ((record,),) = [harness.records()]
    request = harness.requests[0]
    assert record["cwd"] == str(Path(env.handle.root).resolve())  # the harness runs in the workspace root
    assert Path(record["env"][REQUEST_ENV]).is_relative_to(Path(env.handle.root).resolve() / ".fact-harness")
    assert request.model == "opus"
    assert (request.max_turns, request.permission_mode, request.isolation) == (100, "auto", "none")
    assert request.answer_schema == BASE_OUTPUT_SCHEMA
    assert request.prompt == f"{task_block(env.input().task)}Implement it in {env.handle.root}\nctx here"

    step = await env.step()
    assert (step["executor"], step["harness"], step["model"]) == ("agent", "claude-code", "opus")
    assert (step["tokens_in"], step["tokens_out"], float(step["cost_usd"])) == (1200, 340, 0.25)
    assert step["usage_partial"] is False
    assert (step["turns"], step["peak_context_tokens"]) == (110, 900)
    assert step["outputs"] == DONE
    assert step["transcript_ref"] == f"runs/{env.handle.run_id}/implement/1/transcript.jsonl"
    assert got.transcript_ref == step["transcript_ref"]
    assert (await env.artifact(step["transcript_ref"])).splitlines() == RAW  # the raw stream, as printed
    events = await env.artifact(f"runs/{env.handle.run_id}/implement/1/events.jsonl")
    assert events.splitlines() == EVENTS  # fact's events, beside it
    log = await env.artifact(got.log_ref or "")
    assert "result 1: error_max_turns, 101 turns, session cost $0.2000" in log  # the harness's progress
    assert "session ended answered: stop reason success, 110 turns" in log
    inputs = step["inputs"]  # the step's Inputs: the values on the row, the prompt as an artifact
    assert (inputs["harness"], inputs["model"], inputs["prompt"]) == ("claude-code", "opus", "implement")
    assert (await env.artifact(inputs["prompt_artifact"])) == request.prompt


async def test_each_step_runs_its_own_harness_value(env: Env) -> None:
    """Two steps of one run with different harness values: each its own command, model, arguments, tools, env."""
    glm, kimi = FakeHarness(folder=env.tmp_path / "glm"), FakeHarness(folder=env.tmp_path / "kimi")
    for fake in (glm, kimi):
        fake.folder.mkdir()  # type: ignore[union-attr] - set just above
    env.pool_env = {
        "ZAI_API_KEY": "zai-secret-value-123456",  # pragma: allowlist secret
        "OPENROUTER_API_KEY": "or-secret-value-654321",  # pragma: allowlist secret
    }
    values = {
        "glm": harness_value(
            command=glm.argv(),
            model="glm-4.6",
            args=["--verbose"],
            tools=["Read"],
            env={"ANTHROPIC_BASE_URL": "https://example.test/anthropic", "ANTHROPIC_AUTH_TOKEN": secret("ZAI_API_KEY")},
        ),
        "kimi": harness_value(
            command=kimi.argv(),
            model="moonshotai/kimi-k2",
            tools=["read", "grep"],
            env={"OPENROUTER_API_KEY": secret("OPENROUTER_API_KEY")},
        ),
    }
    activities = {name: env.activities(fake, own_command=True) for name, fake in (("glm", glm), ("kimi", kimi))}
    for attempt, name in enumerate(("glm", "kimi"), start=1):
        spec = env.input(attempt=attempt, harness=values[name])
        await ActivityEnvironment().run(activities[name].agent_step, spec)

    (glm_record,), (kimi_record,) = glm.records(), kimi.records()
    assert (glm.requests[0].model, glm.requests[0].arguments, glm.requests[0].tools) == (
        "glm-4.6",
        ["--verbose"],
        ["Read"],
    )
    assert glm_record["env"]["ANTHROPIC_BASE_URL"] == "https://example.test/anthropic"
    assert glm_record["env"]["ANTHROPIC_AUTH_TOKEN"] == "zai-secret-value-123456"  # noqa: S105 - a test value
    assert "OPENROUTER_API_KEY" not in glm_record["env"]  # a secret goes to the command that references it alone
    assert (kimi.requests[0].model, kimi.requests[0].tools) == ("moonshotai/kimi-k2", ["read", "grep"])
    assert kimi_record["env"]["OPENROUTER_API_KEY"] == "or-secret-value-654321"  # pragma: allowlist secret
    assert "ANTHROPIC_AUTH_TOKEN" not in kimi_record["env"]
    steps = (await env.client.get(f"/api/v1/runs/{env.handle.run_id}")).json()["steps"]
    assert sorted((s["attempt"], s["model"]) for s in steps) == [(1, "glm-4.6"), (2, "moonshotai/kimi-k2")]


async def test_a_secret_value_stays_out_of_the_payloads_log_and_transcripts(env: Env) -> None:
    leaked = f"I read {TOKEN} from my environment"
    raw = [json.dumps({"type": "assistant", "text": leaked})]
    answer = {**DONE, "summary": leaked}
    harness = FakeHarness(result(answer=answer), stderr=f"token={TOKEN}\n")
    spec = env.input()
    harness.folder = env.tmp_path
    script = json.loads(harness.script().read_text(encoding="utf-8"))
    script["raw"] = raw
    script["events"] = [event_line(ProgressEvent(text=leaked))]
    harness.script = lambda: _written(env.tmp_path / "leak.json", script)  # type: ignore[method-assign]

    got = await ActivityEnvironment().run(env.activities(harness).agent_step, spec)

    assert harness.records()[0]["env"]["CLAUDE_CODE_OAUTH_TOKEN"] == TOKEN  # the command got it
    assert TOKEN not in spec.model_dump_json()  # the activity's input carries the name only
    assert TOKEN not in got.model_dump_json()  # nor its result: the summary and outputs are scrubbed
    step = await env.step()
    stored = [
        await env.artifact(got.log_ref or ""),
        await env.artifact(step["transcript_ref"]),
        await env.artifact(f"runs/{env.handle.run_id}/implement/1/events.jsonl"),
        json.dumps(step),
    ]
    assert all(TOKEN not in text for text in stored)
    assert "[scrubbed]" in stored[1]


async def test_a_secret_missing_from_the_pool_fails_the_step_as_a_factory_error(env: Env) -> None:
    env.pool_env = {}
    harness = FakeHarness()
    got = await env.run(harness)
    assert (got.outcome, got.outputs[SESSION_END_OUTPUT]) == ("failed_error", "credential_error")
    assert "CLAUDE_CODE_OAUTH_TOKEN" in got.summary
    assert harness.records() == []  # nothing ran


def _written(path: Path, script: dict[str, Any]) -> Path:
    path.write_text(json.dumps(script), encoding="utf-8")
    return path


async def test_an_interactive_turns_keep_alive_reaches_the_harness_request(env: Env) -> None:
    fake = FakeHarness()
    await env.run(fake, keep_alive_s=1800.0)
    await env.run(fake, attempt=2)  # any other step: a batch session

    assert [r.keep_alive_s for r in fake.requests] == [1800.0, None]


async def test_step_is_named_after_its_prompt(env: Env) -> None:
    await env.run(FakeHarness(), stage_id="checks")
    assert (await env.step())["name"] == "implement"


async def test_a_harness_without_a_result_fails_the_step_with_its_stderr(env: Env) -> None:
    got = await env.run(FakeHarness(None, exit=1, stderr="Traceback: boom\n"))
    assert got.outcome == "failed_error"
    assert "wrote no result" in got.summary
    assert "Traceback: boom" in got.summary
    step = await env.step()
    assert step["transcript_ref"] is not None  # what was written is kept
    assert (step["tokens_in"], step["usage_partial"]) == (STREAMED.tokens_in, True)  # what the events reported


async def test_a_harness_that_cannot_start_is_failed_error(env: Env) -> None:
    harness = FakeHarness()

    async def missing(*_: object) -> list[str]:
        return [str(env.tmp_path / "no-such-harness")]

    activities = env.activities(harness)
    activities._command = missing  # noqa: SLF001
    got = await ActivityEnvironment().run(activities.agent_step, env.input())
    assert got.outcome == "failed_error"
    assert "cannot start the harness" in got.summary
    step = await env.step()
    assert (step["tokens_in"], step["tokens_out"], step["cost_usd"], step["usage_partial"]) == (0, 0, None, False)


async def test_blocked_answer_needs_a_human_and_names_denied_tools(env: Env) -> None:
    answer = {"status": "blocked", "summary": "Nothing changed.", "blocker": "Writes were refused."}
    denial = ToolDenial(tool_name="Write", tool_input={"file_path": "x.py"})
    got = await env.run(FakeHarness(result(answer=answer, denials=(denial, denial))))
    assert got.outcome == "needs_human"
    assert got.summary == "Writes were refused.\n\n2 tool calls denied (Write)"
    assert got.outputs["permission_denials"] == [denial.model_dump()] * 2
    log = await env.artifact(got.log_ref or "")
    assert 'permission denied: Write {"file_path": "x.py"}' in log


async def test_heartbeat_details_name_the_session_to_resume(env: Env) -> None:
    """The step hands `(progress, session_id)` to the framework's beats; a heartbeat timeout resumes that session."""
    activity_env = ActivityEnvironment()
    beats: list[tuple[Any, ...]] = []
    activity_env.on_heartbeat = lambda *details: beats.append(details)
    step = env.activities(FakeHarness(delay=0.5)).agent_step
    await activity_env.run(heartbeating, lambda: step(env.input()), 0.05)
    assert ("implement: 2 turns", "s-1") in beats  # the turns and session id from the harness's events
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


async def test_both_transcripts_are_readable_while_the_step_runs(env: Env) -> None:
    keys = {f"runs/{env.handle.run_id}/implement/1/{name}" for name in ("transcript.jsonl", "events.jsonl")}
    sent: set[str] = set()
    both_sent = asyncio.Event()  # set once a live upload sent each whole transcript
    real = env.client._transport  # noqa: SLF001

    class Watch(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            response = await real.handle_async_request(request)
            whole = request.headers.get("content-length", "0") != "0"
            if request.method == "PUT" and whole and response.is_success:
                sent.update(key for key in keys if request.url.path.endswith(key))
                if sent == keys:
                    both_sent.set()
            return response

    async with AsyncClient(transport=Watch(), base_url="http://test", headers=env.client.headers) as watched:
        activities = env.activities(FakeHarness(delay=30), watched, live_interval=0.01)
        activity_env = ActivityEnvironment()
        task = asyncio.create_task(activity_env.run(activities.agent_step, env.input()))
        async with asyncio.timeout(10):
            await both_sent.wait()
        got = await env.client.get(f"/api/v1/artifacts/runs/{env.handle.run_id}/implement/1/transcript.jsonl")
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

import asyncio
import json
from pathlib import Path

import httpx
import pytest
from fact.core.artifacts import InvalidArtifactKeyError
from fact.core.enums import StepExecutor, StepOutcome
from fact.core.github import github_client
from fact.core.http_retry import WORKER_POLICY, AsyncRetryTransport
from fact.core.types import Usage
from fact.worker.live_output import LiveOutput
from fact.worker.reporting import StepReporter
from fact.worker.scrubbed_output import ScrubbedCopy
from httpx import AsyncClient

BASE = "http://test"
COST = 0.5
TOKENS_IN = 3
TOKENS_OUT = 4


def _reporter(client: AsyncClient, tmp_path: Path) -> StepReporter:
    return StepReporter(BASE, client, log_dir=tmp_path / "logs")


async def _steps(client: AsyncClient, run_id: str) -> list[dict]:
    return (await client.get(f"/api/v1/runs/{run_id}")).json()["steps"]


async def test_passing_step(client: AsyncClient, run_id: str, tmp_path: Path) -> None:
    async with _reporter(client, tmp_path).step(run_id, "implement", StepExecutor.SHELL, 1, harness="h") as s:
        s.log("first")
        s.log("second")
        s.finish(StepOutcome.PASSED, "ok", {"k": "v"}, Usage(tokens_in=TOKENS_IN, tokens_out=TOKENS_OUT, cost_usd=COST))
    assert s.result is not None
    assert s.result.outcome == StepOutcome.PASSED
    assert s.result.log_ref == f"runs/{run_id}/implement/1/output.log"

    (step,) = await _steps(client, run_id)
    assert step["status"] == "finished"
    assert step["outcome"] == "passed"
    assert step["harness"] == "h"
    assert step["started_at"] is not None
    assert step["ended_at"] is not None
    assert step["tokens_in"] == TOKENS_IN
    assert step["tokens_out"] == TOKENS_OUT
    assert float(step["cost_usd"]) == COST
    assert step["outputs"] == {"k": "v"}
    assert step["log_ref"] == s.result.log_ref
    got = await client.get(f"/api/v1/artifacts/{step['log_ref']}")
    assert got.text == "first\nsecond\n"


async def test_raising_step_is_failed_error_and_reraised(client: AsyncClient, run_id: str, tmp_path: Path) -> None:
    async def failing() -> None:
        async with _reporter(client, tmp_path).step(run_id, "tests", StepExecutor.SHELL, 1) as s:
            s.log("before")
            msg = "boom"
            raise RuntimeError(msg)

    with pytest.raises(RuntimeError, match="boom"):
        await failing()
    (step,) = await _steps(client, run_id)
    assert step["outcome"] == "failed_error"
    assert step["status"] == "finished"
    log = (await client.get(f"/api/v1/artifacts/{step['log_ref']}")).text
    assert "before" in log
    assert "RuntimeError: boom" in log


async def test_no_finish_is_failed_error(client: AsyncClient, run_id: str, tmp_path: Path) -> None:
    async with _reporter(client, tmp_path).step(run_id, "x", StepExecutor.SHELL, 1):
        pass
    (step,) = await _steps(client, run_id)
    assert step["outcome"] == "failed_error"
    assert (step["turns"], step["peak_context_tokens"]) == (None, None)  # no agent session


async def test_attach_uploads_artifact(client: AsyncClient, run_id: str, tmp_path: Path) -> None:
    diff = tmp_path / "d.patch"
    diff.write_text("patch", encoding="utf-8")
    async with _reporter(client, tmp_path).step(run_id, "implement", StepExecutor.SHELL, 2) as s:
        key = await s.attach("diff.patch", diff)
        s.finish(StepOutcome.PASSED)
    assert key == f"runs/{run_id}/implement/2/diff.patch"
    assert (await client.get(f"/api/v1/artifacts/{key}")).text == "patch"


async def test_api_unreachable_does_not_fail_step(tmp_path: Path) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        msg = "down"
        raise httpx.ConnectError(msg, request=request)

    async with AsyncClient(transport=httpx.MockTransport(refuse)) as down:
        reporter = StepReporter(BASE, down, log_dir=tmp_path / "logs")
        async with reporter.step("r1", "implement", StepExecutor.SHELL, 1) as s:
            s.log("kept")
            s.finish(StepOutcome.PASSED, "ok")
    assert s.step_id is None
    assert s.result is not None
    assert s.result.outcome == StepOutcome.PASSED
    assert s.result.log_ref is None
    assert s.log_path.read_text(encoding="utf-8") == "kept\n"


async def test_upload_retried_once(client: AsyncClient, run_id: str, tmp_path: Path) -> None:
    calls = {"put": 0}
    real = client._transport  # noqa: SLF001

    class Flaky(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            if request.method == "PUT":
                calls["put"] += 1
                if calls["put"] == 1:
                    return httpx.Response(503)
            return await real.handle_async_request(request)

    async with (
        AsyncClient(transport=Flaky(), base_url=BASE, headers=client.headers) as flaky,
        _reporter(flaky, tmp_path).step(run_id, "implement", StepExecutor.SHELL, 1) as s,
    ):
        s.log("x")
        s.finish(StepOutcome.PASSED)
    assert calls["put"] == 2  # noqa: PLR2004
    assert s.result is not None
    assert s.result.log_ref is not None
    assert (await client.get(f"/api/v1/artifacts/{s.result.log_ref}")).text == "x\n"


async def test_a_step_reporting_while_the_api_restarts_is_recorded_once_it_is_back(
    client: AsyncClient, run_id: str, tmp_path: Path
) -> None:
    real = client._transport  # noqa: SLF001
    clock = {"now": 0.0}
    back_at = 40.0  # a slow restart, within the worker's 60 s
    restarting = {"put": True}

    async def sleep(seconds: float) -> None:
        clock["now"] += seconds

    class Restarting(httpx.AsyncBaseTransport):
        """Refuses connections until `back_at`, then answers 503 to the first upload (still starting)."""

        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            if clock["now"] < back_at:
                msg = "refused"
                raise httpx.ConnectError(msg, request=request)
            if request.method == "PUT" and restarting.pop("put", False):
                return httpx.Response(503)
            return await real.handle_async_request(request)

    transport = AsyncRetryTransport(WORKER_POLICY, Restarting(), sleep=sleep, clock=lambda: clock["now"])
    async with AsyncClient(transport=transport, base_url=BASE, headers=client.headers) as http:
        reporter = StepReporter(BASE, http, log_dir=tmp_path / "logs", sleep=sleep)
        async with reporter.step(run_id, "implement", StepExecutor.SHELL, 1) as s:
            s.log("x")
            s.finish(StepOutcome.PASSED)

    assert clock["now"] >= back_at
    (step,) = await _steps(client, run_id)
    assert (step["status"], step["outcome"]) == ("finished", "passed")
    assert s.result is not None
    assert s.result.log_ref is not None
    assert step["log_ref"] == s.result.log_ref
    assert (await client.get(f"/api/v1/artifacts/{step['log_ref']}")).text == "x\n"


async def test_unsafe_stage_id_refused_before_disk(client: AsyncClient, run_id: str, tmp_path: Path) -> None:
    async def run() -> None:
        async with _reporter(client, tmp_path).step(run_id, "../evil", StepExecutor.SHELL, 1):
            pass

    with pytest.raises(InvalidArtifactKeyError):
        await run()
    assert not (tmp_path / "logs").exists()


async def test_a_retried_attempt_replaces_the_live_bytes_an_earlier_try_left(
    client: AsyncClient, run_id: str, tmp_path: Path
) -> None:
    """A try killed mid-step left its bytes; the retry's live output starts the artifact over instead of after them."""
    key = f"runs/{run_id}/implement/1/transcript.jsonl"
    await client.put(f"/api/v1/artifacts/{key}", content=b'{"type": "system", "try": 1}\n{"type": "ass')
    local = tmp_path / "transcript.jsonl"
    local.write_bytes(b'{"type": "system", "try": 2}\n')
    await LiveOutput(client, f"{BASE}/api/v1", {key: ScrubbedCopy(local, dict)}, interval=1).flush()
    assert (await client.get(f"/api/v1/artifacts/{key}")).content == local.read_bytes()


async def test_live_output_empties_the_artifact_before_the_file_exists(
    client: AsyncClient, run_id: str, tmp_path: Path
) -> None:
    """A transcript the session has not written yet is sent empty, not failed on, so an earlier try's bytes go."""
    key = f"runs/{run_id}/implement/1/transcript.jsonl"
    await client.put(f"/api/v1/artifacts/{key}", content=b'{"type": "system", "try": 1}\n')
    copy = ScrubbedCopy(tmp_path / "transcript.jsonl", dict)
    await LiveOutput(client, f"{BASE}/api/v1", {key: copy}, interval=1).flush()
    assert (await client.get(f"/api/v1/artifacts/{key}")).content == b""


async def test_live_output_sends_a_larger_file_less_often(client: AsyncClient, run_id: str, tmp_path: Path) -> None:
    """Each upload is the whole file, so a file of n bytes waits n / rate seconds before its next one."""
    key, now = f"runs/{run_id}/implement/1/output.log", [0.0]
    local = tmp_path / "output.log"
    local.write_bytes(b"x" * 99 + b"\n")
    live = LiveOutput(
        client, f"{BASE}/api/v1", {key: ScrubbedCopy(local, dict)}, interval=1, rate=10, clock=lambda: now[0]
    )
    await live.flush()
    local.write_bytes(b"x" * 99 + b"\n" + b"y" * 99 + b"\n")
    now[0] = 9.0  # 100 bytes at 10 a second: not before 10 s
    await live.flush()
    assert len((await client.get(f"/api/v1/artifacts/{key}")).content) == 100  # noqa: PLR2004
    now[0] = 10.0
    await live.flush()
    assert (await client.get(f"/api/v1/artifacts/{key}")).content == local.read_bytes()


async def test_a_retired_key_takes_no_live_upload_after_the_one_in_flight(
    client: AsyncClient, run_id: str, tmp_path: Path
) -> None:
    """
    Regression: a live upload of the transcript, in flight when its final upload went, landed after it and emptied it.

    `retire` waits for the live upload in flight, and the live output never sends that key again.
    """
    key = f"runs/{run_id}/implement/1/transcript.jsonl"
    local = tmp_path / "transcript.jsonl"
    local.write_bytes(b'{"type": "system"}\n')
    in_flight, release = asyncio.Event(), asyncio.Event()

    async def hold(request: httpx.Request) -> None:
        if request.method == "PUT":
            in_flight.set()
            await release.wait()

    client.event_hooks["request"].append(hold)
    live = LiveOutput(client, f"{BASE}/api/v1", {key: ScrubbedCopy(local, dict)}, interval=1)
    sending = asyncio.create_task(live.flush())
    await asyncio.wait_for(in_flight.wait(), 5)
    retiring = asyncio.create_task(live.retire(key))
    done, _ = await asyncio.wait([retiring], timeout=0.05)
    assert not done  # the live upload has not landed yet
    release.set()
    await asyncio.wait_for(asyncio.gather(sending, retiring), 5)
    client.event_hooks["request"].remove(hold)

    final = b'{"type": "system"}\n{"type": "result"}\n'
    await client.put(f"/api/v1/artifacts/{key}", content=final)  # the final upload
    local.write_bytes(final + b'{"type": "late"}\n')
    await live.flush(final=True)
    assert (await client.get(f"/api/v1/artifacts/{key}")).content == final


GITHUB_TOKEN = "ghp_" + "Zx9Qw3Er7Ty1Ui5Op2As6Df0Gh4Jk8Lm3Nb7Vc"[:36]  # made up


@pytest.mark.real_betterleaks
async def test_a_secret_scrubbed_from_a_post_warns_on_the_step_and_notifies_once(
    client: AsyncClient, run_id: str, tmp_path: Path
) -> None:
    posted: list[bytes] = []

    def github(request: httpx.Request) -> httpx.Response:
        posted.append(request.content)
        return httpx.Response(201, json={})

    async def attempt() -> None:  # the same activity attempt, run again as a retry does
        transport = httpx.MockTransport(github)
        async with (
            _reporter(client, tmp_path).step(run_id, "open_pr", StepExecutor.GITHUB, 1) as s,
            github_client("installation-token", api_url="https://gh.test", transport=transport) as gh,
        ):
            await gh.patch("/repos/o/r/pulls/7", json={"body": f"uses {GITHUB_TOKEN}"})
            s.finish(StepOutcome.PASSED, "opened", {"prs": []})

    await attempt()
    await attempt()

    assert all(GITHUB_TOKEN.encode() not in body for body in posted)
    (step,) = await _steps(client, run_id)
    assert "the PR body on o/r#7" in step["outputs"]["warning"]
    assert step["outputs"]["prs"] == []
    items = (await client.get("/api/v1/notifications")).json()["items"]
    (notification,) = [n for n in items if n["notification_type"] == "secret_scrubbed"]
    assert notification["dedupe_key"] == f"{run_id}:secret_scrubbed:{step['id']}"
    assert notification["severity"] == "warning"  # a token shape, no secret fact holds
    assert "github-pat" in notification["body"]
    assert "In the PR body on o/r#7:\nuses [scrubbed]" in notification["body"]
    assert notification["step_id"] == step["id"]
    assert GITHUB_TOKEN not in json.dumps(notification)

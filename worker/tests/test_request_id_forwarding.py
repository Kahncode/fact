"""An activity attempt's request id is on its logs and its calls to the API, never on one to presigned storage."""

import dataclasses
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fact.core.settings import Settings
from fact.worker import client
from fact.worker.request_ids import RequestIdInterceptor
from fact.worker.run_scope import RunTokens, run_http
from structlog.contextvars import bound_contextvars, get_contextvars
from temporalio.testing import ActivityEnvironment
from temporalio.worker import ActivityInboundInterceptor, ExecuteActivityInput

API = "http://api.test:8000"
STORAGE = "https://storage.test/x?sig=1"
type Open = Callable[[httpx.AsyncBaseTransport], httpx.AsyncClient]


@pytest.fixture(params=["api_http", "run_http"])
def opened(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> Open:
    def api_client(transport: httpx.AsyncBaseTransport) -> httpx.AsyncClient:
        monkeypatch.setattr(client, "AsyncRetryTransport", lambda _policy: transport)
        return client.api_http(Settings(api={"url": API}), 5, {})

    def run_client(transport: httpx.AsyncBaseTransport) -> httpx.AsyncClient:
        return run_http(RunTokens(httpx.AsyncClient(transport=transport), API), 5, transport)

    return api_client if request.param == "api_http" else run_client


async def test_the_bound_request_id_goes_to_the_api_alone(opened: Open) -> None:
    sent: list[tuple[str, str | None]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        sent.append((request.url.host, request.headers.get("X-Request-ID")))
        return httpx.Response(200)

    async with opened(httpx.MockTransport(handle)) as http:
        with bound_contextvars(request_id="rid-1"):
            await http.get(f"{API}/api/v1/projects", auth=None)
            await http.send(httpx.Request("PUT", STORAGE), auth=None)
        await http.get(f"{API}/api/v1/projects", auth=None)  # nothing bound

    assert sent == [("api.test", "rid-1"), ("storage.test", None), ("api.test", None)]


class _Runs(ActivityInboundInterceptor):
    """The end of the interceptor chain: runs the activity, as the worker's own does."""

    def __init__(self) -> None:
        """Nothing is next."""

    async def execute_activity(self, input: ExecuteActivityInput) -> Any:  # noqa: A002, ANN401 - Temporal's signature
        return await input.fn(*input.args)


@pytest.mark.parametrize(
    ("args", "owner"), [([SimpleNamespace(run_id="run-1")], "run-1"), (["fact:acme/nightly"], "wf-execution")]
)
async def test_an_attempts_logs_and_api_calls_share_an_id_naming_it(opened: Open, args: list[Any], owner: str) -> None:
    async def attempt(number: int) -> tuple[str, str]:
        async def call(_arg: object) -> tuple[str, str]:
            answer = await http.get(f"{API}/api/v1/steps/s", auth=None)
            return get_contextvars()["request_id"], answer.text

        env = ActivityEnvironment()
        env.info = dataclasses.replace(
            env.info, activity_type="notify", activity_id="7", attempt=number, workflow_run_id="wf-execution"
        )
        inbound = RequestIdInterceptor().intercept_activity(_Runs())
        return await env.run(inbound.execute_activity, ExecuteActivityInput(call, args, None, {}))

    transport = httpx.MockTransport(lambda request: httpx.Response(200, text=request.headers["X-Request-ID"]))
    async with opened(transport) as http:
        assert await attempt(1) == (f"{owner}.notify.7.1",) * 2
        assert await attempt(2) == (f"{owner}.notify.7.2",) * 2
    assert "request_id" not in get_contextvars()

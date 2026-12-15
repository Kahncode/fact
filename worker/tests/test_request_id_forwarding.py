"""The bound request id goes on calls to the API, and never to a presigned storage URL the same client sends to."""

from collections.abc import Callable

import httpx
import pytest
from fact.core.settings import Settings
from fact.worker import client
from fact.worker.run_scope import RunTokens, run_http
from structlog.contextvars import bound_contextvars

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

"""The API client of a project's control activities: the acting run's token only, never the process's credential."""

from dataclasses import replace

import httpx
import pytest
from fact.worker.run_scope import ActingRun, NoActingRunError, RunTokens, acting, run_http
from run_scoped_github import API, RUN, RUN_TOKEN, FakeApi, run_scoped
from temporalio.exceptions import ApplicationError


async def test_it_sends_the_acting_runs_token_and_asks_again_once_refused() -> None:
    api = FakeApi("ghs_unused")
    refused_once: list[str] = []

    async def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/runs/r" and not refused_once:  # the API lost the token: reset, say
            refused_once.append(request.headers["Authorization"])
            return httpx.Response(401)
        if request.url.path == "/api/v1/runs/r":
            return httpx.Response(200, json={"seen": request.headers["Authorization"]})
        return await api.handle(request)

    transport = httpx.MockTransport(handle)
    async with (
        httpx.AsyncClient(transport=transport, headers={"Authorization": "Bearer service"}) as process,
        run_http(RunTokens(process, API), 5, transport=transport) as http,
    ):
        with acting(RUN):
            answer = await http.get(f"{API}/api/v1/runs/r")

    assert answer.json() == {"seen": f"Bearer {RUN_TOKEN}"}
    assert api.run_tokens == len(refused_once) + 1  # asked again after the 401


async def test_outside_an_acting_run_it_sends_nothing() -> None:
    sent: list[httpx.Request] = []

    async def handle(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200)

    transport = httpx.MockTransport(handle)
    async with (
        httpx.AsyncClient(transport=transport) as process,
        run_http(RunTokens(process, API), 5, transport=transport) as http,
    ):
        with pytest.raises(NoActingRunError):
            await http.get(f"{API}/api/v1/runs/r")
        presigned = await http.send(httpx.Request("PUT", "https://storage.test/x?sig=1"), auth=None)

    assert presigned.status_code == httpx.codes.OK
    assert [str(r.url) for r in sent] == ["https://storage.test/x?sig=1"]  # the URL is its own credential
    assert "Authorization" not in sent[0].headers


@pytest.mark.parametrize(
    "liar",
    [replace(RUN, workflow_id="wf-other"), replace(RUN, project="other")],
    ids=["another workflow", "another project"],
)
async def test_a_workflow_naming_another_runs_id_gets_nothing_from_a_warm_cache(liar: ActingRun) -> None:
    api = FakeApi("ghs_run")
    github = run_scoped(api, httpx.MockTransport(lambda _: httpx.Response(200)))
    with acting(RUN):
        await github.installation_token("acme/app")  # the run's own: both caches warm

    with acting(liar), pytest.raises(ApplicationError) as refused:
        await github.installation_token("acme/app")

    assert refused.value.type == "RunTokenRefused"
    assert (api.run_tokens, api.accesses) == (2, ["control"])  # the liar asked, and got no token to ask with

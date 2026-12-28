"""
Which worker deployment versions still need a worker, as Temporal reports them, or the API to a runner with a JWT.

Needs the `temporal` CLI (dev server): the time-skipping test server has no Worker Deployment Versioning.
"""

import json
from collections.abc import Callable
from contextlib import AsyncExitStack

import httpx
import pytest
import temporal_server
from fact.cli import drainage
from fact.core.activity_contract import workflow_queue
from fact.core.settings import Settings
from fact.core.temporal_namespaces import project_namespace
from temporalio.client import Client
from versioned_workflow import FAST_DRAINAGE, make_current, pinned, until, worker


async def test_an_old_version_needs_a_worker_until_its_last_run_ends() -> None:
    queue = workflow_queue("drain")
    old, new = (queue, "old"), (queue, "new")
    # a project's versions are in its own namespace, where the check looks for them
    namespace = project_namespace("drain")
    env_cm = await temporal_server.start_local(namespace=namespace, dev_server_extra_args=FAST_DRAINAGE)
    async with env_cm as env, AsyncExitStack() as stack:
        settings = Settings(temporal={"address": env.client.service_client.config.target_host})
        await stack.enter_async_context(worker(env.client, queue, "old"))
        await make_current(env.client, queue, "old")
        handle = await env.client.start_workflow("waiter", id=f"run-{queue}", task_queue=queue)
        await until(lambda: pinned(handle))
        await stack.enter_async_context(worker(env.client, queue, "new"))
        await make_current(env.client, queue, "new")

        assert await drainage._in_use(settings, [old, new, (queue, "never")]) == {old, new}  # noqa: SLF001

        await handle.signal("finish")
        await handle.result()

        async def drained() -> bool:
            return await drainage._in_use(settings, [old, new]) == {new}  # noqa: SLF001

        await until(drained)


def test_temporal_down_is_unknown_not_drained() -> None:
    answer = drainage.versions_in_use(Settings(temporal={"address": "localhost:1"}), [("wf-x", "b")])

    assert isinstance(answer, drainage.CannotTell)


def _api(monkeypatch: pytest.MonkeyPatch, answer: Callable[[httpx.Request], httpx.Response]) -> list[httpx.Request]:
    """Answer the runner's calls to the API with `answer`; return the requests it made."""
    asked: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        return answer(request)

    client = httpx.Client
    monkeypatch.setattr(drainage.httpx, "Client", lambda **kw: client(**kw, transport=httpx.MockTransport(handle)))
    return asked


async def _no_temporal(*_args: object, **_options: object) -> Client:
    msg = "a runner with a JWT never asks Temporal"
    raise AssertionError(msg)


def test_a_runner_with_a_jwt_asks_the_api_in_batches_with_its_credential(monkeypatch: pytest.MonkeyPatch) -> None:
    versions = [("wf-fact", f"b{i}") for i in range(drainage.BATCH + 1)]
    needed = {versions[0], versions[-1]}

    def answer(request: httpx.Request) -> httpx.Response:
        asked = json.loads(request.content)["versions"]
        return httpx.Response(200, json={"in_use": [v for v in asked if (v["deployment"], v["build_id"]) in needed]})

    requests = _api(monkeypatch, answer)
    monkeypatch.setattr(drainage.Client, "connect", _no_temporal)
    settings = Settings(temporal={"jwt": True, "tls": True})

    assert drainage.versions_in_use(settings, versions, headers={"Authorization": "Bearer mine"}) == needed
    assert [(r.url.path, r.headers["Authorization"]) for r in requests] == [(drainage.VERSIONS_PATH, "Bearer mine")] * 2


def test_the_api_not_answering_is_cannot_tell(monkeypatch: pytest.MonkeyPatch) -> None:
    _api(monkeypatch, lambda _r: httpx.Response(503, json={"detail": "cannot ask Temporal"}))

    settings, versions = Settings(temporal={"jwt": True}), [("wf-fact", "b")]
    answer = drainage.versions_in_use(settings, versions, headers={"Authorization": "Bearer mine"})

    assert isinstance(answer, drainage.CannotTell)

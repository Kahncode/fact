"""
Which worker deployment versions still need a worker, as Temporal reports them.

Needs the `temporal` CLI (dev server): the time-skipping test server has no Worker Deployment Versioning.
"""

from contextlib import AsyncExitStack
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
import temporal_server
from fact.cli import drainage
from fact.core.activity_contract import workflow_queue
from fact.core.settings import Settings
from fact.core.temporal_namespaces import project_namespace
from temporalio.api.enums.v1 import WorkerDeploymentVersionStatus
from temporalio.client import Client
from temporalio.service import RPCError, RPCStatusCode
from versioned_workflow import FAST_DRAINAGE, make_current, pinned, until, worker


async def test_an_old_version_needs_a_worker_until_its_last_run_ends() -> None:
    queue = workflow_queue("drain")
    old, new = (queue, "old"), (queue, "new")
    # a project's versions are in its own namespace, where the check looks for them
    namespace = project_namespace(Settings().temporal, "drain")
    env_cm = await temporal_server.start_local(namespace=namespace, dev_server_extra_args=FAST_DRAINAGE)
    async with env_cm as env, AsyncExitStack() as stack:
        settings = Settings(temporal={"address": env.client.service_client.config.target_host})
        await stack.enter_async_context(worker(env.client, queue, "old"))
        await make_current(env.client, queue, "old")
        handle = await env.client.start_workflow("waiter", id=f"run-{queue}", task_queue=queue)
        await until(lambda: pinned(handle))
        await stack.enter_async_context(worker(env.client, queue, "new"))
        await make_current(env.client, queue, "new")

        assert await drainage._in_use(settings, [old, new, (queue, "never")], {}) == {old, new}  # noqa: SLF001

        await handle.signal("finish")
        await handle.result()

        async def drained() -> bool:
            return await drainage._in_use(settings, [old, new], {}) == {new}  # noqa: SLF001

        await until(drained)


def test_temporal_down_is_unknown_not_drained() -> None:
    assert drainage.versions_in_use(Settings(temporal={"address": "localhost:1"}), [("wf-x", "b")]) is None


def test_a_runner_outside_the_cloud_asks_over_tls_with_a_jwt_of_its_credential(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ca = tmp_path / "ca.pem"
    ca.write_text("the CA", encoding="utf-8")
    temporal = {
        "address": "temporal.example:40123",
        "tls": True,
        "jwt": True,
        "ca_cert": ca,
        "server_name": "t.example",
    }
    asked: list[httpx.Request] = []
    connected: dict[str, Any] = {}

    def issue(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        return httpx.Response(200, json={"token": "a-jwt"})

    async def connect(address: str, **options: object) -> Client:
        connected.update(options, address=address)
        raise RuntimeError  # far enough: no such server

    client = httpx.AsyncClient
    monkeypatch.setattr(drainage.httpx, "AsyncClient", lambda **kw: client(**kw, transport=httpx.MockTransport(issue)))
    monkeypatch.setattr(drainage.Client, "connect", connect)

    drainage.versions_in_use(Settings(temporal=temporal), [("wf-x", "b")], headers={"Authorization": "Bearer mine"})

    assert [(r.url.path, r.headers["Authorization"]) for r in asked] == [
        ("/api/v1/runner/temporal-token", "Bearer mine")
    ]
    assert (connected["address"], connected["api_key"]) == ("temporal.example:40123", "a-jwt")
    assert (connected["tls"].server_root_ca_cert, connected["tls"].domain) == (b"the CA", "t.example")


FAILURES = 2  # the passing errors before Temporal answers


class _Busy:
    """A Temporal that just started: each call fails with `status` the first `times` times, then answers."""

    def __init__(self, status: RPCStatusCode, times: int) -> None:
        self.status, self.times, self.calls = status, times, 0
        self.namespace = "fact-x"
        self.workflow_service = self

    async def describe_worker_deployment_version(self, _request: object) -> object:
        self.calls += 1
        if self.calls <= self.times:
            msg = "the deployment workflow is closing"
            raise RPCError(msg, self.status, b"")
        info = SimpleNamespace(status=WorkerDeploymentVersionStatus.WORKER_DEPLOYMENT_VERSION_STATUS_CURRENT)
        return SimpleNamespace(worker_deployment_version_info=info)


@pytest.mark.parametrize("status", sorted(drainage.TRANSIENT))
async def test_a_passing_error_is_asked_again_rather_than_taken_for_cannot_tell(
    status: RPCStatusCode, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(drainage, "RETRY_S", 0)
    busy = _Busy(status, times=FAILURES)

    assert await drainage._needs_worker(busy, ("wf-x", "b"))  # type: ignore[arg-type]  # noqa: SLF001
    assert busy.calls == FAILURES + 1


async def test_any_other_error_is_not_asked_again() -> None:
    busy = _Busy(RPCStatusCode.PERMISSION_DENIED, times=1)

    with pytest.raises(RPCError):
        await drainage._needs_worker(busy, ("wf-x", "b"))  # type: ignore[arg-type]  # noqa: SLF001
    assert busy.calls == 1

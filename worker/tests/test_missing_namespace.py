"""A project whose Temporal namespace is missing never stops the runner from serving its other projects."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
import temporal_server
from config_world import OLD_SHA, version
from fact.core.refusals import RefusalClass
from fact.core.settings_sections import TemporalSettings
from fact.worker.generation import Served
from fact.worker.loader import ProjectWorkflows
from fact.worker.namespaces import TemporalClients, in_namespaces, register_namespace
from fact.worker.version_stacks import WorkerStacks, stack_key
from temporalio import activity
from temporalio.worker import Worker


@activity.defn
async def noop() -> None:
    return None


async def test_a_missing_namespace_refuses_its_project_alone_and_its_workers_fatal_error_stops_no_other() -> None:
    healthy, missing = version(OLD_SHA, project="healthy"), version(OLD_SHA, project="missing")
    async with await temporal_server.start_local() as env:
        clients = TemporalClients(env.client, TemporalSettings())
        await register_namespace(clients, TemporalSettings(), "healthy")

        served = await in_namespaces(clients, Served([missing, healthy], current=True))

        assert served.projects == [healthy]
        (refused,) = served.refused
        assert (refused.project, refused.refusal_class) == ("missing", RefusalClass.MACHINE)  # tried again each round

        @asynccontextmanager
        async def start(v: ProjectWorkflows) -> AsyncIterator[None]:
            async with Worker(clients.of(v.project), task_queue="q", activities=[noop]):
                yield

        stacks = WorkerStacks(start)
        await stacks.start(healthy)
        await stacks.start(missing)  # its namespace gone since: the SDK fails its worker a moment later
        try:
            async with asyncio.timeout(20):
                await asyncio.wait({stacks._stacks[stack_key(missing)]._task})  # noqa: SLF001 - nothing else tells its end
            assert not stacks.running(missing)
            assert stacks.running(healthy)
        finally:
            await stacks.aclose()


async def test_workers_that_fail_to_start_raise_and_are_not_kept() -> None:
    acme = version(OLD_SHA)

    @asynccontextmanager
    async def start(_v: ProjectWorkflows) -> AsyncIterator[None]:
        msg = "cannot start"
        raise RuntimeError(msg)
        yield

    stacks = WorkerStacks(start)
    with pytest.raises(RuntimeError, match="cannot start"):
        await stacks.start(acme)
    assert not stacks.running(acme)

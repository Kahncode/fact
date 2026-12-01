"""
One worker process: a new `.fact/` version takes new runs, an earlier run ends on the old one, which then stops.

Needs the `temporal` CLI (dev server): the time-skipping test server has no Worker Deployment Versioning.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path

import pytest
from fact.core.activity_contract import RECORD_RUN_FINISHED, RECORD_RUN_STARTED, workflow_queue
from fact.core.enums import RunOutcome
from fact.core.types import RunInput, RunResult, Task
from fact.worker.activity_workers import activity_workers
from fact.worker.config_versions import ConfigVersions, VersionOps
from fact.worker.deployments import delete_deployment, deployment_config, set_current_version, version_drained
from fact.worker.loader import ProjectWorkflows, load_workflows, sandbox_runner, version_id
from temporalio.api.workflowservice.v1 import DescribeWorkerDeploymentRequest
from temporalio.client import Client
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.service import RPCError, RPCStatusCode
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker
from test_pinned_run import PINNED, TEMPORAL, Build

FACTORY = "d" * 40
# Temporal checks a version's drainage every few minutes, after a grace period for visibility: a second here
FAST_DRAINAGE = [
    "--dynamic-config-value",
    'matching.wv.VersionDrainageStatusRefreshInterval="1s"',
    "--dynamic-config-value",
    'matching.wv.VersionDrainageStatusVisibilityGracePeriod="1s"',
    "--dynamic-config-value",
    'matching.PollerHistoryTTL="1s"',  # a stopped worker's version can be deleted a second later
]


def _version(project: str, root: Path, sha: str) -> ProjectWorkflows:
    workflows_dir = root / sha / ".fact" / "workflows"
    workflows_dir.mkdir(parents=True)
    (workflows_dir / "pinned.py").write_text(PINNED, encoding="utf-8")
    workflows = load_workflows(project, root / sha, sha)
    config = "c" + sha[1:]
    return ProjectWorkflows(
        project, "acme/home", sha, root / sha, version_id(FACTORY, config), workflows, config_version=config
    )


def _ops(
    client: Client,
    builds: dict[str, Build],
    versions: dict[str, ProjectWorkflows],
    head: list[str],
    registry: dict[str, str] | None = None,
) -> VersionOps:
    @asynccontextmanager
    async def start(v: ProjectWorkflows) -> AsyncIterator[None]:
        workers = [
            *activity_workers(client, v, builds[v.version].activities(), workspace_queue=f"ws-{v.version}"),
            Worker(
                client,
                task_queue=v.task_queue,
                workflows=list(v.workflows),
                workflow_runner=sandbox_runner(),
                deployment_config=deployment_config(v),
            ),
        ]
        async with AsyncExitStack() as stack:
            for worker in workers:
                await stack.enter_async_context(worker)
            yield

    async def get_head(_home: str) -> str:
        return head[0]

    async def tree(_v: ProjectWorkflows, sha: str) -> str:
        return versions[sha].config_version

    async def load(_project: str, _home: str, sha: str) -> ProjectWorkflows:
        return versions[sha]

    async def nothing(*_args: object) -> None:
        return None

    async def homes() -> dict[str, str]:
        return dict(registry or {})

    return VersionOps(
        start=start,
        head=get_head,
        tree=tree,
        load=load,
        make_current=lambda v: set_current_version(client, v),
        drained=lambda v: version_drained(client, v),
        refused=nothing,
        replaced=lambda _old, _new: None,
        forgot=lambda _v: None,
        homes=None if registry is None else homes,
        drop=lambda project: delete_deployment(client, workflow_queue(project)),
    )


@pytest.mark.skipif(TEMPORAL is None, reason="the temporal CLI is not on PATH")
async def test_a_new_config_version_takes_new_runs_while_an_earlier_run_ends_on_the_old(tmp_path: Path) -> None:
    project, sha_a, sha_b = f"cfg-{uuid.uuid4().hex[:8]}", "a" * 40, "b" * 40
    versions = {sha: _version(project, tmp_path, sha) for sha in (sha_a, sha_b)}
    old, new = versions[sha_a], versions[sha_b]
    builds = {v.version: Build(v.version) for v in versions.values()}
    head = [sha_a]

    env_cm = await WorkflowEnvironment.start_local(
        data_converter=pydantic_data_converter, dev_server_existing_path=TEMPORAL, dev_server_extra_args=FAST_DRAINAGE
    )
    async with env_cm as env:
        manager = ConfigVersions(_ops(env.client, builds, versions, head), watch=lambda: True)
        await manager.start([old], [])
        await set_current_version(env.client, old)

        async def start(run_id: str, title: str) -> object:
            run_input = RunInput(
                run_id=run_id, project=project, task=Task(key=f"task:{run_id}", id=run_id, title=title)
            )
            return await env.client.start_workflow(
                "pinned", run_input, id=f"{run_id}-{project}", task_queue=old.task_queue, result_type=RunResult
            )

        try:
            waiting = await start("a-1", "wait")
            async with asyncio.timeout(10):  # pinned once its first workflow task completes on the old version
                await builds[old.version].any_ran.wait()
            head[0] = sha_b  # `.fact/` changed on the home's default branch
            await manager.check()
            assert manager.current[project].version == new.version
            newer = await start("b-1", "done")
            assert (await newer.result()).outcome == RunOutcome.NOTHING_TO_DO
            await manager.check()
            assert old.version in manager.draining  # its run is still open
            await waiting.signal("release")
            assert (await waiting.result()).outcome == RunOutcome.NOTHING_TO_DO
            async with asyncio.timeout(30):  # its last run ended: its workers stop
                while old.version in manager.draining:
                    await asyncio.sleep(0.5)
                    await manager.check()
        finally:
            await manager.aclose()

    ran_old, ran_new = builds[old.version].ran, builds[new.version].ran
    assert ran_old[0] == (RECORD_RUN_STARTED, old.version)
    assert ran_new[0] == (RECORD_RUN_STARTED, new.version)
    assert {build for _, build in ran_old} == {old.version}  # the earlier run ended on the old version
    assert [name for name, _ in ran_old].count(RECORD_RUN_FINISHED) == 1
    assert [name for name, _ in ran_new].count(RECORD_RUN_FINISHED) == 1


@pytest.mark.skipif(TEMPORAL is None, reason="the temporal CLI is not on PATH")
async def test_a_deleted_project_has_its_workers_stopped_and_its_deployment_deleted(tmp_path: Path) -> None:
    project = f"del-{uuid.uuid4().hex[:8]}"
    old, current = (_version(project, tmp_path, sha) for sha in ("a" * 40, "b" * 40))
    builds = {v.version: Build(v.version) for v in (old, current)}
    registry = {project: current.home}

    env_cm = await WorkflowEnvironment.start_local(
        data_converter=pydantic_data_converter, dev_server_existing_path=TEMPORAL, dev_server_extra_args=FAST_DRAINAGE
    )
    async with env_cm as env:
        ops = _ops(env.client, builds, {}, [current.home_sha], registry)
        manager = ConfigVersions(ops, watch=lambda: True)
        try:
            await manager.start([current], [old])  # `old` draining beside it: both versions go
            await set_current_version(env.client, old)
            await set_current_version(env.client, current)
            registry.clear()  # `DELETE /api/v1/projects/{project}`
            await manager.check()
            assert project not in manager.current
            assert not manager.draining
            async with asyncio.timeout(30):  # Temporal refuses while it still counts the stopped workers' polls
                while manager.dropping:
                    await asyncio.sleep(0.5)
                    await manager.check()
        finally:
            await manager.aclose()
        request = DescribeWorkerDeploymentRequest(namespace=env.client.namespace, deployment_name=old.deployment_name)
        with pytest.raises(RPCError) as gone:
            await env.client.workflow_service.describe_worker_deployment(request)
    assert gone.value.status == RPCStatusCode.NOT_FOUND

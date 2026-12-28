"""
The Temporal workers of one project version in this process, all of the version's build.

A runner (`Machine`: its id, and its slots and entry per pool it serves, by key `<project>/<pool>`) runs, for each
project version of its pools, the version's workflow worker on `wf-<project>` (with its `fact.hook`,
`hook_workflow.py`, and `fact.prepare_session`, `prepare_workflow.py`) and its control activities on the `control`
queue of the project's namespace, on the credentials of the run each acts for (`control`, `fact.worker.run_scope`),
whichever of the project's pools it serves; several runners of a project all poll them and Temporal gives each task to
one. It also runs the workspace activities of the versions on every pool of their project it serves, one stack of
workers per pool (`version_stacks.py`; `joined_pools.py` starts those of a pool joined since): a runner for the pool,
as its entry runs it (`local`: the process's `LocalRunner`, `docker`: one with the version's images) whose
handles name the machine's queue `runner-<project>.<pool>-<machine id>`, every workspace activity on that queue and
`prepare_workspace` on the pool's `runner-<project>.<pool>` too, polled while a slot is free (`activity_workers.py`).
fact's built-in workflows served for a project (`ProjectWorkflows.built_in`, `builtin_versions.py`) are served as a
version of that project: their workflow worker on `builtin-<project>`, with `fire_schedule` (`fire_schedule.py`), and
their control activities (`run`), and, apart, their workspace activities on every pool of the project's (`run_pool`).
Every worker joins the version's deployment version (`deployments.py`), in the project's namespace (`namespaces.py`),
which the process registers before it serves the version when its Temporal access may (a runner connected without a
JWT: `fact dev`'s).
"""

from collections.abc import AsyncGenerator, Mapping
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field, replace
from functools import partial
from typing import cast

import httpx
from fact.core.activity_contract import machine_queue, past_cap_queue, runner_queue
from fact.core.logging import get_logger
from fact.core.pools import RunnerPoolSettings, keyed, pool_owner
from fact.core.runner_home import held_login
from fact.core.runner_settings import RunnerPool
from fact.core.settings import Settings
from fact.sdk.check_workflows import workflow_name
from fact.worker.activity_workers import activity_workers
from fact.worker.deployments import deployment_config
from fact.worker.fire_schedule import FireSchedule
from fact.worker.hook_workflow import hook_workflow
from fact.worker.loader import ProjectWorkflows, sandbox_runner
from fact.worker.namespaces import TemporalClients, register_namespace
from fact.worker.pool_switch import PoolRunner
from fact.worker.prepare_workflow import prepare_workflow
from fact.worker.run_github import RunGitHub
from fact.worker.runners import DockerRunner, LocalRunner, Runner
from fact.worker.secrets import lacked_secrets, missing_script_secrets, runner_secrets
from fact.worker.slots import Slots
from fact.worker.usage_watch import OnUsage
from fact.worker.version_activities import ControlCredentials, factory_activities
from fact.worker.version_needs import needed_secrets
from fact.worker.version_stacks import WorkerStacks, pool_stack_key, stack_key
from temporalio.client import Client
from temporalio.worker import Worker


def workflow_worker(client: Client, project: ProjectWorkflows) -> Worker:
    """
    Return the version's workflow worker: its workflows, its `fact.hook` and `fact.prepare_session` workflows.

    The built-in workflows' also serves `fire_schedule`, which a scheduled task's Schedule starts.
    """
    names = [workflow_name(cls) for cls in project.workflows]
    hooks = hook_workflow(project.project, project.version, project.hooks, names)
    chats = prepare_workflow(project.project, project.version, {workflow_name(c): c for c in project.workflows})
    return Worker(
        client,
        task_queue=project.task_queue,
        workflows=[*project.workflows, hooks, chats, *([FireSchedule] if project.built_in else [])],
        workflow_runner=sandbox_runner(),
        deployment_config=deployment_config(project),
    )


log = get_logger(__name__)


def on_pool(project: ProjectWorkflows, key: str, machine: Machine) -> ProjectWorkflows:
    """Return the version as served on the pool `key` of its project, as `machine`'s entry runs it."""
    pool = project.pool if key == project.pool.name else served_pool(key)
    return replace(project, pool=pool, run=machine.pools.get(key))


def served_pool(key: str) -> RunnerPoolSettings:
    """Return a pool a runner serves, by key, as a version runs on it: its name alone (its settings are its project's)."""
    return keyed(pool_owner(key), RunnerPoolSettings(name=key.rpartition("/")[2]))


def project_runner(
    settings: Settings, project: ProjectWorkflows, local: LocalRunner, github: RunGitHub | None, machine: Machine
) -> Runner:
    """Return the runner of a project version on `machine`: as its pool's entry says at each call (`PoolRunner`)."""
    key = project.run_as.name

    def make(run: RunnerPool) -> Runner:
        if run.type == "docker":
            images = project.sandbox_images or machine.images.get((project.project, project.version), {})
            queue = machine_queue(key, machine.id)
            return DockerRunner(settings, images, run, remote_url=local.remote_url, github=github, task_queue=queue)
        return local.on_pool(key, machine.id)

    return cast("Runner", PoolRunner(lambda: machine.pools.get(key, project.run_as), make))


@dataclass(frozen=True)
class Machine:
    """
    A runner: its machine id and what it holds of each pool it serves, by key (one it does not serve is not in `slots`).

    `pools`: the entry of each pool it serves, by key: how it runs it (`fact.core.runner_settings.RunnerPool`).
    `on_usage`: what an agent step calls with the windows it saw (`fact.worker.capacity.Advertiser.after_step`).
    `images`: by project and build id, the sandbox images built since for a version loaded while its pool ran `local`.
    """

    id: str
    slots: Mapping[str, Slots]
    on_usage: OnUsage | None = None
    pools: Mapping[str, RunnerPool] = field(default_factory=dict)
    images: dict[tuple[str, str], Mapping[str, str]] = field(default_factory=dict)


@dataclass(frozen=True)
class VersionWorkers:
    """
    What every version's workers share in this process: the Temporal clients (one per namespace), the API client, GitHub.

    `machine`: the runner it is. It holds no App key: it asks the API for its runs' tokens (`run_github`), and its
    projects' control activities use the run-scoped credentials (`control`). `on_pools`: by project and build id, a
    version running here and its workers on each pool of its project.
    """

    clients: TemporalClients
    settings: Settings
    http: httpx.AsyncClient
    local: LocalRunner
    machine: Machine
    control: ControlCredentials
    run_github: RunGitHub | None = None
    on_pools: dict[tuple[str, str], tuple[ProjectWorkflows, WorkerStacks]] = field(default_factory=dict)

    def _project_workers(self, project: ProjectWorkflows) -> list[Worker]:
        """Return a project version's workflow worker and its control activities, on its runs' own credentials."""
        activities = factory_activities(
            self.settings, self.http, self.local, project, control=self.control, run_github=self.run_github
        )
        client = self.clients.of(project.project)
        return [*activity_workers(client, project, activities), workflow_worker(client, project)]

    def pools_of(self, project: ProjectWorkflows) -> list[ProjectWorkflows]:
        """Return the version on each pool of its project this runner serves now (`machine.slots`)."""
        machine = self.machine
        return [on_pool(project, key, machine) for key in machine.slots if pool_owner(key) == project.project]

    def serves(self, pool: str) -> bool:
        """Return whether every version of the pool's project running here has its workers on it."""
        found = [v for v in self.on_pools.values() if v[0].project == pool_owner(pool)]
        return all(stacks.running(on_pool(v, pool, self.machine)) for v, stacks in found)

    def failure(self, pool: str) -> str | None:
        """Return why a version of the pool's project has no workers on it, if its start or their end says."""
        found = [v for v in self.on_pools.values() if v[0].project == pool_owner(pool)]
        reasons = (stacks.failure(on_pool(v, pool, self.machine)) for v, stacks in found)
        return next((why for why in reasons if why is not None), None)

    def scripts_missing(self, pool: str) -> list[str]:
        """Return the secrets the `Script` steps of the pool's project's versions running here need and it lacks."""
        found = [v for v, _ in self.on_pools.values() if v.project == pool_owner(pool)]
        return missing_script_secrets((cls for v in found for cls in v.workflows), runner_secrets(pool))

    def secrets_missing(self, pool: str) -> list[str]:
        """Return the secrets the harness values of the pool's project's versions running here need and it lacks."""
        found = [v for v, _ in self.on_pools.values() if v.project == pool_owner(pool)]
        return lacked_secrets(needed_secrets(cls for v in found for cls in v.workflows), pool)

    def _pool_workers(self, project: ProjectWorkflows) -> list[Worker]:
        machine, pool = self.machine, project.pool.name
        slots = machine.slots.get(pool)
        if slots is None:
            log.info("pool_not_served", project=project.project, version=project.version, pool=pool)
            return []
        runner = project_runner(self.settings, project, self.local, self.run_github, machine)
        activities = factory_activities(
            self.settings,
            self.http,
            runner,
            project,
            slots=slots,
            machine_id=machine.id,
            on_usage=machine.on_usage,
            run_github=self.run_github,
            secrets=partial(runner_secrets, pool),  # the pool's env file over the shared `.env`
            logins=partial(held_login, pool),
        )
        return activity_workers(
            self.clients.of(project.project),
            project,
            activities,
            control=False,
            workspace_queue=runner.task_queue,
            pool_queue=runner_queue(pool),
            slots=slots,
            past_cap_queue=past_cap_queue(pool),
        )

    @asynccontextmanager
    async def run(self, project: ProjectWorkflows) -> AsyncGenerator[None]:
        """Run the workers of one project version until the context exits."""
        if not self.settings.temporal.jwt:  # a runner's JWT cannot register a namespace
            await register_namespace(self.clients, self.settings.temporal, project.project)
        async with AsyncExitStack() as stack:
            for worker in self._project_workers(project):
                await stack.enter_async_context(worker)
            if not project.built_in:  # the built-ins' start apart (`builtin_versions.py`)
                await self._run_pools(project, stack)
            yield

    async def _run_pools(self, project: ProjectWorkflows, stack: AsyncExitStack) -> None:
        """Run the version's workers on each pool of its project served here, until `stack` closes."""
        stacks, key = WorkerStacks(self.run_pool, key=pool_stack_key), stack_key(project)
        stack.push_async_callback(stacks.aclose)
        if not (pools := self.pools_of(project)):
            log.info("pool_not_served", project=project.project, version=project.version)
        for on_one in pools:
            await stacks.start(on_one)
        self.on_pools[key] = project, stacks  # `joined_pools.py` adds those of a pool joined later
        stack.callback(self.on_pools.pop, key, None)

    @asynccontextmanager
    async def run_pool(self, project: ProjectWorkflows) -> AsyncGenerator[None]:
        """Run the workers of the version's workspace activities on its pool alone until the context exits."""
        async with AsyncExitStack() as stack:
            for worker in self._pool_workers(project):
                await stack.enter_async_context(worker)
            yield

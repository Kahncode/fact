"""
The Temporal workers of one project version in this process, all of the version's build.

A runner (`Machine`: its id, and its slots and entry per pool it serves, by key `<project>/<pool>`) runs, for each
project version of its pools, the version's workflow worker on `wf-<project>` (with its `fact.hook`,
`hook_workflow.py`, and `fact.prepare_session`, `prepare_workflow.py`) and its control activities on the `control`
queue of the project's namespace, on the credentials of the run each acts for (`control`, `fact.worker.run_scope`),
whichever of the project's pools it serves; several runners of a project all poll them and Temporal gives each task to
one. It also runs the workspace activities of the versions on the pools it serves: a runner for the pool the version
names, as its entry runs it (`local`: the process's `LocalRunner`, `docker`: one with the version's images) whose
handles name the machine's queue `runner-<project>.<pool>-<machine id>`, every workspace activity on that queue and
`prepare_workspace` on the pool's `runner-<project>.<pool>` too, polled while a slot is free (`activity_workers.py`).
fact's built-in workflows served for a project (`ProjectWorkflows.built_in`, `builtin_versions.py`) are served as a
version of that project: their workflow worker on `builtin-<project>`, with `fire_schedule` (`fire_schedule.py`), and
their control activities (`run`), and, apart, their workspace activities on every pool of the project's (`run_pool`).
Every worker joins the version's deployment version (`deployments.py`), in the project's namespace (`namespaces.py`),
which the process registers before it serves the version when its Temporal access may (a runner connected without a
JWT: `fact dev`'s).
"""

from collections.abc import AsyncIterator, Mapping
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field
from functools import partial
from typing import cast

import httpx
from fact.core.activity_contract import machine_queue, past_cap_queue, runner_queue
from fact.core.logging import get_logger
from fact.core.pools import RunnerPoolSettings, keyed, pool_owner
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
from fact.worker.secrets import runner_secrets
from fact.worker.slots import Slots
from fact.worker.usage_watch import OnUsage
from fact.worker.version_activities import ControlCredentials, factory_activities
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
    `missing_secrets`: by pool, the secret names its project's harnesses reference that this runner lacks, from the
    last load of its version (`fact.worker.secrets.check_secrets`), which its heartbeat carries; names only.
    `images`: by project and build id, the sandbox images built since for a version loaded while its pool ran `local`.
    """

    id: str
    slots: Mapping[str, Slots]
    on_usage: OnUsage | None = None
    pools: Mapping[str, RunnerPool] = field(default_factory=dict)
    missing_secrets: dict[str, list[str]] = field(default_factory=dict)
    images: dict[tuple[str, str], Mapping[str, str]] = field(default_factory=dict)


@dataclass(frozen=True)
class VersionWorkers:
    """
    What every version's workers share in this process: the Temporal clients (one per namespace), the API client, GitHub.

    `machine`: the runner it is. It holds no App key: it asks the API for its runs' tokens (`run_github`), and its
    projects' control activities use the run-scoped credentials (`control`).
    """

    clients: TemporalClients
    settings: Settings
    http: httpx.AsyncClient
    local: LocalRunner
    machine: Machine
    control: ControlCredentials
    run_github: RunGitHub | None = None

    def _workers(self, project: ProjectWorkflows) -> list[Worker]:
        if project.built_in:  # its pools' workers are apart, one stack per pool (`run_pool`)
            return self._project_workers(project)
        return [*self._project_workers(project), *self._pool_workers(project)]

    def _project_workers(self, project: ProjectWorkflows) -> list[Worker]:
        """Return a project version's workflow worker and its control activities, on its runs' own credentials."""
        activities = factory_activities(
            self.settings, self.http, self.local, project, control=self.control, run_github=self.run_github
        )
        client = self.clients.of(project.project)
        return [*activity_workers(client, project, activities), workflow_worker(client, project)]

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
            on_usage=machine.on_usage,
            run_github=self.run_github,
            secrets=partial(runner_secrets, pool),  # the pool's env file over the shared `.env`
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
    async def run(self, project: ProjectWorkflows) -> AsyncIterator[None]:
        """Run the workers of one project version until the context exits."""
        if not self.settings.temporal.jwt:  # a runner's JWT cannot register a namespace
            await register_namespace(self.clients, self.settings.temporal, project.project)
        async with AsyncExitStack() as stack:
            for worker in self._workers(project):
                await stack.enter_async_context(worker)
            yield

    @asynccontextmanager
    async def run_pool(self, project: ProjectWorkflows) -> AsyncIterator[None]:
        """Run the workers of the version's workspace activities on its pool alone until the context exits."""
        async with AsyncExitStack() as stack:
            for worker in self._pool_workers(project):
                await stack.enter_async_context(worker)
            yield

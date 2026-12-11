"""
The Temporal workers of one project version in this process, by its role, all of the version's build.

The control worker (`VersionWorkers.machine` None) runs each version's workflow worker (its workflows and its
`fact.hook` workflow, `hook_workflow.py`) and its control activities. A
runner (`Machine`: its id, and its slots and entry per pool it serves, by key `<project>/<pool>`) runs the workspace
activities of the versions on the pools it serves: a runner for the pool the version names, as its entry runs it
(`local`: the process's `LocalRunner`, `docker`: one with the version's images) whose handles name the machine's queue
`runner-<project>.<pool>-<machine id>`, every workspace activity on that queue and `prepare_workspace` on the pool's
`runner-<project>.<pool>` too, polled while a slot is free
(`activity_workers.py`). The factory project's version is served on every pool the runner serves,
not only its own: an AI edit, a factory run, runs on its subject project's pool. Every worker joins the version's
deployment version (`deployments.py`), in the version's project's namespace (`namespaces.py`: the factory's for
`_factory`), which the control worker registers before it serves the version.
"""

from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field, replace
from functools import partial

import httpx
from fact.core.activity_contract import machine_queue, past_cap_queue, runner_queue
from fact.core.claude_usage import ClaudeUsage
from fact.core.factory_project import is_factory
from fact.core.github import GitHubApp
from fact.core.logging import get_logger
from fact.core.pools import RunnerPoolSettings, keyed, pool_owner
from fact.core.runner_settings import RunnerPool
from fact.core.settings import Settings
from fact.sdk.check_workflows import workflow_name
from fact.sdk.experiments import ExperimentsInterceptor
from fact.worker.activity_workers import activity_workers
from fact.worker.deployments import deployment_config
from fact.worker.hook_workflow import hook_workflow
from fact.worker.loader import ProjectWorkflows, sandbox_runner
from fact.worker.namespaces import TemporalClients, register_namespace
from fact.worker.run_github import RunGitHub
from fact.worker.runners import DockerRunner, LocalRunner, Runner
from fact.worker.secrets import runner_secrets
from fact.worker.slots import Slots
from fact.worker.version_activities import ControlCredentials, factory_activities
from temporalio.client import Client
from temporalio.worker import Worker


def workflow_worker(client: Client, project: ProjectWorkflows) -> Worker:
    """Return the version's workflow worker: its workflows and its `fact.hook` workflow (`hook_workflow.py`)."""
    names = [workflow_name(cls) for cls in project.workflows]
    hooks = hook_workflow(project.project, project.version, project.hooks, names)
    return Worker(
        client,
        task_queue=project.task_queue,
        workflows=[*project.workflows, hooks],
        workflow_runner=sandbox_runner(),
        deployment_config=deployment_config(project),
        interceptors=[ExperimentsInterceptor()],  # every activity call carries the run's experiments
    )


log = get_logger(__name__)


def served_pool(key: str) -> RunnerPoolSettings:
    """Return a pool a runner serves, by key, as a version runs on it: its name alone (its settings are its project's)."""
    return keyed(pool_owner(key), RunnerPoolSettings(name=key.rpartition("/")[2]))


def project_runner(
    settings: Settings, project: ProjectWorkflows, local: LocalRunner, github: RunGitHub | None, machine: str
) -> Runner:
    """Return the runner of a project version on `machine`: as its entry runs the pool, `docker` with images, else `local`."""
    run = project.run_as
    if run.type == "docker":
        queue = machine_queue(run.name, machine)
        return DockerRunner(
            settings, project.sandbox_images, run, remote_url=local.remote_url, github=github, task_queue=queue
        )
    return local.on_pool(run.name, machine)


@dataclass(frozen=True)
class Machine:
    """
    A runner: its machine id and its slots on each pool it serves, by key (a pool it does not serve is not in `slots`).

    `pools`: the entry of each pool it serves, by key: how it runs it (`fact.core.runner_settings.RunnerPool`).
    `on_usage`: what an agent step calls with the windows it saw (`fact.worker.capacity.Advertiser.after_step`).
    `missing_secrets`: by pool, the secret names its project's harnesses reference that this runner lacks, from the
    last load of its version (`fact.worker.secrets.check_secrets`), which its heartbeat carries; names only.
    """

    id: str
    slots: Mapping[str, Slots]
    on_usage: Callable[[ClaudeUsage], Awaitable[None]] | None = None
    pools: Mapping[str, RunnerPool] = field(default_factory=dict)
    missing_secrets: dict[str, list[str]] = field(default_factory=dict)


@dataclass(frozen=True)
class VersionWorkers:
    """
    What every version's workers share in this process: the Temporal clients (one per namespace), the API client, GitHub.

    `machine` None: the control worker, with the GitHub App (`github`), which the factory project's control activities
    use, and the run-scoped credentials every project's version's control activities use instead (`control`); else
    the runner it is, which holds no App key and asks the API for its runs' tokens (`run_github`).
    """

    clients: TemporalClients
    settings: Settings
    http: httpx.AsyncClient
    local: LocalRunner
    github: GitHubApp | None
    machine: Machine | None = None
    run_github: RunGitHub | None = None
    control: ControlCredentials | None = None

    def _workers(self, project: ProjectWorkflows) -> list[Worker]:
        if self.machine is None:
            control = None if is_factory(project.project) else self.control  # the factory's own code keeps the App
            activities = factory_activities(self.settings, self.http, self.local, self.github, project, control=control)
            client = self.clients.of(project.project)
            return [*activity_workers(client, project, activities), workflow_worker(client, project)]
        if is_factory(project.project):  # AI edit runs on its subject project's pool: the factory serves every one
            return [w for p in self._pools(project) for w in self._pool_workers(p)]
        return self._pool_workers(project)

    def _pools(self, project: ProjectWorkflows) -> list[ProjectWorkflows]:
        """Return the factory project's version on each pool this runner serves (`machine.slots`) that runs a queue."""
        machine = self.machine
        if machine is None:
            return [project]
        found: list[ProjectWorkflows] = []
        for name in machine.slots:
            pool = project.pool if name == project.pool.name else served_pool(name)
            found.append(replace(project, pool=pool, run=machine.pools.get(name)))
        return found

    def _pool_workers(self, project: ProjectWorkflows) -> list[Worker]:
        machine = self.machine
        if machine is None:
            return []
        pool = project.pool.name
        slots = machine.slots.get(pool)
        if slots is None:
            log.info("pool_not_served", project=project.project, version=project.version, pool=pool)
            return []
        runner = project_runner(self.settings, project, self.local, self.run_github, machine.id)
        activities = factory_activities(
            self.settings,
            self.http,
            runner,
            self.github,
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
        """Run the workers of one project version this process's role runs until the context exits."""
        if self.machine is None:  # the control worker: a runner's JWT cannot register a namespace
            await register_namespace(self.clients, self.settings.temporal, project.project)
        async with AsyncExitStack() as stack:
            for worker in self._workers(project):
                await stack.enter_async_context(worker)
            yield

"""
The Temporal workers of one project version in this process, by its role, all of the version's build.

The control worker (`VersionWorkers.machine` None) runs each version's workflow worker and its control activities. A
runner (`Machine`: its id, and its slots and settings per pool it serves, by key `<project>/<pool>`) runs the workspace
activities of the versions on the pools it serves: a runner for the pool the version names (`local`: the process's
`LocalRunner`, `docker`: one with the version's images) whose handles name the machine's queue
`runner-<project>.<pool>-<machine id>`, every workspace activity on that queue and `prepare_workspace` on the pool's
`runner-<project>.<pool>` too, polled while a slot is free
(`activity_workers.py`). The factory project's version is served on every pool the runner serves (but a `github` one),
not only its own: an AI edit, a factory run, runs on its subject project's pool. Every worker joins the version's
deployment version (`deployments.py`).
"""

from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field, replace

import httpx
from fact.core.activity_contract import machine_queue, past_cap_queue, runner_queue
from fact.core.claude_usage import ClaudeUsage
from fact.core.factory_project import is_factory
from fact.core.github import GitHubApp
from fact.core.logging import get_logger
from fact.core.pools import RUNNER_POOLS, RunnerPoolSettings
from fact.core.secrets import held_from_settings
from fact.core.settings import Settings
from fact.sdk.experiments import ExperimentsInterceptor
from fact.worker.activities.agent import AgentActivities, Secrets
from fact.worker.activities.answer_wait import AnswerWaitActivities
from fact.worker.activities.apply_proposal import ApplyProposalActivities
from fact.worker.activities.change_set import ChangeSetActivities
from fact.worker.activities.ci import CIActivities
from fact.worker.activities.classify import ClassifyActivities
from fact.worker.activities.control import ControlActivities
from fact.worker.activities.conversation import ConversationActivities
from fact.worker.activities.cost_comment import CostCommentActivities
from fact.worker.activities.describe import DescribeActivities
from fact.worker.activities.follow_ups import FollowUpActivities
from fact.worker.activities.gates import GateActivities
from fact.worker.activities.github_runner import GitHubRunnerActivities
from fact.worker.activities.handoff import HandoffActivities
from fact.worker.activities.merge import MergeActivities
from fact.worker.activities.notify import NotifyActivities
from fact.worker.activities.onboarding import OnboardingActivities
from fact.worker.activities.plan_pr import PlanPRActivities
from fact.worker.activities.push import PushActivities
from fact.worker.activities.review_wait import ReviewWaitActivities
from fact.worker.activities.script import ScriptActivities
from fact.worker.activities.sessions import SessionActivities
from fact.worker.activities.shell import ShellActivities
from fact.worker.activities.task_status import TaskStatusActivities
from fact.worker.activities.workspace import WorkspaceActivities
from fact.worker.activity_workers import Activity, activity_workers
from fact.worker.deployments import deployment_config
from fact.worker.loader import ProjectWorkflows, sandbox_runner
from fact.worker.registry import ApiRegistry, Registry
from fact.worker.reporting import StepReporter
from fact.worker.run_github import RunGitHub
from fact.worker.runners import DockerRunner, LocalRunner, Runner
from fact.worker.secrets import runner_secrets
from fact.worker.slots import Slots
from temporalio.client import Client
from temporalio.worker import Worker


def workflow_worker(client: Client, project: ProjectWorkflows) -> Worker:
    return Worker(
        client,
        task_queue=project.task_queue,
        workflows=list(project.workflows),
        workflow_runner=sandbox_runner(),
        deployment_config=deployment_config(project),
        interceptors=[ExperimentsInterceptor()],  # every activity call carries the run's experiments
    )


log = get_logger(__name__)


def project_runner(
    settings: Settings, project: ProjectWorkflows, local: LocalRunner, github: RunGitHub | None, machine: str
) -> Runner:
    """Return the runner of a project version on `machine`: `local` as the process's runner, `docker` with images."""
    pool = project.pool
    if pool.type == "docker":
        queue = machine_queue(pool.name, machine)
        return DockerRunner(
            settings, project.sandbox_images, pool, remote_url=local.remote_url, github=github, task_queue=queue
        )
    return local.on_pool(pool.name, machine)


def _control_activities(
    settings: Settings, http: httpx.AsyncClient, project: ProjectWorkflows | None
) -> ControlActivities:
    """Return the control activities of a project version: its runs record its home SHA and config version."""
    if project is None:
        return ControlActivities(settings.api_url, http)
    return ControlActivities(settings.api_url, http, home_sha=project.home_sha, config_version=project.config_version)


def factory_activities(  # noqa: PLR0913 - what one version's activities are built from
    settings: Settings,
    http: httpx.AsyncClient,
    runner: Runner,
    github: GitHubApp | None,
    project: ProjectWorkflows | None = None,
    *,
    slots: Slots | None = None,
    on_usage: Callable[[ClaudeUsage], Awaitable[None]] | None = None,
    run_github: RunGitHub | None = None,
    registry: Registry | None = None,
    secrets: Secrets = runner_secrets,
    held: Mapping[str, str] | None = None,
) -> list[Activity]:
    """
    Every activity a project version's workers register; `activity_workers` puts each on the queue of its spec's zone.

    `project` is that version: its `default_sandbox` serves a workflow naming no sandbox. `slots`: the runner's on the
    version's pool, which `prepare_workspace` claims and `teardown_workspace` frees. `on_usage`: the runner's
    `Advertiser.after_step`, which each agent step hands the windows it saw. `github` is the App the control
    activities use (the control worker's); `run_github` the runner's GitHub through the API, which the push asks its
    write token of. `registry`: where `classify_signals` reads projects (default: the API's, a runner's when `slots`).
    `secrets`: the pool's environment the harnesses' secrets are filled from (default: the runner's `.env` and
    environment; a GitHub runners job's, the project's Actions secrets).
    What the activities upload is scrubbed of the secrets the settings hold, `held` (a GitHub job's run token) and
    every token `run_github` gave.
    """
    default_sandbox = project.default_sandbox if project else None
    own = held_from_settings(settings) | dict(held or {})

    def runner_held() -> dict[str, str]:
        return own | (run_github.held() if run_github is not None else {})

    reporter = StepReporter(settings.api_url, http, log_dir=settings.data_dir / "step-logs", held=runner_held)
    workspace = WorkspaceActivities(runner, reporter, default_sandbox, slots)
    agent = AgentActivities(reporter, runner, on_usage, secrets=secrets)
    sessions = SessionActivities(runner, reporter)
    change_set = ChangeSetActivities(github, reporter)
    control = _control_activities(settings, http, project)
    checkouts = {project.project: project.checkout} if project else {}  # for a project registered without a path
    follow_ups = FollowUpActivities(reporter, settings, http, checkouts=checkouts)
    gates = GateActivities(settings.api_url, http)
    conversation = ConversationActivities(github, settings.api_url, http)
    shell = ShellActivities(runner, reporter)
    push = PushActivities(runner, run_github, reporter, held=runner_held)  # no push may carry them
    plan_pr = PlanPRActivities(github, reporter)
    registry = registry or ApiRegistry(http, settings.api_url, runner=slots is not None)  # a runner: its pool's
    onboarding = OnboardingActivities(github, reporter, settings.api_url, http)
    github_runner = GitHubRunnerActivities(github, settings.api_url, http, project.home_sha if project else None)
    return [
        workspace.prepare_workspace,
        workspace.teardown_workspace,
        workspace.sync_base,
        push.push_branch,
        push.checkpoint,
        push.land_plan,
        push.branch_heads,
        push.worktree_states,
        push.workspace_changed,
        shell.shell_step,
        shell.fact_dir_changed,
        ScriptActivities(runner, reporter).script_step,
        agent.agent_step,
        sessions.save_session,
        sessions.restore_session,
        DescribeActivities(runner).describe_change_set,
        change_set.open_change_set,
        change_set.label_change_set,
        CostCommentActivities(github, settings.api_url, http).post_cost_comment,
        CIActivities(github, reporter).wait_for_ci,
        ReviewWaitActivities(github).wait_for_review,
        conversation.collect_comments,
        conversation.post_replies,
        conversation.post_comment,
        conversation.request_review,
        conversation.app_slug,
        AnswerWaitActivities(github).wait_for_answer,
        MergeActivities(github).merge_change_set,
        plan_pr.open_plan_pr,
        plan_pr.merge_plan_pr,
        control.record_run_started,
        control.record_run_slot,
        control.record_run_finished,
        control.record_output,
        control.record_message,
        control.record_step_outcome,
        TaskStatusActivities(settings, http, checkouts=checkouts).report_status,
        ApplyProposalActivities(settings, http, checkouts=checkouts).apply_proposal,
        follow_ups.file_follow_ups,
        follow_ups.read_open_tasks,
        ClassifyActivities(github, settings, registry, checkouts).classify_signals,
        gates.record_gate_opened,
        gates.record_gate_answered,
        NotifyActivities(settings.api_url, http).notify,
        HandoffActivities(settings.api_url, http).write_handoff,
        onboarding.detect_home,
        onboarding.seed_home,
        onboarding.activate_project,
        onboarding.repository_setup,
        github_runner.dispatch_github_runner,
        github_runner.cancel_github_runner,
    ]


@dataclass(frozen=True)
class Machine:
    """
    A runner: its machine id and its slots on each pool it serves, by key (a pool it does not serve is not in `slots`).

    `pools`: the settings of each pool it serves, keyed (`fact.core.pools.keyed`), as the API gave them.
    `on_usage`: what an agent step calls with the windows it saw (`fact.worker.capacity.Advertiser.after_step`).
    """

    id: str
    slots: Mapping[str, Slots]
    on_usage: Callable[[ClaudeUsage], Awaitable[None]] | None = None
    pools: Mapping[str, RunnerPoolSettings] = field(default_factory=dict)


@dataclass(frozen=True)
class VersionWorkers:
    """
    What every version's workers share in this process: the Temporal client, the API client, GitHub.

    `machine` None: the control worker, with the GitHub App (`github`); else the runner it is, which holds no App
    key and asks the API for its runs' tokens (`run_github`).
    """

    client: Client
    settings: Settings
    http: httpx.AsyncClient
    local: LocalRunner
    github: GitHubApp | None
    machine: Machine | None = None
    run_github: RunGitHub | None = None

    def _workers(self, project: ProjectWorkflows) -> list[Worker]:
        if self.machine is None:
            activities = factory_activities(self.settings, self.http, self.local, self.github, project)
            return [*activity_workers(self.client, project, activities), workflow_worker(self.client, project)]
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
            pool = project.pool if name == project.pool.name else machine.pools.get(name)
            if pool is None or pool.type not in RUNNER_POOLS:  # a `github` pool's job loads its own version
                continue
            found.append(replace(project, pool=pool))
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
        )
        return activity_workers(
            self.client,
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
        async with AsyncExitStack() as stack:
            for worker in self._workers(project):
                await stack.enter_async_context(worker)
            yield

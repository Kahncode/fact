"""
The Temporal workers of one project version: its workflow worker and the activity workers of the same build.

Each version (`loader.ProjectWorkflows`) gets a runner for the runner pool it names (`local`: the process's
`LocalRunner` on that pool, `docker`: one with the version's images) and every factory activity (`factory_activities`),
put on the queue of its spec's zone (`activity_workers.py`; the workspace ones on the pool's `runner-<pool>`), all
under the version's deployment version (`deployments.py`). So the worker polls the queues of the pools its projects use.
"""

from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass

import httpx
from fact.core.github import GitHubApp
from fact.core.settings import Settings
from fact.sdk.experiments import ExperimentsInterceptor
from fact.worker.activities.agent import AgentActivities
from fact.worker.activities.answer_wait import AnswerWaitActivities
from fact.worker.activities.change_set import ChangeSetActivities
from fact.worker.activities.ci import CIActivities
from fact.worker.activities.classify import ClassifyActivities
from fact.worker.activities.control import ControlActivities
from fact.worker.activities.conversation import ConversationActivities
from fact.worker.activities.cost_comment import CostCommentActivities
from fact.worker.activities.describe import DescribeActivities
from fact.worker.activities.gates import GateActivities
from fact.worker.activities.handoff import HandoffActivities
from fact.worker.activities.merge import MergeActivities
from fact.worker.activities.notify import NotifyActivities
from fact.worker.activities.push import PushActivities
from fact.worker.activities.review_wait import ReviewWaitActivities
from fact.worker.activities.script import ScriptActivities
from fact.worker.activities.shell import ShellActivities
from fact.worker.activities.task_done import TaskDoneActivities
from fact.worker.activities.task_status import TaskStatusActivities
from fact.worker.activities.workspace import WorkspaceActivities
from fact.worker.activity_workers import Activity, activity_workers
from fact.worker.deployments import deployment_config
from fact.worker.harnesses import ClaudeCodeHarness
from fact.worker.loader import ProjectWorkflows, sandbox_runner
from fact.worker.registry import ApiRegistry
from fact.worker.reporting import StepReporter
from fact.worker.runners import DockerRunner, LocalRunner, Runner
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


def project_runner(
    settings: Settings, project: ProjectWorkflows, local: LocalRunner, github: GitHubApp | None
) -> Runner:
    """Return the runner of a project version on its pool's queue: `local` as the process's runner, `docker` with images."""
    if project.pool.kind == "docker":
        return DockerRunner(settings, project.sandbox_images, project.pool, remote_url=local.remote_url, github=github)
    return local.on_pool(project.pool.name)


def _control_activities(
    settings: Settings, http: httpx.AsyncClient, project: ProjectWorkflows | None
) -> ControlActivities:
    """Return the control activities of a project version: its runs record its home SHA and config version."""
    if project is None:
        return ControlActivities(settings.api_url, http)
    return ControlActivities(settings.api_url, http, home_sha=project.home_sha, config_version=project.config_version)


def factory_activities(
    settings: Settings,
    http: httpx.AsyncClient,
    runner: Runner,
    github: GitHubApp | None,
    project: ProjectWorkflows | None = None,
) -> list[Activity]:
    """
    Every activity a project version's workers register; `activity_workers` puts each on the queue of its spec's zone.

    `project` is that version: its `default_sandbox` serves a workflow naming no sandbox.
    """
    default_sandbox = project.default_sandbox if project else None
    reporter = StepReporter(settings.api_url, http, log_dir=settings.data_dir / "step-logs")
    workspace = WorkspaceActivities(runner, reporter, default_sandbox)
    token = settings.claude_code_oauth_token
    harness = ClaudeCodeHarness(runner, oauth_token=token.get_secret_value() if token else None)
    agent = AgentActivities({harness.name: harness}, reporter, runner)
    change_set = ChangeSetActivities(github, reporter)
    control = _control_activities(settings, http, project)
    checkouts = {project.project: project.checkout} if project else {}  # for a project registered without a path
    gates = GateActivities(settings.api_url, http)
    conversation = ConversationActivities(github)
    shell = ShellActivities(runner, reporter)
    push = PushActivities(runner, github, reporter)
    return [
        workspace.prepare_workspace,
        workspace.teardown_workspace,
        workspace.sync_base,
        push.push_branch,
        push.checkpoint,
        TaskDoneActivities(runner).mark_task_done,
        shell.shell_step,
        shell.fact_dir_changed,
        ScriptActivities(runner, reporter).script_step,
        agent.agent_step,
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
        control.record_run_started,
        control.record_run_waiting,
        control.record_run_slot,
        control.record_run_finished,
        control.record_output,
        control.record_step_outcome,
        TaskStatusActivities(settings, http, checkouts=checkouts).report_status,
        ClassifyActivities(runner, settings, ApiRegistry(http, settings.api_url), checkouts).classify_signals,
        gates.record_gate_opened,
        gates.record_gate_answered,
        NotifyActivities(settings.api_url, http).notify,
        HandoffActivities(settings.api_url, http).write_handoff,
    ]


def _project_workers(
    client: Client,
    project: ProjectWorkflows,
    activities: list[Activity],
    runner: Runner,
) -> list[Worker]:
    workers = activity_workers(client, project, activities, workspace_queue=runner.task_queue)
    return [*workers, workflow_worker(client, project)]


@dataclass(frozen=True)
class VersionWorkers:
    """What every version's workers share in this process: the Temporal client, the API client, the GitHub App."""

    client: Client
    settings: Settings
    http: httpx.AsyncClient
    local: LocalRunner
    github: GitHubApp | None

    @asynccontextmanager
    async def run(self, project: ProjectWorkflows) -> AsyncIterator[None]:
        """Run one project version's workflow worker and its activity workers until the context exits."""
        project_run = project_runner(self.settings, project, self.local, self.github)
        activities = factory_activities(self.settings, self.http, project_run, self.github, project)
        async with AsyncExitStack() as stack:
            for worker in _project_workers(self.client, project, activities, project_run):
                await stack.enter_async_context(worker)
            yield

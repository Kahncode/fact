"""
Every activity one project version's workers register (`factory_activities`), each on its spec's zone's queue.

The control activities of a project's version run on that run's credentials (`control`, `ControlCredentials`: the
run-scoped API client and GitHub access of `fact.worker.run_scope`), never the GitHub App key or the runner's own
credential (`docs/spec/project-isolation.md`, A project's control activities use the project's credentials). A `github`
pool's dispatch (`dispatch_github_runner`, `cancel_github_runner`) asks the API's `github-job` routes with the run's
own token, and the API dispatches with its App and records the dispatch a GitHub runners job's OIDC exchange trusts
(`fact.api.github_jobs`) itself, so a run's own credential never writes it (`fact.api.routers.runner_github_jobs`). The
one control activity that acts for no run is the built-in workflows' `fire_scheduled_task`: it sends the runner's pool
tokens (`fire_schedule.py`).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import httpx
from fact.core.github import GitHubAccess
from fact.core.held_secrets import held_from_settings
from fact.core.settings import Settings
from fact.worker.activities.agent import AgentActivities, Secrets
from fact.worker.activities.answer_wait import AnswerWaitActivities
from fact.worker.activities.apply_proposal import ApplyProposalActivities
from fact.worker.activities.attached_files import AttachedFileActivities
from fact.worker.activities.change_set import ChangeSetActivities
from fact.worker.activities.chat_access import ChatAccessActivities
from fact.worker.activities.chat_files import ChatFileActivities
from fact.worker.activities.ci import CIActivities
from fact.worker.activities.ci_rerun import CIRerunActivities
from fact.worker.activities.classify import ClassifyActivities
from fact.worker.activities.control import ControlActivities
from fact.worker.activities.conversation import ConversationActivities
from fact.worker.activities.describe import DescribeActivities
from fact.worker.activities.experiments import ExperimentActivities
from fact.worker.activities.fact_docs import FactDocsActivities
from fact.worker.activities.failure_logs import FailureLogActivities
from fact.worker.activities.follow_ups import FollowUpActivities
from fact.worker.activities.gates import GateActivities
from fact.worker.activities.github_runner import ApiGitHubJobs, GitHubRunnerActivities
from fact.worker.activities.handoff import HandoffActivities
from fact.worker.activities.machine import MachineActivities
from fact.worker.activities.merge import MergeActivities
from fact.worker.activities.notify import NotifyActivities
from fact.worker.activities.plan_pr import PlanPRActivities
from fact.worker.activities.prepared import PreparedActivities
from fact.worker.activities.push import PushActivities
from fact.worker.activities.result import ResultActivities
from fact.worker.activities.results_files import ResultsFileActivities
from fact.worker.activities.review_wait import ReviewWaitActivities
from fact.worker.activities.scoring import CheckoutActivities, ScoringActivities
from fact.worker.activities.script import ScriptActivities
from fact.worker.activities.sessions import SessionActivities
from fact.worker.activities.shell import ShellActivities
from fact.worker.activities.steering import SteeringActivities
from fact.worker.activities.task_status import TaskStatusActivities
from fact.worker.activities.workspace import WorkspaceActivities
from fact.worker.activity_workers import Activity
from fact.worker.chat_tokens import ChatTokens
from fact.worker.fire_schedule import FireActivities
from fact.worker.loader import ProjectWorkflows
from fact.worker.registry import Registry, StaticRegistry
from fact.worker.reporting import StepReporter
from fact.worker.run_github import RunGitHub
from fact.worker.run_scope import for_merge
from fact.worker.runners import Runner
from fact.worker.secrets import MACHINE_LOGINS, Logins, runner_secrets
from fact.worker.slots import Slots
from fact.worker.usage_watch import OnUsage


@dataclass(frozen=True)
class ControlCredentials:
    """A project version's control activities' credentials: the acting run's API client and GitHub access."""

    http: httpx.AsyncClient  # `fact.worker.run_scope.run_http`
    github: GitHubAccess | None  # `RunScopedGitHub`; None while the API has no GitHub App
    run_github: RunGitHub | None = None  # what gives its GitHub tokens: scrubbed from uploads like a runner's


@dataclass(frozen=True)
class _Control:
    """What one version's control activities are built from."""

    settings: Settings
    http: httpx.AsyncClient
    github: GitHubAccess | None
    reporter: StepReporter
    registry: Registry
    checkouts: Mapping[str, Path]
    project: ProjectWorkflows | None


def _record_activities(c: _Control) -> ControlActivities:
    """Return the control activities of a project version: its runs record its home SHA and config version."""
    if c.project is None:
        return ControlActivities(c.settings.api_url, c.http)
    project = c.project
    return ControlActivities(
        c.settings.api_url,
        c.http,
        home_sha=project.home_sha,
        config_version=project.config_version,
        home_clone=None if project.built_in else project.home_clone,
    )


def _control_activities(c: _Control) -> list[Activity]:
    """Return every control activity of a project's version but the `github` pool's dispatch."""
    settings, http, github, reporter = c.settings, c.http, c.github, c.reporter
    change_set, control = ChangeSetActivities(github, reporter, settings.api_url, http), _record_activities(c)
    follow_ups = FollowUpActivities(reporter, settings, http, c.registry, c.checkouts, github=github)
    gates, conversation = GateActivities(settings.api_url, http), ConversationActivities(github, settings.api_url, http)
    plan_pr = PlanPRActivities(for_merge(github), reporter)
    scoring = ScoringActivities(settings.api_url, http)
    experiments = ExperimentActivities(settings.api_url, http)
    tasks = {"registry": c.registry, "checkouts": c.checkouts, "github": github}
    proposals = ApplyProposalActivities(settings, http, **tasks)
    return [
        change_set.open_change_set,
        change_set.label_change_set,
        change_set.update_change_set,
        CIActivities(github, reporter).wait_for_ci,
        CIRerunActivities(github, reporter).rerun_ci,
        ReviewWaitActivities(github).wait_for_review,
        conversation.collect_comments,
        conversation.post_replies,
        conversation.post_comment,
        conversation.request_review,
        conversation.app_slug,
        AnswerWaitActivities(github).wait_for_answer,
        MergeActivities(for_merge(github), reporter).merge_change_set,
        plan_pr.open_plan_pr,
        plan_pr.merge_plan_pr,
        control.record_run_started,
        control.record_run_slot,
        control.read_pool_hold,
        control.pause_misconfigured_pool,
        control.record_run_finished,
        control.record_output,
        control.record_message,
        control.record_step_outcome,
        control.record_step_instructions,
        TaskStatusActivities(settings, http, **tasks).report_status,
        proposals.apply_proposal,
        proposals.read_started_tasks,
        follow_ups.file_follow_ups,
        follow_ups.read_open_tasks,
        ClassifyActivities(github, settings, c.registry, c.checkouts).classify_signals,
        gates.record_gate_opened,
        gates.record_gate_answered,
        NotifyActivities(settings.api_url, http).notify,
        HandoffActivities(settings.api_url, http).write_handoff,
        scoring.read_score_targets,
        scoring.record_scores,
        experiments.record_exposure,
        experiments.read_experiment,
        experiments.read_comparison,
    ]


def _workspace_activities(
    runner: Runner, reporter: StepReporter, default_sandbox: str | None, slots: Slots | None, extra: dict
) -> list[Activity]:
    """Return every workspace activity of a version (`extra`: `on_usage`, `secrets`, `logins`, the push's GitHub and held, settings, http)."""
    workspace = WorkspaceActivities(runner, reporter, default_sandbox, slots)
    held = {"secrets": extra["secrets"], "logins": extra["logins"]}  # what the pool supplies
    agent = AgentActivities(reporter, runner, extra["on_usage"], base_root=extra["base_root"], **held)
    machine = MachineActivities(runner, **held)
    sessions, shell = SessionActivities(runner, reporter), ShellActivities(runner, reporter)
    steering = SteeringActivities(runner)
    prepared = PreparedActivities(runner, extra["settings"], agent, default_sandbox=default_sandbox, **held)
    push = PushActivities(runner, extra["run_github"], reporter, held=extra["held"])  # no push may carry them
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
        ScriptActivities(runner, reporter, extra["secrets"]).script_step,
        agent.agent_step,
        machine.has_secret,
        machine.can_use_harness,
        steering.deliver_steering,
        steering.steering_delivered,
        sessions.save_session,
        sessions.restore_session,
        AttachedFileActivities(runner, reporter).place_attached,
        ChatAccessActivities(runner, extra["chat_tokens"]).place_chat_access,
        ChatFileActivities(runner, reporter).store_chat_files,
        prepared.prepare_chat,
        prepared.prepare_agent,
        prepared.discard_prepared,
        DescribeActivities(runner, extra["base_root"]).describe_change_set,
        FailureLogActivities(runner, reporter).write_failure_logs,
        ResultsFileActivities(runner, extra["settings"].api_url, extra["http"]).write_results,
        FactDocsActivities(runner).write_fact_docs,
        ResultActivities(runner, reporter, extra["held"]).store_result,  # no stored commit may carry them
        CheckoutActivities(runner, reporter).checkout_result,
    ]


def _dispatch_activities(c: _Control) -> list[Activity]:
    """Return a `github` pool's dispatch and cancel, which ask the API with the run's own token."""
    jobs = ApiGitHubJobs(c.settings.api_url, c.http)
    dispatch = GitHubRunnerActivities(jobs, c.project.home_sha if c.project else None)
    return [dispatch.dispatch_github_runner, dispatch.cancel_github_runner]


def factory_activities(  # noqa: PLR0913 - what one version's activities are built from
    settings: Settings,
    http: httpx.AsyncClient,
    runner: Runner,
    project: ProjectWorkflows | None = None,
    *,
    slots: Slots | None = None,
    on_usage: OnUsage | None = None,
    run_github: RunGitHub | None = None,
    secrets: Secrets = runner_secrets,
    logins: Logins = MACHINE_LOGINS,
    held: Mapping[str, str] | None = None,
    control: ControlCredentials | None = None,
    machine_id: str | None = None,
) -> list[Activity]:
    """
    Every activity a project version's workers register; `activity_workers` puts each on the queue of its spec's zone.

    `project` is that version: its `default_sandbox` serves a workflow naming no sandbox. `slots`: the runner's on the
    version's pool, which `prepare_workspace` claims and `teardown_workspace` frees. `on_usage`: the runner's
    `Advertiser.after_step`, which each agent step hands the windows it saw. `control`: the run-scoped credentials of
    the control activities (the module's docstring); None: the workspace activities alone. `http`: the process's
    credential, which the workspace activities report with. `run_github`: the runner's GitHub through the API, which the
    push asks its write token of. `secrets`: the pool's environment the harnesses' and scripts' secrets are filled from (default:
    the runner's `.env` and environment; a GitHub runners job's, the project's Actions secrets). `logins`: which login
    files the runner home holds for it. `machine_id`: the machine its workspace steps run on, recorded with each (None:
    the control activities' steps, on none). What the activities upload is scrubbed of the secrets the settings hold,
    `held` (a GitHub job's run token) and every token `run_github` (and `control.run_github`) gave, and of its chats' tokens.
    """
    own = held_from_settings(settings) | dict(held or {})
    chat_tokens = ChatTokens(http, settings.api_url)
    github_givers = (run_github, control.run_github if control else None)
    givers = [chat_tokens, *(g for g in github_givers if g is not None)]

    def runner_held() -> dict[str, str]:
        return own | {name: value for giver in givers for name, value in giver.held().items()}

    def reporter_on(client: httpx.AsyncClient) -> StepReporter:
        return StepReporter(
            settings.api_url,
            client,
            log_dir=settings.data_dir / "step-logs",
            held=runner_held,
            machine_id=machine_id,
        )

    default_sandbox = project.default_sandbox if project else None
    extra: dict = {
        "chat_tokens": chat_tokens,
        "on_usage": on_usage,
        "secrets": secrets,
        "logins": logins,
        "run_github": run_github,
        "held": runner_held,
    }
    extra |= {"settings": settings, "http": http}
    # a version extending a base: a prompt or template its home's clone lacks comes from the combined `.fact/`; fact's
    # built-in workflows': their runs' prompts come from the folder they were loaded from
    own_folder = project is not None and (project.base is not None or project.built_in)
    extra["base_root"] = project.checkout if own_folder else None
    workspace = _workspace_activities(runner, reporter_on(http), default_sandbox, slots, extra)
    if control is None:
        return workspace
    # for a project registered without a path; never the built-ins' folder, which holds no `.fact/` of the project's
    checkouts = {project.project: project.checkout} if project and not project.built_in else {}
    side = _Control(
        settings, control.http, control.github, reporter_on(control.http), StaticRegistry(), checkouts, project
    )
    fire = [FireActivities(settings.api_url, http).fire_scheduled_task] if project and project.built_in else []
    return [*workspace, *_control_activities(side), *_dispatch_activities(side), *fire]

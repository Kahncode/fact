"""Enums stored as plain strings in the DB (see `docs/spec/05-domain-model.md`, `03-temporal.md`, `10-observability.md`)."""

from enum import StrEnum


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    WAITING = "waiting"
    FINISHED = "finished"


class ProjectStatus(StrEnum):
    """Where a project stands (`12-integrations.md`, Onboarding a project)."""

    ONBOARDING = "onboarding"  # a name and a home: nothing of it is loaded or scheduled until its run activates it
    ACTIVE = "active"


class AccessRole(StrEnum):
    """A person's role on a project, read from GitHub (`16-decisions.md`, Access comes from GitHub, one way)."""

    VIEWER = "viewer"  # `read` on a private home
    MEMBER = "member"  # `write` or `maintain`
    ADMIN = "admin"  # `admin`


class AccessSource(StrEnum):
    """Where a `project_access` row comes from: GitHub alone today."""

    GITHUB = "github"


class ProjectVisibility(StrEnum):
    """Who reads a project (`16-decisions.md`, Public projects): set by an admin, never in `.fact/project.yaml`."""

    PRIVATE = "private"  # only those `can` lets in
    PUBLIC = "public"  # anyone, signed in or not, read only; made so only while every repository was public on GitHub


class RunOutcome(StrEnum):
    """How a run ended, whatever its workflow; what it produced is in its outputs (`OutputKind`)."""

    SUCCEEDED = "succeeded"  # the run did its work: its outputs say what (a change set and its state, ...)
    NOTHING_TO_DO = "nothing_to_do"  # it succeeded with nothing to do: no output
    FAILED = "failed"
    NEEDS_HUMAN = "needs_human"  # the run gave up and needs a person, such as an exhausted checks loop
    STOPPED = "stopped"  # a person stopped the run (Stop on its page)


class OutputKind(StrEnum):
    """What a run's step recorded the run produced (`fact.core.types.RunOutput`)."""

    CHANGE_SET = "change_set"  # the run's PRs, one per repository
    DEPLOYMENT = "deployment"  # something a step deployed, such as a preview, at its `url`
    TASKS = "tasks"  # the tasks a planning run's Apply created and edited in the task source
    PROJECT = "project"  # the project an onboarding run made active


class ChangeSetState(StrEnum):
    OPEN = "open"  # its PRs are open, for review
    MERGED = "merged"  # every PR merged
    CLOSED = "closed"  # every PR merged or closed, at least one closed without merging


class RunTrigger(StrEnum):
    MANUAL = "manual"  # Run now (`POST /runs`) from a person: resets the scheduler's failure count
    SCHEDULER = "scheduler"  # started by the scheduler (`start_next`)
    PLAN = "plan"  # a planning run a person started (New task, Plan, Continue): the sync's sweep expires it


class AuditVia(StrEnum):
    """How a person reached what they acted on, when not by a role on its project (`audit_log.via`)."""

    FACTORY_ADMIN = "factory_admin"  # a factory admin, on a project they have no role on


class StartedBy(StrEnum):
    """Who started a run (`runs.started_by`): a person decides whether its end notifies (`run_finished`)."""

    PERSON = "person"  # `POST /runs` from the UI, the API or the CLI
    SCHEDULER = "scheduler"  # `start_next`


class StepKind(StrEnum):
    AGENT = "agent"
    SHELL = "shell"
    GITHUB = "github"
    GATE = "gate"
    NOTIFY = "notify"


class StepStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    WAITING = "waiting"
    FINISHED = "finished"


class StepOutcome(StrEnum):
    PASSED = "passed"
    FAILED_CHECKS = "failed_checks"
    FAILED_ERROR = "failed_error"
    NEEDS_HUMAN = "needs_human"
    OVER_BUDGET = "over_budget"
    STOPPED_BY_MONITOR = "stopped_by_monitor"
    STOPPED = "stopped"
    RATE_LIMITED = "rate_limited"  # the agent hit the subscription usage limit; the workflow waits and resumes it


class NotificationKind(StrEnum):
    GATE_WAITING = "gate_waiting"  # a run waits at a gate for a person's answer
    PRS_READY = "prs_ready"  # a run's PRs are open and green, ready for review
    RUN_FAILED = "run_failed"  # a run ended badly: failed, or gave up and needs a person
    RUN_FINISHED = "run_finished"  # a run ended any other way worth telling a person about
    TASK_HELD = "task_held"  # a task carries `fact:needs-human`: nothing starts it until a person releases it
    STEP_NOTICE = "step_notice"  # a step told a person something, such as a `Script`'s `notify` event
    ERROR = "error"  # the factory refused something a person must fix, such as a project version it cannot load
    USAGE_WAIT = "usage_wait"  # a run paused on the Claude usage limit until its reset


# Kinds that only inform: reading one resolves it. A failed run and a usage pause ask nothing: the scheduler retries a
# failure, a hold (`task_held`) asks for what a person must do, and a pause resumes by itself. Every other kind asks a
# person for something and leaves the inbox only once that is done (`fact.api.notification_resolve`); none is ever
# dismissed by hand.
INFORMATIONAL_KINDS: frozenset[str] = frozenset(
    {
        NotificationKind.RUN_FINISHED,
        NotificationKind.STEP_NOTICE,
        NotificationKind.RUN_FAILED,
        NotificationKind.USAGE_WAIT,
    }
)


class NotificationSeverity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


# a notification's severity unless its sender says otherwise (`docs/spec/11-ui-and-notifications.md`)
DEFAULT_SEVERITY: dict[NotificationKind, NotificationSeverity] = {
    NotificationKind.GATE_WAITING: NotificationSeverity.WARNING,
    NotificationKind.PRS_READY: NotificationSeverity.INFO,
    NotificationKind.RUN_FAILED: NotificationSeverity.ERROR,
    NotificationKind.RUN_FINISHED: NotificationSeverity.INFO,
    NotificationKind.TASK_HELD: NotificationSeverity.WARNING,
    NotificationKind.STEP_NOTICE: NotificationSeverity.INFO,
    NotificationKind.ERROR: NotificationSeverity.ERROR,
    NotificationKind.USAGE_WAIT: NotificationSeverity.INFO,
}

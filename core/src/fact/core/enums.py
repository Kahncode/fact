"""Enums stored as plain strings in the DB (see `glossary.md`, `runs.md`, `observability.md`)."""

from enum import StrEnum


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    WAITING = "waiting"
    FINISHED = "finished"


# an open run's statuses: every one before it ends
OPEN_RUN_STATUSES = (RunStatus.QUEUED, RunStatus.RUNNING, RunStatus.WAITING)


class ProjectStatus(StrEnum):
    """Where a project stands (`docs/spec/onboarding.md`)."""

    ONBOARDING = (
        "onboarding"  # a name and a home: nothing of it is loaded or scheduled until its home holds a valid `.fact/`
    )
    ACTIVE = "active"


class AccessRole(StrEnum):
    """A person's role on a project, read from GitHub (`docs/spec/access.md`, Access comes from GitHub, one way)."""

    VIEWER = "viewer"  # `read` on a private home
    MEMBER = "member"  # `write` or `maintain`
    ADMIN = "admin"  # `admin`


class AccessSource(StrEnum):
    """Where a `project_access` row comes from: GitHub alone today."""

    GITHUB = "github"


class ProjectVisibility(StrEnum):
    """Who reads a project (the spec's `access.md`, Public projects): set by an admin, never in `.fact/project.yaml`."""

    PRIVATE = "private"  # only those `can` lets in
    PUBLIC = "public"  # anyone, signed in or not, read only; made so only while every repository was public on GitHub


class RunOutcome(StrEnum):
    """How a run ended, whatever its workflow; what it produced is in its outputs (`OutputType`)."""

    SUCCEEDED = "succeeded"  # the run did its work: its outputs say what (a change set and its state, ...)
    NOTHING_TO_DO = "nothing_to_do"  # it succeeded with nothing to do: no output
    FAILED = "failed"
    NEEDS_HUMAN = "needs_human"  # the run gave up and needs a person, such as an exhausted checks loop
    STOPPED = "stopped"  # a person stopped the run (Stop on its page)


class RunEndCause(StrEnum):
    """How the stage that ended a run ended it (`fact.core.run_end.RunEnd`): the loop's mechanism, or an error."""

    OUT_OF_ATTEMPTS = "out_of_attempts"  # still not passing after the stage's limit of attempts
    TIMED_OUT = "timed_out"  # the stage never finished, such as CI that never reported
    NOT_PASSED = "not_passed"  # the stage did not pass, and another attempt would not help
    # the workflow's code raised an error at the stage: a `failed` run, which counts toward no failure cap
    CODE_ERROR = "code_error"


class OutputType(StrEnum):
    """What a run's step recorded the run produced (`fact.core.types.RunOutput`)."""

    CHANGE_SET = "change_set"  # the run's PRs, one per repository
    DEPLOYMENT = "deployment"  # something a step deployed, such as a preview, at its `url`
    TASKS = "tasks"  # the tasks a planning run's commit (or a `report` run) created and edited in the task source
    PROPOSAL = "proposal"  # a planning session's current proposal, stored after every turn and every edit
    PROJECT = "project"  # the project an onboarding run made active
    SESSION = "session"  # the agent session a planning run saved as it stopped, which Resume planning restores
    RESULT = "result"  # a dry run's result: its commits since the base, as one git bundle per repository
    SCORES = "scores"  # a scoring run's: the names of the scores it wrote, by scored run (`fact.core.scorers`)
    ACTION = "action"  # a session's last action (Commit plan, Open PR): its steps and PRs (`fact.core.action_steps`)
    ENDING = "ending"  # the ending of a results chat its person took (`fact.core.results_endings.TakenEnding`)
    REPORT = "report"  # an analysis: its recommendation (`ExperimentReport`) or next step (`ComparisonReport`)


class ChangeSetState(StrEnum):
    OPEN = "open"  # its PRs are open, for review
    MERGED = "merged"  # every PR merged
    CLOSED = "closed"  # every PR merged or closed, at least one closed without merging


class MergeReview(StrEnum):
    """
    How a merged change set merged: what happened, recorded on the change set output (`MERGE_REVIEW_FIELD`).

    `auto_merged`: fact merged every PR with no maintainer approval counted before the merge, whatever a workflow's own
    step predicted (a change set classify routed to review that `merge_all` merged unreviewed included).
    `human_review`: a maintainer approved a PR before fact merged it, or a person merged one themselves.
    """

    AUTO_MERGED = "auto_merged"
    HUMAN_REVIEW = "human_review"


class RunTrigger(StrEnum):
    MANUAL = "manual"  # Run now (`POST /runs`) from a person: resets the scheduler's failure count
    SCHEDULER = "scheduler"  # started by the scheduler (`start_next`)
    PLAN = "plan"  # a planning run a person started (New task, Plan, Continue): the sync's sweep expires it
    SCORE = "score"  # a scoring run (`fact.core.scorers`): a dry run of a scorer over a batch of ended runs
    RESTART = "restart"  # fact starting again the task of a run an upgrade stopped, or that was lost
    BENCHMARK = "benchmark"  # a benchmark run (`fact.core.benchmarks`): a dry run of a benchmark task, for a point


class AuditVia(StrEnum):
    """How a person reached what they acted on, when not by a role on its project (`audit_log.via`)."""

    FACTORY_ADMIN = "factory_admin"  # a factory admin, on a project they have no role on


class StartedBy(StrEnum):
    """Who started a run (`runs.started_by`): a workflow may tell a person of what they started."""

    PERSON = "person"  # `POST /runs` from the UI, the API or the CLI
    SCHEDULER = "scheduler"  # the factory itself: `start_next`, a restart, a background run


class StepExecutor(StrEnum):
    AGENT = "agent"
    SHELL = "shell"
    GITHUB = "github"
    GATE = "gate"
    NOTIFY = "notify"


class StagePlace(StrEnum):
    """Where a stage stands in its workflow's graph (the spec's `ui-runs.md`, Run graph)."""

    MAIN_PATH = "main_path"  # a run goes through it when every step passes the first time
    ALTERNATIVE_PATH = "alternative_path"  # taken only on a failure or a condition, off a stage of the main path
    ANY_AGENT_STEP = "any_agent_step"  # reached from any agent step: asking a person
    FOLDED = "folded"  # no node of its own: it belongs to the step it follows (the checkpoint, a `folded` step)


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
    STOPPED_BY_MONITOR = "stopped_by_monitor"
    STOPPED = "stopped"


class HumanNeed(StrEnum):
    """What a gate needs from a person: a blocked agent session's `action` or `instruction`, or fact's own `retry`."""

    ACTION = "action"  # work only a person can do (accounts, secrets, their machine): they do it and answer Done
    INSTRUCTION = "instruction"  # a decision or information: they answer the question
    RETRY = "retry"  # checks out of fixes: they try again, with instructions or without (never an agent's answer)


class NotificationType(StrEnum):
    GATE_WAITING = "gate_waiting"  # a run waits at a gate for a person's answer
    PRS_READY = "prs_ready"  # a run's PRs are open and green, ready for review
    # an approved PR's merge waits for a person to approve the deployment its CI job waits for
    DEPLOYMENT_APPROVAL = "deployment_approval"
    RUN_FAILED = "run_failed"  # a run ended badly: failed, or gave up and needs a person
    TASK_HELD = "task_held"  # a task carries `fact:needs-human`: nothing starts it until a person releases it
    # a chat nobody wrote in for 24 hours keeps a ready task from starting (`fact.api.chat_open_notifications`)
    CHAT_OPEN = "chat_open"
    TASK_FILED = "task_filed"  # a run created a task on its own (a `report`, a follow-up): news, not a request
    STEP_NOTICE = "step_notice"  # a workflow told a person something: `self.notify`, a `Script`'s `notify` event
    ERROR = "error"  # the factory refused something a person must fix, such as a project version it cannot load
    # a secret was scrubbed from what a step posted to GitHub: rotate a real one
    SECRET_SCRUBBED = "secret_scrubbed"  # noqa: S105
    # Project problems (`docs/spec/ui.md`): each kept from state (`fact.api.project_problems`)
    NO_RUNNER = "no_runner"  # no runner of the project's pool is connected: nothing of it runs
    RUNNER_PROBLEM = "runner_problem"  # a `machine` refusal of a runner of the project's pool (Docker down, a secret)
    POOL_PAUSED = (
        "pool_paused"  # the project's pool is paused: by its usage reserve, a person, or a runner configuration error
    )
    PROJECT_PAUSED = "project_paused"  # the project is paused: the scheduler starts none of its tasks
    SIGN_INS_DIFFER = "sign_ins_differ"  # a machine of a pool lacks a harness another of its machines signs in to
    DEFAULT_BRANCH_RED = "default_branch_red"  # a repository's default branch head has a failed check: informs
    BUDGET_REACHED = "budget_reached"  # the project spent the daily budget: held until 00:00 UTC or a lift
    BUDGET_WARNING = "budget_warning"  # the project spent 80% of its daily budget: once a day, it informs


# Notification types that only inform: reading one resolves it. A failed run asks nothing: the scheduler retries a failure, and a
# hold (`task_held`) asks for what a person must do; a task a run filed (`task_filed`) and what a workflow tells (`step_notice`) are news, its triage the Tasks
# tab's (it shows `Planned` or `Idea` there); a scrubbed secret (`secret_scrubbed`) went out scrubbed, and rotating a real one happens outside fact. Every
# other type asks a person for something and leaves the inbox only once that is done (`fact.api.notification_resolve`);
# none is ever dismissed by hand.
INFORMATIONAL_NOTIFICATION_TYPES: frozenset[str] = frozenset(
    {
        NotificationType.STEP_NOTICE,
        NotificationType.RUN_FAILED,
        NotificationType.SECRET_SCRUBBED,
        NotificationType.TASK_FILED,
        NotificationType.BUDGET_WARNING,
    }
)


class NotificationSeverity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


# a notification's severity unless its sender says otherwise (`docs/spec/ui.md`)
DEFAULT_SEVERITY: dict[NotificationType, NotificationSeverity] = {
    NotificationType.GATE_WAITING: NotificationSeverity.WARNING,
    NotificationType.PRS_READY: NotificationSeverity.INFO,
    NotificationType.DEPLOYMENT_APPROVAL: NotificationSeverity.WARNING,
    NotificationType.RUN_FAILED: NotificationSeverity.ERROR,
    NotificationType.TASK_HELD: NotificationSeverity.WARNING,
    NotificationType.CHAT_OPEN: NotificationSeverity.WARNING,
    NotificationType.TASK_FILED: NotificationSeverity.INFO,
    NotificationType.STEP_NOTICE: NotificationSeverity.INFO,
    NotificationType.ERROR: NotificationSeverity.ERROR,
    NotificationType.SECRET_SCRUBBED: NotificationSeverity.WARNING,  # its sender says error for a secret fact holds
    NotificationType.NO_RUNNER: NotificationSeverity.ERROR,
    NotificationType.RUNNER_PROBLEM: NotificationSeverity.WARNING,
    NotificationType.POOL_PAUSED: NotificationSeverity.INFO,  # a usage reserve's says warning, a runner configuration error's error
    NotificationType.PROJECT_PAUSED: NotificationSeverity.INFO,
    NotificationType.SIGN_INS_DIFFER: NotificationSeverity.WARNING,
    NotificationType.BUDGET_REACHED: NotificationSeverity.WARNING,
    NotificationType.BUDGET_WARNING: NotificationSeverity.WARNING,
}


class ChatRequestLevel(StrEnum):
    """Why a chat's agent asks its person, or would: how much the call matters."""

    EASY = "easy"  # easy to undo: once allowed, it asks no more in that chat
    CONSEQUENCES = "consequences"  # asks every time, unless Allow all actions is on
    ADMIN = "admin"  # needs the project's `admin`: asks every time, whatever else was allowed
    PROJECT = "project"  # the first use of another project in the chat


class ChatRequestState(StrEnum):
    OPEN = "open"  # waits for its person
    DENIED = "denied"
    ALLOWED = "allowed"  # the agent may make the call, once
    ACTING = "acting"  # the call was let through, and has not ended (or the API stopped during it)
    DONE = "done"
    FAILED = "failed"  # let through, and the route refused it or failed


class ChatAllowance(StrEnum):
    """How a chat's action was allowed, for its row in the chat and the audit log."""

    ONCE = "once"  # this very call
    CHAT = "chat"  # that action, or that project, in this chat
    ALLOW_ALL = "allow_all"  # Allow all actions was on

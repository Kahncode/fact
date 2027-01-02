"""
ORM models: projects, runs and their records, and notifications.

Projects, repositories, runs, run outputs, steps and notifications; the audit log is in `fact.core.audit_models`, the
projects' owners in `fact.core.organization_models`, the runs' scores in `fact.core.score_models`, the task mirror in
`fact.core.task_mirror_models`, the scheduler switch, locks and pool grants in `fact.core.scheduler_models`, the column
types they share in `fact.core.model_columns`; the users and their project access are in `fact.core.access_models`,
the sign-in codes, pool tokens and API tokens in `fact.core.auth_models`, the webhook deliveries in `fact.core.webhook_models`, the
runners' heartbeats, the pools' pauses, the GitHub runners' dispatches and the run tokens in
`fact.core.runner_models`, the factory versions the API ran in `fact.core.version_models`.

Only Postgres-compatible column types. Enum values are stored as plain strings (see `fact.core.enums`).
"""

from datetime import datetime
from decimal import Decimal
from typing import Any

from fact.core.access_models import ProjectAccess, User  # noqa: F401 (registers their tables on Base.metadata)
from fact.core.analysis_models import AnalysisRequest  # noqa: F401 (registers its table on Base.metadata)
from fact.core.audit_models import AuditEntry, PoolAuditEntry  # noqa: F401 (registers their tables on Base.metadata)
from fact.core.auth_models import ApiToken, ChatWriter, PoolToken, SignInCode  # noqa: F401 (registers their tables on Base.metadata)
from fact.core.benchmarks import BenchmarkTask  # noqa: F401 (registers the benchmark tables on Base.metadata)
from fact.core.branch_check_models import BranchChecks  # noqa: F401 (registers its table on Base.metadata)
from fact.core.chat_request_models import ChatGrant, ChatRequest  # noqa: F401 (registers their tables on Base.metadata)
from fact.core.command_models import ReportedCommands  # noqa: F401 (registers its table on Base.metadata)
from fact.core.conversation_models import TaskMessage  # noqa: F401 (registers its table on Base.metadata)
from fact.core.day_summary_models import DaySummary, ProjectDay  # noqa: F401 (registers their tables on Base.metadata)
from fact.core.db import Base
from fact.core.enums import (
    NotificationSeverity,
    ProjectStatus,
    ProjectVisibility,
    RunStatus,
    RunTrigger,
    StartedBy,
    StepStatus,
)
from fact.core.exposures import RunExposure  # noqa: F401 (registers its table on Base.metadata)
from fact.core.mixin_columns import EndedRun, NotificationReasons, QuietTimes, WaitingStart, task_run_indexes
from fact.core.model_columns import USD, UTCDateTime, _ts, new_id
from fact.core.organization_models import Organization
from fact.core.prepared_session_models import PreparedSession  # noqa: F401 (registers its table on Base.metadata)
from fact.core.project_sync_models import ProjectSync
from fact.core.push_models import LastUse, OpenView, PushCheck, PushDevice  # noqa: F401 (registers their tables on Base.metadata)
from fact.core.recovery_models import LostRun  # noqa: F401 (registers its table on Base.metadata)
from fact.core.runner_models import (  # noqa: F401 (registers their tables on Base.metadata)
    GitHubDispatch,
    PoolPause,
    RunnerHeartbeat,
    RunToken,
)
from fact.core.scheduler_models import (  # noqa: F401 (registers their tables on Base.metadata)
    FactoryHalt,
    PoolGrant,
    ProjectLock,
    ProjectRequest,
    SchedulerSwitch,
    UsageGateAnswer,
)
from fact.core.score_models import RunScore  # noqa: F401 (registers its tables on Base.metadata)
from fact.core.scorers import ScorerRow  # noqa: F401 (registers its table on Base.metadata)
from fact.core.stage_manifest_models import StageManifest
from fact.core.task_mirror_models import MirroredTask, SyncLease, TaskCursor, TaskLink, TaskToRead  # noqa: F401 (registers their tables on Base.metadata)
from fact.core.version_models import BreakingUpgrade, FactoryVersion, VersionNeeds  # noqa: F401 (registers their tables on Base.metadata)
from fact.core.webhook_models import WebhookDelivery  # noqa: F401 (registers its table on Base.metadata)
from sqlalchemy import (
    JSON,
    Boolean,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship


class Project(QuietTimes, ProjectSync, Base):
    """The project registry: a project exists when it has a row (`fact.api.projects`), not when `fact.yaml` names it."""

    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    home_repo: Mapped[str] = mapped_column(String(300))
    # unused since every project is read from its home on GitHub; dropping it would break an older worker
    path: Mapped[str | None] = mapped_column(String(1000))
    # paused: the scheduler starts none of its tasks (runs going continue; Run now still starts one)
    paused: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # `onboarding` (`fact.core.enums.ProjectStatus`): nothing of it is loaded or scheduled until it is activated
    status: Mapped[str] = mapped_column(String(20), default=ProjectStatus.ACTIVE, server_default=ProjectStatus.ACTIVE)
    # every project of a dev environment, none elsewhere (`fact.api.projects.sync_registry`, at registration and at every
    # API start): never public, and only a factory admin reaches it (`fact.api.auth.access`)
    internal: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # its owner (`fact.api.organizations`, set at registration)
    organization_id: Mapped[int | None] = mapped_column(
        ForeignKey("organizations.id", name="fk_projects_organization_id_organizations")
    )
    organization: Mapped[Organization | None] = relationship(lazy="joined")  # no second query per project load
    # `private` or `public` (`fact.core.enums.ProjectVisibility`): set through `PUT /projects/{project}/visibility`
    visibility: Mapped[str] = mapped_column(
        String(20), default=ProjectVisibility.PRIVATE, server_default=ProjectVisibility.PRIVATE
    )
    created_at: Mapped[datetime] = _ts(nullable=False, default_now=True)
    # With GitHub webhooks on, the head of the last `push` to its home's default branch and when it came
    # (`fact.api.webhooks.pushes`): the worker's config round compares it instead of asking GitHub
    home_pushed_sha: Mapped[str | None] = mapped_column(String(40))
    home_pushed_at: Mapped[datetime | None] = _ts()
    # its repository base (`extends: {repo, ref}`) as its runner last reported it with a new version's repositories,
    # and the head of the last `push` to that ref and when it came; None without one (or `stock`)
    base_repo: Mapped[str | None] = mapped_column(String(200))
    base_ref: Mapped[str | None] = mapped_column(String(255))
    base_pushed_sha: Mapped[str | None] = mapped_column(String(40))
    base_pushed_at: Mapped[datetime | None] = _ts()
    # when one of its runners first said it serves the API's version since the last breaking upgrade
    # (`fact.api.upgrade_restarts`): nothing of it starts before, as it would on the old version (`fact.api.upgrade_hold`)
    served_at: Mapped[datetime | None] = _ts()
    # when an admin last lifted its daily budget's hold (Lift for today): it lifts that UTC day's (`fact.core.budget`)
    budget_lifted_at: Mapped[datetime | None] = _ts()
    # its chats' choices as its last loaded version declares them (`fact.core.chat_choices.StepChoices`, as JSON); None: not
    # reported yet. `choices_missing` is unused since each pool's machines say what they lack; dropping it would break
    chat_choices: Mapped[list[Any] | None] = mapped_column(JSON, nullable=True)
    choices_missing: Mapped[list[Any] | None] = mapped_column(JSON, nullable=True)
    # New project's choices (`OnboardingChoices`), which onboarding's starter `project.yaml` is written from
    onboarding_choices: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)


class Repository(Base):
    __tablename__ = "repositories"
    __table_args__ = (UniqueConstraint("project_id", "full_name", name="uq_repositories_project_full_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    full_name: Mapped[str] = mapped_column(String(300))
    role: Mapped[str | None] = mapped_column(String(50))
    default_branch: Mapped[str] = mapped_column(String(200), default="main")
    merge_order: Mapped[int] = mapped_column(Integer, default=0)
    # who confirmed it (an admin of it on GitHub; None for the home of a project no person registered) and when: only a
    # confirmed repository gets a run's tokens (`docs/spec/project-isolation.md`, A repository is confirmed once)
    confirmed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    confirmed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class Run(WaitingStart, EndedRun, StageManifest, Base):
    __tablename__ = "runs"
    # both mixins' indexes: SQLAlchemy would take the first mixin's alone
    __table_args__ = (*EndedRun.__table_args__, *StageManifest.__table_args__, *task_run_indexes())

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    workflow_id: Mapped[str] = mapped_column(String(200), unique=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    task_key: Mapped[str] = mapped_column(String(200), index=True)
    # its workflow is one of fact's built-in workflows (an analysis), not of the project's
    # `.fact/`: never scored, in an experiment or benchmarked (`docs/spec/project-config.md`, Built-in workflows)
    built_in: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    workflow_type: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default=RunStatus.QUEUED, index=True)
    outcome: Mapped[str | None] = mapped_column(String(20))
    complexity: Mapped[str | None] = mapped_column(String(50))
    trigger: Mapped[str] = mapped_column(String(20), default=RunTrigger.MANUAL, server_default=RunTrigger.MANUAL.value)
    # `person` or `scheduler`, the factory itself (`StartedBy`)
    started_by: Mapped[str] = mapped_column(String(20), default=StartedBy.PERSON, server_default=StartedBy.PERSON.value)
    # the person who started it (`users.id`), when one did: Run now, Plan, New task, a new project's onboarding
    started_by_user: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    worker_version: Mapped[str | None] = mapped_column(String(64))  # the build id: `<factory SHA[:12]>+<config>`
    home_sha: Mapped[str | None] = mapped_column(String(64))
    fact_version: Mapped[str | None] = mapped_column(String(32))  # `fact.core.version.VERSION` of its worker
    config_version: Mapped[str | None] = mapped_column(String(64))  # the git tree hash of the home's `.fact/`
    created_at: Mapped[datetime] = _ts(nullable=False, default_now=True)
    started_at: Mapped[datetime | None] = _ts()
    ended_at: Mapped[datetime | None] = _ts()
    machine_seconds: Mapped[float] = mapped_column(Float, default=0)
    human_wait_seconds: Mapped[float] = mapped_column(Float, default=0)
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)  # every prompt token: fresh input plus cache
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    cache_read_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # part of tokens_in
    cache_write_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # part of tokens_in
    cost_usd: Mapped[Decimal] = mapped_column(USD, default=Decimal(0))  # sum of the steps' known costs
    cost_unknown_steps: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # ran a model, no cost
    human_touches: Mapped[int] = mapped_column(Integer, default=0)
    # the variants the run got at its start (`fact.core.experiments.dump`); `{}` when it got only defaults
    experiments: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, server_default="{}")
    # the variant forced on it (`fact.core.benchmarks.Forced`: a comparison, Run on a task); None: every one assigned
    forced_experiment: Mapped[str | None] = mapped_column(String(100))
    forced_variant: Mapped[str | None] = mapped_column(String(100))
    kept_pool: Mapped[str | None] = mapped_column(String(200))  # the key of the one pool it ever runs on; None: any
    # why a `needs_human` run ended, when a framework loop said (`fact.core.run_end.RunEnd`): the held card's reason
    end: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    # its task's mirror row, once mirrored: a row a run references is never deleted, it stays closed
    # (`fact.api.mirror.store`)
    task_id: Mapped[int | None] = mapped_column(ForeignKey("tasks.id"), index=True)
    # whether the run holds one of its pool's slots (`max_concurrent_runs` counts these): from its start until a long
    # wait (a gate, a question, a review) gives it back, and again from a grant (`fact.api.slots`)
    holds_slot: Mapped[bool] = mapped_column(Boolean, default=True, server_default=false(), index=True)
    # when the run, its long wait over with work to do, asked for a slot again: `start_next` grants the oldest first
    wants_slot_at: Mapped[datetime | None] = _ts()
    # the key of the pool whose slot it holds, or last held: chosen at each grant (`fact.core.pool_choice`); None for a
    # restart not granted one yet
    pool: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # a dry run (`fact.core.dry_run`): it touches nothing outside it, and the API gives it no GitHub token or task write
    dry: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # a scoring run's (`fact.core.scorers`): the runs it scores, its input (`RunInput.scores_runs`); None for any other
    scores_runs: Mapped[list[str] | None] = mapped_column(JSON)


class RunOutputRow(Base):
    """One thing a run produced (`fact.core.types.RunOutput`): one row per run and key, updated as it changes."""

    __tablename__ = "run_outputs"
    __table_args__ = (UniqueConstraint("run_id", "key", name="uq_run_outputs_run_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    key: Mapped[str] = mapped_column(String(100))
    output_type: Mapped[str] = mapped_column(String(30))
    state: Mapped[str | None] = mapped_column(String(20))
    pushed: Mapped[bool] = mapped_column(Boolean, default=True)
    url: Mapped[str | None] = mapped_column(Text)
    data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = _ts(nullable=False, default_now=True)
    updated_at: Mapped[datetime] = _ts(nullable=False, default_now=True)


class Step(Base):
    __tablename__ = "steps"
    __table_args__ = (UniqueConstraint("run_id", "stage_id", "attempt", name="uq_steps_run_stage_attempt"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    stage_id: Mapped[str] = mapped_column(String(100))
    name: Mapped[str | None] = mapped_column(String(100))  # tells steps of one stage apart: `lint`, `fix_checks`
    executor: Mapped[str] = mapped_column(String(20))
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(20), default=StepStatus.QUEUED)
    outcome: Mapped[str | None] = mapped_column(String(30))
    harness: Mapped[str | None] = mapped_column(String(50))
    model: Mapped[str | None] = mapped_column(String(100))
    provider: Mapped[str | None] = mapped_column(String(100))  # who serves it, when its harness value names one
    # the pool and the machine it ran on; NULL for one that ran on no pool, such as a gate
    pool: Mapped[str | None] = mapped_column(String(200), nullable=True)
    machine_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # what ran behind `harness` and `model`, as the harness reported it; NULL when it reported none
    harness_version: Mapped[str | None] = mapped_column(String(100))  # the harness CLI's version
    served_model: Mapped[str | None] = mapped_column(String(100))  # the main one that answered; a script's too
    served_models: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON)  # each one (`ServedModel`), the main first
    queued_at: Mapped[datetime | None] = _ts()
    started_at: Mapped[datetime | None] = _ts()
    ended_at: Mapped[datetime | None] = _ts()
    wait_seconds: Mapped[float] = mapped_column(Float, default=0)
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)  # every prompt token: fresh input plus cache
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    cache_read_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # part of tokens_in
    cache_write_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # part of tokens_in
    cost_usd: Mapped[Decimal | None] = mapped_column(
        USD
    )  # as reported, or estimated for Codex; NULL: unknown, or no model ran
    usage_partial: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())  # session cut short
    turns: Mapped[int | None] = mapped_column(Integer)  # agent steps: model calls over the whole session
    peak_context_tokens: Mapped[int | None] = mapped_column(Integer)  # agent steps: the input of the largest turn
    log_ref: Mapped[str | None] = mapped_column(Text)
    transcript_ref: Mapped[str | None] = mapped_column(Text)
    # a writing step's: what its commits changed, each file with its diff (`changes.json`, `fact.worker.step_changes`)
    changes_ref: Mapped[str | None] = mapped_column(Text)
    inputs: Mapped[dict[str, Any] | None] = mapped_column(JSON)  # what the attempt received (`fact.worker.step_inputs`)
    # an agent step's: every instruction a person gave that its session received (`fact.core.conversation.StepInstruction`)
    instructions: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON)
    outputs: Mapped[dict[str, Any] | None] = mapped_column(JSON)


class Notification(NotificationReasons, Base):
    """
    Something a person should look at: a run waiting at a gate, PRs ready, a run that ended badly.

    Addressed to a project (`project_id`: its run's, else the one it is about); None only when it is about none.
    About a task (`task_key`: its run's, or the task held when fact did not hold it itself); None when about none.
    Read once a person saw it; resolved (`resolved_at`) once what it asked for no longer applies
    (`fact.api.notification_resolve`), or by hand.
    """

    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[str | None] = mapped_column(ForeignKey("runs.id"), index=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"), index=True)
    task_key: Mapped[str | None] = mapped_column(String(300), index=True)  # its task: its run's, or the one held
    notification_type: Mapped[str] = mapped_column(String(30))
    severity: Mapped[str] = mapped_column(
        String(10), default=NotificationSeverity.INFO, server_default=NotificationSeverity.INFO.value
    )
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text, default="")
    link: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _ts(nullable=False, default_now=True)
    read_at: Mapped[datetime | None] = _ts()
    resolved_at: Mapped[datetime | None] = _ts()  # what it asked for no longer applies; NULL while in the inbox
    dedupe_key: Mapped[str] = mapped_column(String(300), unique=True)  # one notification per run state
    refusal: Mapped[dict[str, Any] | None] = mapped_column(JSON)  # a refused version's `fact.core.refusals.Refusal`

"""
ORM models: runs and their records, notifications, the scheduler switch and the task mirror.

Projects, repositories, runs, run outputs, steps, notifications, the audit log, the scheduler switch, the pool locks,
and the task mirror (tasks and task cursors, `fact.api.mirror`); the users and their project access are in
`fact.core.access_models`, the sign-in codes and pool tokens in `fact.core.auth_models`, the webhook deliveries in
`fact.core.webhook_models`, the runners' heartbeats, the pools' pauses, the GitHub runners' dispatches and the run
tokens in `fact.core.runner_models`, the factory versions the API ran in `fact.core.version_models`.

Only Postgres-compatible column types. Enum values are stored as plain strings (see `fact.core.enums`).
"""

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from fact.core.access_models import ProjectAccess, User  # noqa: F401 (registers their tables on Base.metadata)
from fact.core.auth_models import PoolToken, SignInCode  # noqa: F401 (registers their tables on Base.metadata)
from fact.core.conversation_models import TaskMessage  # noqa: F401 (registers its table on Base.metadata)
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
from fact.core.recovery_models import LostRun  # noqa: F401 (registers its table on Base.metadata)
from fact.core.runner_models import (  # noqa: F401 (registers their tables on Base.metadata)
    GitHubDispatch,
    PoolPause,
    RunnerHeartbeat,
    RunToken,
)
from fact.core.version_models import FactoryVersion  # noqa: F401 (registers its table on Base.metadata)
from fact.core.webhook_models import WebhookDelivery  # noqa: F401 (registers its table on Base.metadata)
from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
    false,
)
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import Mapped, mapped_column, relationship

USD = Numeric(12, 6)


def new_id() -> str:
    return uuid.uuid4().hex


def utcnow() -> datetime:
    return datetime.now(UTC)


class UTCDateTime(TypeDecorator[datetime]):
    """
    A moment, stored and read back as timezone-aware UTC.

    SQLite drops the zone, so a value would come back naive; this reads every value back as aware UTC (a naive one
    is UTC: fact writes only UTC), so the API emits `...+00:00` and Python compares aware moments only.
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:  # noqa: ARG002
        if value is None or value.tzinfo is None:
            return value
        return value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:  # noqa: ARG002
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _ts(*, nullable: bool = True, default_now: bool = False) -> Mapped[Any]:
    return mapped_column(UTCDateTime(), nullable=nullable, default=utcnow if default_now else None)


class Organization(Base):
    """
    The owner of projects: `_factory` (the factory's own) or `default` (every other), rows the API ensures at start.

    No UI or API of its own yet (`docs/spec/16-decisions.md`, Organizations are rows, not a UI).
    """

    __tablename__ = "organizations"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)


class Project(Base):
    """The project registry: a project exists when it has a row (`fact.api.projects`), not when `fact.yaml` names it."""

    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    home_repo: Mapped[str] = mapped_column(String(300))
    path: Mapped[str | None] = mapped_column(
        String(1000)
    )  # its local checkout, if any (relative: to fact.yaml's folder)
    # paused: the scheduler starts none of its tasks (runs going continue; Run now still starts one)
    paused: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # `onboarding` (`fact.core.enums.ProjectStatus`): nothing of it is loaded or scheduled until it is activated
    status: Mapped[str] = mapped_column(String(20), default=ProjectStatus.ACTIVE, server_default=ProjectStatus.ACTIVE)
    # unused since `organization_id` replaced it (a project of the `_factory` organization is internal); dropped later
    internal: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # its owner (`fact.api.organizations`, set at registration and at every API start for a project without one); a
    # project of `_factory` is internal: only a factory admin reaches it (`fact.api.auth.access`)
    organization_id: Mapped[int | None] = mapped_column(
        ForeignKey("organizations.id", name="fk_projects_organization_id_organizations")
    )
    organization: Mapped[Organization | None] = relationship(lazy="selectin")
    # `private` or `public` (`fact.core.enums.ProjectVisibility`): set through `PUT /projects/{project}/visibility`
    visibility: Mapped[str] = mapped_column(
        String(20), default=ProjectVisibility.PRIVATE, server_default=ProjectVisibility.PRIVATE
    )
    created_at: Mapped[datetime] = _ts(nullable=False, default_now=True)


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
    # confirmed repository gets a run's tokens (`docs/spec/19-cloud.md`, A repository is confirmed once)
    confirmed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Run(Base):
    __tablename__ = "runs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    workflow_id: Mapped[str] = mapped_column(String(200), unique=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    task_key: Mapped[str] = mapped_column(String(200), index=True)
    # the project the run works for when it is not its own (AI edit, a factory project's run on another project's
    # `.fact/`): its runner pool, its cost (that project's Insights) and who may see and act on it are that project's
    for_project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"), index=True)
    workflow_type: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default=RunStatus.QUEUED, index=True)
    outcome: Mapped[str | None] = mapped_column(String(20))
    complexity: Mapped[str | None] = mapped_column(String(50))
    trigger: Mapped[str] = mapped_column(String(20), default=RunTrigger.MANUAL, server_default=RunTrigger.MANUAL.value)
    # `person` or `scheduler` (`StartedBy`): only a person's run notifies `run_finished`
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
    cost_unknown_steps: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # agent steps, no cost
    human_touches: Mapped[int] = mapped_column(Integer, default=0)
    # the variants the run got at its start (`fact.core.experiments.dump`); `{}` when it got only defaults
    experiments: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, server_default="{}")
    # the workflow's stage manifest at its start (`Workflow.manifest()`): the graph the UI draws; None before that
    manifest: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON)
    # why a `needs_human` run ended, when a framework loop said (`fact.core.run_end.RunEnd`): the held card's reason
    end: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    # its task's mirror row, once mirrored; set NULL before the row is deleted (`fact.api.mirror.store`)
    task_id: Mapped[int | None] = mapped_column(ForeignKey("tasks.id"), index=True)
    # whether the run holds one of its pool's slots (`max_concurrent_runs` counts these): from its start until a long
    # wait (a gate, a question, a review) gives it back, and again from a grant (`fact.api.slots`)
    holds_slot: Mapped[bool] = mapped_column(Boolean, default=True, server_default=false(), index=True)
    # when the run, its long wait over with work to do, asked for a slot again: `start_next` grants the oldest first
    wants_slot_at: Mapped[datetime | None] = _ts()


class MirroredTask(Base):
    """
    One task of the task mirror, as last read from its tracker (`fact.api.mirror`); a cache, never the truth.

    An internal task's row (`fact:<project>/<name>`: a scheduled task, with a cron, or one fact created, without) is the
    exception: its source is the factory, so the row is its truth, its labels written by fact alone
    (`fact.core.tasks.internal`).

    A full row is an issue carrying a `fact:*` label in a project's task repository (or an internal task); a
    `minimal` row is an issue a full row references (parent, sub-issue, blocker, `Depends on`), kept for its state.
    Keys are compared case-insensitively. `effective_priority` and `waiting_on` are stored, recomputed whenever a task
    or one it depends on changes (`fact.api.mirror.compute`).
    """

    __tablename__ = "tasks"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(300), unique=True)  # `gh:owner/repo#12`, `fact:<project>/<name>`
    project: Mapped[str | None] = mapped_column(String(200), index=True)  # None on a minimal row
    repo: Mapped[str | None] = mapped_column(
        String(300), index=True
    )  # the issue's repository; None for an internal task
    node_id: Mapped[str | None] = mapped_column(String(100))  # GitHub's GraphQL id, for the relations phase
    minimal: Mapped[bool] = mapped_column(Boolean, default=False)
    title: Mapped[str] = mapped_column(Text, default="")
    state: Mapped[str | None] = mapped_column(String(20))  # `open`, `closed`; None: not read yet
    close_reason: Mapped[str | None] = mapped_column(String(30))  # `completed`, `not_planned`, `duplicate`
    closed_at: Mapped[datetime | None] = (
        _ts()
    )  # the tracker's, on a full issue row; fact's, on a created internal task's; None while open
    labels: Mapped[list[str]] = mapped_column(JSON, default=list)
    priority: Mapped[str] = mapped_column(String(10), default="medium")
    work_type: Mapped[str | None] = mapped_column(String(20))  # its `type:*` label other than `type:epic`
    parent: Mapped[str | None] = mapped_column(String(300))  # the parent's key
    sub_issues: Mapped[list[str]] = mapped_column(JSON, default=list)  # every sub-issue's key, closed ones too
    blockers: Mapped[list[str]] = mapped_column(JSON, default=list)  # blocked-by links
    depends_on: Mapped[list[str]] = mapped_column(JSON, default=list)  # parsed `Depends on` lines
    effective_priority: Mapped[str] = mapped_column(String(10), default="medium")
    depth: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # unused, kept: dropping it would break
    waiting_on: Mapped[list[str]] = mapped_column(JSON, default=list)  # dependencies not done, in order
    updated_at: Mapped[datetime | None] = _ts()  # the tracker's
    synced_at: Mapped[datetime | None] = _ts()  # last written from the tracker
    relations_synced_at: Mapped[datetime | None] = _ts()  # relations last read; None: read it first
    held_for: Mapped[str | None] = mapped_column(String(300))  # the unreadable reference it was held for, once
    # whether an issue's text may reach an agent (`fact.core.tasks.issue_trust`): `trusted`, `untrusted`, or None when
    # not decided (not read since it changed, not ready, or a permission lookup failed); only a trusted issue is ready
    trust: Mapped[str | None] = mapped_column(String(20))
    untrusted_by: Mapped[str | None] = mapped_column(String(100))  # who made it untrusted; None: fact cannot tell
    untrusted_how: Mapped[str | None] = mapped_column(String(20))  # `author`, `label` or `edit`
    trust_held_for: Mapped[str | None] = mapped_column(String(130))  # the `<how>:<login>` it was held for, once
    # the routing error a scheduled start held it for, once (`fact.api.routing_holds`), and the build id of the version
    # that answered it (None: none answered, a timeout); a new config version made current releases it
    route_held_for: Mapped[str | None] = mapped_column(Text)
    route_held_build: Mapped[str | None] = mapped_column(String(200))
    # an internal task's (`fact:<project>/<name>`), whose row is its truth: a scheduled task's file, as last read
    body: Mapped[str | None] = mapped_column(Text)  # the task body inline
    prompt: Mapped[str | None] = mapped_column(String(200))  # else its body's prompt, `.fact/prompts/<prompt>.md`
    complexity: Mapped[str | None] = mapped_column(String(20))
    cron: Mapped[str | None] = mapped_column(String(100))  # 5 fields, UTC
    workflow: Mapped[str | None] = mapped_column(String(100))  # the workflow its runs take
    source_path: Mapped[str | None] = mapped_column(String(300))  # `.fact/schedules/<name>.yaml`
    due_since: Mapped[datetime | None] = _ts()  # the fire not consumed yet; None: not due
    # an internal task fact created (no cron): the project it works on when not its own, whose repositories its runs
    # clone; None: its own project
    subject: Mapped[str | None] = mapped_column(String(200))
    # a project's onboarding task's: New project's choices (`fact.core.onboarding.OnboardingChoices`), which its runs
    # (Restart's too) take as `RunInput.onboarding_choices`; None on any other task
    onboarding_choices: Mapped[dict[str, Any] | None] = mapped_column(JSON)


class TaskCursor(Base):
    """
    The sync's place in one task repository: the changes phase's `since` and its ETag, the crawl's lap, the budgets.

    The crawl lists the repository whole from time to time (`fact.api.sync.crawl`): `crawl_page` is the next page of
    the lap going on (None: no lap), `crawl_done_at` when the last lap finished (None: never).
    """

    __tablename__ = "task_cursors"

    repo: Mapped[str] = mapped_column(String(300), primary_key=True)  # "owner/repo"
    since: Mapped[datetime | None] = _ts()  # None: the next pass reads the repository whole
    etag: Mapped[str | None] = mapped_column(String(200))  # of the first page read with `since`
    crawl_page: Mapped[int | None] = mapped_column(Integer)
    crawl_done_at: Mapped[datetime | None] = _ts()
    # GitHub's rate limits last seen through this repository's token: {"core": {"remaining": n, "reset": epoch}, ...}
    budgets: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = _ts(nullable=False, default_now=True)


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
    queued_at: Mapped[datetime | None] = _ts()
    started_at: Mapped[datetime | None] = _ts()
    ended_at: Mapped[datetime | None] = _ts()
    wait_seconds: Mapped[float] = mapped_column(Float, default=0)
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)  # every prompt token: fresh input plus cache
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    cache_read_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # part of tokens_in
    cache_write_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # part of tokens_in
    cost_usd: Mapped[Decimal | None] = mapped_column(USD)  # as the harness reported it; NULL when it reported none
    usage_partial: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())  # session cut short
    turns: Mapped[int | None] = mapped_column(Integer)  # agent steps: model calls over the whole session
    peak_context_tokens: Mapped[int | None] = mapped_column(Integer)  # agent steps: the input of the largest turn
    log_ref: Mapped[str | None] = mapped_column(Text)
    transcript_ref: Mapped[str | None] = mapped_column(Text)
    inputs: Mapped[dict[str, Any] | None] = mapped_column(JSON)  # what the attempt received (`fact.worker.step_inputs`)
    # an agent step's: every instruction a person gave that its session received (`fact.core.conversation.StepInstruction`)
    instructions: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON)
    outputs: Mapped[dict[str, Any] | None] = mapped_column(JSON)


class Notification(Base):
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


class AuditEntry(Base):
    """
    One action a person took, appended by `fact.api.audit.record` and never updated: the audit log.

    `actor` is the person's `users.id`, never anonymized; `via` is `factory_admin` when a factory admin acted on a
    project they have no role on. `project_id` is the project acted on (None for a factory-wide action, and for a
    project's own deletion, whose name is in `subject`); a project's rows go with it (`fact.api.project_delete`).
    """

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = _ts(nullable=False, default_now=True)
    actor: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    via: Mapped[str | None] = mapped_column(String(20))  # `factory_admin` (`fact.core.enums.AuditVia`)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"), index=True)
    action: Mapped[str] = mapped_column(String(50))  # `run.stop`, `gate.answer`, ... (`fact.api.audit`)
    subject: Mapped[str] = mapped_column(String(300))  # what it was done to: a run id, a task key, a project name
    detail: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, server_default="{}")


class SchedulerSwitch(Base):
    """Dev only: whether `start_next` starts new work (`fact scheduler on|off`); one row (`id` 1), none means on."""

    __tablename__ = "scheduler_switch"

    id: Mapped[int] = mapped_column(primary_key=True)
    on: Mapped[bool] = mapped_column(Boolean)
    updated_at: Mapped[datetime] = _ts(nullable=False, default_now=True)


class UsageGateAnswer(Base):
    """
    Retired: the API's usage gate kept its last answer here (table `usage_gate`).

    Nothing reads or writes it since runners advertise their capacity (`fact.core.capacity`); the table stays until a
    breaking migration drops it.
    """

    __tablename__ = "usage_gate"

    id: Mapped[int] = mapped_column(primary_key=True)
    answer: Mapped[dict[str, Any]] = mapped_column(JSON)
    stalls: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = _ts(nullable=False, default_now=True)


class PoolLock(Base):
    """
    The lease that serializes `start_next` for one runner pool (`fact.api.pool_lock`): a row while a call holds it.

    `again` asks the holder to run once more before it lets go: a call that found the pool held set it.
    """

    __tablename__ = "pool_locks"

    pool: Mapped[str] = mapped_column(String(200), primary_key=True)
    holder: Mapped[str] = mapped_column(String(32))
    expires_at: Mapped[datetime] = _ts(nullable=False)  # a holder that died lets go here
    again: Mapped[bool] = mapped_column(Boolean, default=False)


class PoolRequest(Base):
    """On Postgres, `PoolLock.again`: a call found the pool's advisory lock held (`fact.api.pool_advisory`)."""

    __tablename__ = "pool_requests"

    pool: Mapped[str] = mapped_column(String(200), primary_key=True)
    requested_at: Mapped[datetime] = _ts(nullable=False, default_now=True)

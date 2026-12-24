"""
ORM models of the task mirror (`fact.api.mirror`): its tasks, and the sync's place in each task repository.

Only Postgres-compatible column types, like `fact.core.models`.
"""

from datetime import datetime
from typing import Any

from fact.core.db import Base
from fact.core.model_columns import _ts
from sqlalchemy import JSON, Boolean, Index, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column


class MirroredTask(Base):
    """
    One task of the task mirror, as last read from its tracker (`fact.api.mirror`); a cache, never the truth.

    An internal task's row (`fact:<project>/<name>`: a scheduled task, with a cron, or one fact created, without) is the
    exception: its source is the factory, so the row is its truth, its labels written by fact alone
    (`fact.core.tasks.internal`).

    A full row is an issue carrying a `fact:*` label in a project's task repository (or an internal task); a
    `minimal` row is an issue a full row references (parent, sub-issue, blocker, `Depends on`), kept for its state.
    Keys are compared case-insensitively. `waiting_on`, `gated_by` and the `waits_on_*` are stored, recomputed
    whenever a task or one it depends on changes (`fact.api.mirror.compute`).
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
    # when the task was created: the tracker's, once read from it; fact's, for an internal task (product analytics)
    created_at: Mapped[datetime | None] = _ts(default_now=True)
    labels: Mapped[list[str]] = mapped_column(JSON, default=list)
    priority: Mapped[str] = mapped_column(String(10), default="medium")
    work_type: Mapped[str | None] = mapped_column(String(20))  # its `type:*` label other than `type:epic`
    parent: Mapped[str | None] = mapped_column(String(300))  # the parent's key
    sub_issues: Mapped[list[str]] = mapped_column(JSON, default=list)  # every sub-issue's key, closed ones too
    blockers: Mapped[list[str]] = mapped_column(JSON, default=list)  # blocked-by links
    depends_on: Mapped[list[str]] = mapped_column(JSON, default=list)  # parsed `Depends on` lines
    # unused, never read or written beyond its default: a task is ordered by its own `priority`; dropping it would break
    effective_priority: Mapped[str] = mapped_column(String(10), default="medium")
    depth: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # unused, kept: dropping it would break
    waiting_on: Mapped[list[str]] = mapped_column(JSON, default=list)  # dependencies not done, in order
    gated_by: Mapped[str | None] = mapped_column(String(300))  # an issue's nearest ancestor not marked ready
    # what a query cannot read of `waiting_on` (None: not computed yet): whether one of them is still open (the others
    # closed without completing), and whether all of them are its own open sub-issues
    waits_on_open: Mapped[bool | None] = mapped_column(Boolean)
    waits_on_sub_issues: Mapped[bool | None] = mapped_column(Boolean)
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
    # the `route` call a scheduled start left running, whose answer the next one reads (`fact.api.kept_routes`): its
    # Temporal workflow id, the build id of the version then current (None: none was) and when it was called
    route_call_id: Mapped[str | None] = mapped_column(String(400))
    route_call_build: Mapped[str | None] = mapped_column(String(200))
    route_called_at: Mapped[datetime | None] = _ts()
    # an internal task's (`fact:<project>/<name>`), whose row is its truth: a scheduled task's file, as last read
    # the task body inline; most of a row's bytes, so a query that uses it asks (`undefer`) and any other read raises
    body: Mapped[str | None] = mapped_column(Text, deferred=True, deferred_raiseload=True)
    prompt: Mapped[str | None] = mapped_column(String(200))  # else its body's prompt, `.fact/prompts/<prompt>.md`
    complexity: Mapped[str | None] = mapped_column(String(20))
    cron: Mapped[str | None] = mapped_column(String(100))  # 5 fields, UTC
    workflow: Mapped[str | None] = mapped_column(String(100))  # the workflow its runs take
    source_path: Mapped[str | None] = mapped_column(String(300))  # `.fact/schedules/<name>.yaml`
    due_since: Mapped[datetime | None] = _ts()  # the fire not consumed yet; None: not due
    switched_on_at: Mapped[datetime | None] = _ts()  # a scheduled task's last switch from off to on; None: never
    # unused since a project's choices are its own (`Project.onboarding_choices`) and onboarding runs nothing; dropped
    # later
    onboarding_choices: Mapped[dict[str, Any] | None] = mapped_column(JSON)

    # keys are compared case-insensitively (`lower(key) = ...`): without it each lookup reads every row
    __table_args__ = (Index("ix_tasks_key_lower", func.lower(key)),)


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


class SyncLease(Base):
    """
    One of the task sync service's leases (`fact.api.sync.lease`): `full_pass`, or `first_sync`, one project at a time.

    A holder takes the row while it is free or its `expires_at` passed (its holder died), and renews it while it works.
    The row stays once released: `started_at` and `ended_at` say when the last pass started and whether it ended (None:
    it was cut, and starts again at once), so a restart keeps the interval.
    """

    __tablename__ = "sync_leases"

    name: Mapped[str] = mapped_column(String(50), primary_key=True)  # `full_pass`, `first_sync`
    holder: Mapped[str | None] = mapped_column(String(100))  # the process holding it; None: free
    expires_at: Mapped[datetime | None] = _ts()  # past this its holder is dead, and another takes it over
    # what it reads now: the full pass's task repository, the first sync's project; None: nothing of one
    subject: Mapped[str | None] = mapped_column(String(300))
    started_at: Mapped[datetime | None] = _ts()  # when the last pass started; None: never
    ended_at: Mapped[datetime | None] = _ts()  # when it ended; None: it has not (running, or cut)
    check_in_id: Mapped[str | None] = mapped_column(String(100))  # the Sentry check-in of a pass not ended yet

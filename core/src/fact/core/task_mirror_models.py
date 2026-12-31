"""
ORM models of the task mirror (`fact.api.mirror`): its tasks, the issues to read, the sync's place in each repository.

Only Postgres-compatible column types, like `fact.core.models`.
"""

from collections.abc import Iterable
from datetime import datetime
from enum import StrEnum
from typing import Any

from fact.core.db import Base
from fact.core.model_columns import _ts
from fact.core.types import Priority
from sqlalchemy import JSON, Boolean, ForeignKey, Index, Integer, String, Text, false, func
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates


class TaskLinkType(StrEnum):
    """What a task's link says of the task it names: its parent, its sub-issue, its blocker, or a `Depends on`."""

    PARENT = "parent"
    SUB_ISSUE = "sub_issue"
    BLOCKER = "blocker"
    DEPENDS_ON = "depends_on"


class TaskLink(Base):
    """
    One link of a mirrored task to a task it names, by key: the named task may not be mirrored.

    "What a task names" reads the primary key, "who names this task" the index on `lower(named_key)`. A link is part of
    its task's row and goes with it (`ON DELETE CASCADE`: a factory of an earlier version deletes tasks without knowing
    of their links).
    """

    __tablename__ = "task_links"

    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True)
    link_type: Mapped[str] = mapped_column(String(20), primary_key=True)  # a `TaskLinkType`
    named_key: Mapped[str] = mapped_column(String(300), primary_key=True)  # as the tracker spells it
    position: Mapped[int] = mapped_column(Integer, default=0)  # its place among the task's links of its type

    __table_args__ = (Index("ix_task_links_named_key_lower", func.lower(named_key)),)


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

    What a task names is in `links`: `sub_issues`, `blockers` and `depends_on` read and write it, and setting `parent`
    keeps its link. The links are read only when asked for (`fact.api.mirror.links.load_links`); using them unread raises.
    """

    __tablename__ = "tasks"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(300), unique=True)  # `gh:owner/repo#12`, `fact:<project>/<name>`
    project: Mapped[str | None] = mapped_column(String(200), index=True)  # None on a minimal row
    repo: Mapped[str | None] = mapped_column(
        String(300), index=True
    )  # the issue's repository; None for an internal task
    node_id: Mapped[str | None] = mapped_column(String(100))  # GitHub's GraphQL id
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
    priority: Mapped[Priority] = mapped_column(String(10), default="medium")
    work_type: Mapped[str | None] = mapped_column(String(20))  # its `type:*` label other than `type:epic`
    parent: Mapped[str | None] = mapped_column(String(300))  # the parent's key, also a link
    links: Mapped[list[TaskLink]] = relationship(cascade="all, delete-orphan", passive_deletes=True, lazy="raise")
    # unused, never read or written beyond their default: `links` replaced them; dropping them would break
    unused_sub_issues: Mapped[list[str]] = mapped_column(
        "sub_issues", JSON, default=list, deferred=True, deferred_raiseload=True
    )
    unused_blockers: Mapped[list[str]] = mapped_column(
        "blockers", JSON, default=list, deferred=True, deferred_raiseload=True
    )
    unused_depends_on: Mapped[list[str]] = mapped_column(
        "depends_on", JSON, default=list, deferred=True, deferred_raiseload=True
    )
    # unused, never read or written beyond its default: a task is ordered by its own `priority`; dropping it would break
    effective_priority: Mapped[str] = mapped_column(String(10), default="medium")
    depth: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # unused, kept: dropping it would break
    waiting_on: Mapped[list[str]] = mapped_column(JSON, default=list)  # dependencies not done, in order
    gated_by: Mapped[str | None] = mapped_column(String(300))  # an issue's nearest ancestor not marked ready
    # what a query cannot read of `waiting_on` (None: not computed yet): whether one of them is still open (the others
    # closed without completing), and whether all of them are its own open sub-issues
    waits_on_open: Mapped[bool | None] = mapped_column(Boolean)
    waits_on_sub_issues: Mapped[bool | None] = mapped_column(Boolean)
    # links the tracker shows the issue has, but not what they name (a repository fact cannot see), as last read
    hidden_blocker: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    hidden_sub_issue: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # computed as `waiting_on` is: it has one of them, or an ancestor a hidden blocker
    waits_on_hidden: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    updated_at: Mapped[datetime | None] = _ts()  # the tracker's
    synced_at: Mapped[datetime | None] = _ts()  # last written from the tracker
    relations_synced_at: Mapped[datetime | None] = _ts()  # last written with its relations
    held_for: Mapped[str | None] = mapped_column(
        String(300)
    )  # the unreadable reference it was held for, once, or `hidden`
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
    # the workflow `route` last chose for it, the build id of the version that did, and when: what its next run needs is
    # known before it is routed again (`fact.api.version_needs`). Stale once the task or the version changed
    routed_workflow: Mapped[str | None] = mapped_column(String(200))
    routed_build: Mapped[str | None] = mapped_column(String(200))
    routed_at: Mapped[datetime | None] = _ts()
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
    # a session task's: what its chat was opened on, set by its first message (`fact.api.chat_about.ChatAbout`); None:
    # nothing in particular
    chat_about: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    # unused since a project's choices are its own (`Project.onboarding_choices`) and onboarding runs nothing; dropped
    # later
    onboarding_choices: Mapped[dict[str, Any] | None] = mapped_column(JSON)

    # keys are compared case-insensitively (`lower(key) = ...`): without it each lookup reads every row
    __table_args__ = (Index("ix_tasks_key_lower", func.lower(key)),)

    def close(self, reason: str, now: datetime) -> None:
        """Close the row with `reason`, at `now`: its state, reason and time always move together."""
        self.state, self.close_reason, self.closed_at = "closed", reason, now

    def reopen(self) -> None:
        """Make the row open, without a reason or a closing time; one already open is left unchanged."""
        self.state, self.close_reason, self.closed_at = "open", None, None

    def named(self, link_type: TaskLinkType) -> list[str]:
        """Return the keys the task names with its links of `link_type`, in their order."""
        links = [link for link in self.links if link.link_type == link_type]
        return [link.named_key for link in sorted(links, key=lambda link: link.position)]

    def name(self, link_type: TaskLinkType, keys: Iterable[str]) -> None:
        """Make the task's links of `link_type` name `keys`, in order, touching only the links that differ."""
        have = {link.named_key: link for link in self.links if link.link_type == link_type}
        for position, key in enumerate(distinct_keys(keys)):
            link = have.pop(key, None)
            if link is None:
                self.links.append(TaskLink(link_type=link_type, named_key=key, position=position))
            elif link.position != position:
                link.position = position
        for gone in have.values():
            self.links.remove(gone)

    @validates("parent")
    def _link_parent(self, _attribute: str, key: str | None) -> str | None:
        self.name(TaskLinkType.PARENT, [key] if key else [])
        return key

    @property
    def linked_parent(self) -> str | None:
        """The parent as its link names it: None while a parent set before the links were stored has none."""
        return next(iter(self.named(TaskLinkType.PARENT)), None)

    @property
    def sub_issues(self) -> list[str]:
        """Every sub-issue's key, closed ones too."""
        return self.named(TaskLinkType.SUB_ISSUE)

    @sub_issues.setter
    def sub_issues(self, keys: Iterable[str]) -> None:
        self.name(TaskLinkType.SUB_ISSUE, keys)

    @property
    def blockers(self) -> list[str]:
        """The keys of its blocked-by links."""
        return self.named(TaskLinkType.BLOCKER)

    @blockers.setter
    def blockers(self, keys: Iterable[str]) -> None:
        self.name(TaskLinkType.BLOCKER, keys)

    @property
    def depends_on(self) -> list[str]:
        """The keys its body's `Depends on` lines name."""
        return self.named(TaskLinkType.DEPENDS_ON)

    @depends_on.setter
    def depends_on(self, keys: Iterable[str]) -> None:
        self.name(TaskLinkType.DEPENDS_ON, keys)


def distinct_keys(keys: Iterable[str]) -> list[str]:
    """`keys` without repeats, compared case-insensitively: the first spelling, in order."""
    first: dict[str, str] = {}
    for key in keys:
        first.setdefault(key.lower(), key)
    return list(first.values())


class TaskToRead(Base):
    """
    One issue of the to-read list (`fact.api.mirror.to_read`): to be read again from its tracker, whoever added it.

    One row per issue, however often it is added. `mark` is new at each addition: a reader takes the issue off the list
    only while the mark is the one it read, so an issue added again meanwhile stays, and is read again.
    """

    __tablename__ = "tasks_to_read"

    key: Mapped[str] = mapped_column(String(300), primary_key=True)  # lower-cased: `gh:owner/repo#12`
    repo: Mapped[str] = mapped_column(String(300), index=True)  # lower-cased: issues are read a repository at a time
    mark: Mapped[str] = mapped_column(String(32))
    # only the daily comparison added it: what reading it changes is a correction, logged as one
    by_comparison: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    added_at: Mapped[datetime] = _ts(nullable=False, default_now=True)  # when it came on the list: the oldest first
    failures: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # reads that failed so far
    read_after: Mapped[datetime | None] = _ts()  # when a failed read is tried again; None: now


class TaskCursor(Base):
    """
    The sync's place in one task repository: the changes phase's `since` and its ETag, the comparison's, the budgets.

    The comparison lists the repository's open tasks once a day (`fact.api.sync.compare`), over as many passes as it
    takes: `compare_started_at` is when the one going on started (None: none is), `compare_after` GitHub's cursor of
    its next page and `compare_created_after` the creation of the last issue listed (None: from the first).
    """

    __tablename__ = "task_cursors"

    repo: Mapped[str] = mapped_column(String(300), primary_key=True)  # "owner/repo"
    since: Mapped[datetime | None] = _ts()  # None: its first comparison has not started, which sets it
    etag: Mapped[str | None] = mapped_column(String(200))  # of the first page read with `since`
    crawl_page: Mapped[int | None] = mapped_column(Integer)  # unused, kept with the next: dropping them would break
    crawl_done_at: Mapped[datetime | None] = _ts()
    compare_started_at: Mapped[datetime | None] = _ts()
    compare_after: Mapped[str | None] = mapped_column(String(500))
    compare_created_after: Mapped[datetime | None] = _ts()
    compared_at: Mapped[datetime | None] = _ts()  # when the last comparison ended; None: none ever did
    # GitHub's rate limits last seen through this repository's token: {"core": {"remaining": n, "reset": epoch}, ...}
    budgets: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = _ts(nullable=False, default_now=True)


class SyncLease(Base):
    """
    One of the task sync's leases (`fact.api.sync.lease`), one per repository being read, and the `daily` row.

    The leases are the to-read list's (`fact.api.sync.read_list`): one batch of a repository at a time, whoever reads it.
    A holder takes the row while it is free or its `expires_at` passed (its holder died), and renews it while it works.
    `daily` keeps in `started_at` when the work about no project last ran (`fact.api.sync.daily`). A project's pass is
    held on the project's own row (`fact.core.project_sync_models`).
    """

    __tablename__ = "sync_leases"

    name: Mapped[str] = mapped_column(String(50), primary_key=True)  # `daily`, `to_read:<hash>`
    holder: Mapped[str | None] = mapped_column(String(100))  # the process holding it; None: free
    expires_at: Mapped[datetime | None] = _ts()  # past this its holder is dead, and another takes it over
    subject: Mapped[str | None] = mapped_column(String(300))  # the repository it reads now; None: none
    started_at: Mapped[datetime | None] = _ts()  # when the day's work last started; None: never
    ended_at: Mapped[datetime | None] = _ts()  # unused, as the next
    check_in_id: Mapped[str | None] = mapped_column(String(100))

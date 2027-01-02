"""
Groups of columns `fact.core.models` mixes into its tables, each about one part of fact.

What a project's row and a run's keep of its pauses and its quiet times (`fact.api.quiet`), which are themselves never
stored, what a run's keeps of its files once they are old (`fact.api.sync.run_files`), its handoff note, and why a
notification asks.
"""

from datetime import datetime
from typing import Any

from fact.core.model_columns import _ts
from sqlalchemy import JSON, Boolean, Index, String, Text, false, text
from sqlalchemy.orm import Mapped, declared_attr, mapped_column


class QuietTimes:
    """Columns of `projects`."""

    # when a person paused it (`projects.paused`): a scheduled task whose cron fired since is due on resume
    # (`fact.api.missed_fires`); None while it is not paused
    paused_at: Mapped[datetime | None] = _ts()
    # when a person last caught it up from GitHub while it was quiet (`fact.api.sync.catch_up`)
    caught_up_at: Mapped[datetime | None] = _ts()
    # when a runner was first told to stop serving it, as it was quiet; None once a runner serves a version of it again.
    # It may be awake meanwhile, its runners still loading it: a start by hand waits for them then
    left_out_at: Mapped[datetime | None] = _ts()


class WaitingStart:
    """Columns of `runs`: what its start asked."""

    # a start waiting for a runner to serve its project, quiet until then (`fact.api.waiting_starts`); None: started
    waiting_start: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))
    # the choice a chat's run started on, among its step's (`fact.core.chat_choices`): its pool has that one's harness
    choice: Mapped[str | None] = mapped_column(String(100))


class SlotAsked:
    """Columns of `runs`: what it asks of the slot it waits for."""

    # while it asks for a slot: the harnesses its next session can use, when it said
    # (`fact.core.harness_needs.SessionNeed`); None: its workflow's needs alone
    slot_harnesses: Mapped[list[Any] | None] = mapped_column(JSON(none_as_null=True))


class NotificationReasons:
    """Columns of `notifications` its sender records apart from its title and body: why it asks, from which step, and how it shows."""

    # a `task_held`'s: why its task is held, in a few words; None when it says what to do instead
    held_reason: Mapped[str | None] = mapped_column(Text)
    # a `prs_ready`'s: why its PRs need a person's review; None without any
    review_reasons: Mapped[list[str] | None] = mapped_column(JSON(none_as_null=True))
    # a `secret_scrubbed`'s: the step that posted or pushed; None when it has no row
    step_id: Mapped[str | None] = mapped_column(String(32))
    # a `step_notice`'s icon (`fact.core.notices.NotificationIcon`); None: its severity's
    icon: Mapped[str | None] = mapped_column(String(30))
    # a `step_notice`'s chat to start from it (`fact.core.notices.NotificationChat`); None: it offers none
    chat: Mapped[dict[str, str] | None] = mapped_column(JSON(none_as_null=True))


class EndedRun:
    """Columns of `runs`: what stays of it once it ended."""

    # the note it leaves its task's next run, written at its end (`docs/spec/runs.md`, Handoff note); None: it left none.
    # Long text, so a query that uses it names it (or `undefer`) and any other read raises
    handoff_note: Mapped[str | None] = mapped_column(Text, deferred=True, deferred_raiseload=True)
    # when the hosted factory deleted its files, 30 days after it ended (`fact.api.sync.run_files`); None: it has not
    files_deleted_at: Mapped[datetime | None] = _ts()
    # unused, dropping it would be a breaking migration: the note is on the row
    handoff_kept: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), index=True)

    @declared_attr.directive
    @classmethod
    def __table_args__(cls) -> tuple[Index, ...]:
        """Index the runs whose files are due, the oldest first."""
        return (Index("ix_runs_files_deleted_at_ended_at", "files_deleted_at", "ended_at"),)


def task_run_indexes() -> tuple[Index, ...]:
    """Index a task's runs, by its key in any case, and the session runs by their end (`fact.api.chat_history`)."""
    sessions = text("trigger = 'plan'")
    return (
        Index("ix_runs_task_key_lower", text("lower(task_key)")),
        Index("ix_runs_sessions_ended_at", "ended_at", "id", sqlite_where=sessions, postgresql_where=sessions),
    )

"""What a project's row and a run's keep of its pauses and its quiet times (`fact.api.quiet`), which are themselves never stored."""

from datetime import datetime
from typing import Any

from fact.core.model_columns import _ts
from sqlalchemy import JSON
from sqlalchemy.orm import Mapped, mapped_column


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
    """Columns of `runs`."""

    # a start waiting for a runner to serve its project, quiet until then (`fact.api.waiting_starts`); None: started
    waiting_start: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))

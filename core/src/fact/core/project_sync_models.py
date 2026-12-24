"""The columns of `projects` its sync passes keep (`fact.api.sync.hold`), apart from the model for its size."""

from datetime import datetime

from fact.core.model_columns import UTCDateTime, _ts, utcnow
from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column


class ProjectSync:
    """When the project's next sync pass is due, who holds the one going, and the task repository it last read."""

    # indexed, so one narrow query tells whether a project is due, or late; None: never set, due at once. A pass sets the
    # next one as it starts; one that did not end (`sync_holder` still set, expired) leaves the project due all the same
    sync_due_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), index=True, default=utcnow)
    sync_started_at: Mapped[datetime | None] = _ts()  # when its last pass started; None: none did since it went live
    sync_holder: Mapped[str | None] = mapped_column(String(100))  # the pass that has it now; None: none
    sync_expires_at: Mapped[datetime | None] = _ts()  # past this its holder is dead, and another pass takes it over
    # its task repository as its config last named it, so another project's pass knows who syncs a repository without
    # reading this one's config or tasks: "" when its tasks are fact's own; None: its config was never read
    task_repo: Mapped[str | None] = mapped_column(String(300))

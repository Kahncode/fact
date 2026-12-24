"""What a project's row keeps of its quiet times (`fact.api.quiet`), which are themselves never stored."""

from datetime import datetime

from fact.core.model_columns import _ts
from sqlalchemy.orm import Mapped


class QuietTimes:
    """Columns of `projects`."""

    # when a person last caught it up from GitHub while it was quiet (`fact.api.sync.catch_up`)
    caught_up_at: Mapped[datetime | None] = _ts()
    # when a runner was first told to stop serving it, as it was quiet; None once a runner serves a version of it again.
    # It may be awake meanwhile, its runners still loading it: a start by hand waits for them then
    left_out_at: Mapped[datetime | None] = _ts()

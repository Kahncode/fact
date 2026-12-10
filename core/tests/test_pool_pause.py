"""A pool's pause holds only while it lasts; a pool's `blocks` is refused as an unknown field."""

from datetime import UTC, datetime, timedelta

import pytest
from fact.core.pool_pause import PoolPause
from fact.core.pools import RunnerPoolSettings
from pydantic import ValidationError

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)


def test_a_pause_holds_only_while_it_lasts_and_a_persons_until_resumed() -> None:
    timed = PoolPause(
        pool="acme/local", paused_until=NOW + timedelta(hours=1), reason="five_hour 91%", set_by="runner pc", set_at=NOW
    )
    persons = timed.model_copy(update={"paused_until": None, "set_by": "person ann"})

    assert (timed.active(NOW), timed.active(NOW + timedelta(hours=1))) == (True, False)
    assert persons.active(NOW + timedelta(days=365))
    assert timed.detail() == "pool acme/local is paused until 2026-12-02 13:00 UTC by runner pc: five_hour 91%"


def test_a_pool_with_blocks_is_refused() -> None:
    with pytest.raises(ValidationError, match="blocks"):
        RunnerPoolSettings.model_validate({"name": "cloud", "blocks": ["local"]})

"""A pool's pause holds it, and the pools whose `blocks` name it, only while it lasts; `blocks` is checked at load."""

from datetime import UTC, datetime, timedelta

import pytest
from fact.core.pool_pause import PoolPause, effective
from fact.core.pools import RunnerPoolSettings
from fact.core.settings import Settings
from pydantic import ValidationError

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
POOLS = [RunnerPoolSettings(name="local"), RunnerPoolSettings(name="cloud", blocks=["local"])]


def _pause(pool: str, minutes: int) -> PoolPause:
    return PoolPause(
        pool=pool, paused_until=NOW + timedelta(minutes=minutes), reason="five_hour 91%", set_by="runner pc", set_at=NOW
    )


@pytest.mark.parametrize(
    ("blocks", "refused"), [(["cloud"], "pool cloud cannot block itself"), (["gone"], "blocks unknown pools: gone")]
)
def test_blocks_naming_its_own_or_an_unknown_pool_is_refused_when_settings_load(
    blocks: list[str], refused: str
) -> None:
    with pytest.raises(ValidationError, match=refused):
        Settings(pools=[RunnerPoolSettings(name="local"), RunnerPoolSettings(name="cloud", blocks=blocks)])


def test_a_pool_is_held_by_its_own_pause_or_a_blocking_pools_the_latest_and_only_while_it_lasts() -> None:
    own, blocking = _pause("local", 30), _pause("cloud", 60)

    assert effective("local", [own, blocking], POOLS, NOW) == blocking  # the later of the two
    assert effective("local", [own], POOLS, NOW) == own
    assert effective("cloud", [own], POOLS, NOW) is None  # `local` blocks nothing
    assert effective("local", [own, blocking], POOLS, NOW + timedelta(minutes=60)) is None  # both ended
    assert blocking.detail("local").startswith("pool local is paused until 2026-12-02 13:00 UTC by runner pc")

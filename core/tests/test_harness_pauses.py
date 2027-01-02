"""A pool is paused for a run while one of its sessions has no harness left there (`fact.core.pool_choice.pause_for`)."""

from datetime import UTC, datetime, timedelta

import pytest
from fact.core.capacity import RunnerSeen
from fact.core.harness_needs import HarnessOption, Needs
from fact.core.harness_pauses import HarnessPause
from fact.core.pool_choice import pause_for, pick, pick_for, pick_past_cap
from fact.core.pool_pause import PoolPause
from fact.core.scheduler import Hold, PoolLoad, SlotRequest

NOW = datetime(2027, 1, 2, 12, tzinfo=UTC)
CLAUDE, CODEX = HarnessOption(name="claude-code", label="Claude Code"), HarnessOption(name="codex", label="Codex")
BY_KEY = HarnessOption(name="claude-code", label="Claude Code", signs_in=False, secrets=("ANTHROPIC_API_KEY",))
GLM = HarnessOption(name="claude-code", label="Claude Code", signs_in=False, secrets=("ZAI_API_KEY",))
EITHER: Needs = ((CLAUDE, CODEX),)
ONLY_CLAUDE: Needs = ((CLAUDE, CODEX), (CLAUDE,))  # one of its sessions never falls back


def _paused(option: HarnessOption, hours: int = 1, *, since: datetime = NOW, pool: str = "a/high") -> HarnessPause:
    return HarnessPause(
        pool=pool,
        harness=option.key,
        label=str(option),
        paused_until=NOW + timedelta(hours=hours),
        reason="five_hour 91%",
        set_by="runner pc-1",
        set_at=since,
        since=since,
    )


def _pool(*paused: HarnessPause, name: str = "high", codex: str = "subscription", **extra: object) -> PoolLoad:
    runner = {"machine_id": "m", "slots": 2, "free": 2, "last_seen": NOW}
    seen = RunnerSeen.model_validate(runner | {"harness_sign_ins": {"claude-code": "subscription", "codex": codex}})
    fields = {"pool": f"a/{name}", "project": "a", "pool_type": "runners", "max_concurrent_runs": None}
    return PoolLoad.model_validate(fields | {"runners": [seen], "harness_pauses": paused} | extra)


def _ends(pool: PoolLoad, needs: Needs, *, kept: bool = False) -> int | None:
    """Return in how many hours what pauses the pool for the run ends; None when nothing does."""
    pause = pause_for(pool, needs, kept=kept)
    return None if pause is None or pause.paused_until is None else (pause.paused_until - NOW) // timedelta(hours=1)


@pytest.mark.parametrize(
    ("pool", "needs", "kept", "ends"),
    [
        (_pool(_paused(CLAUDE)), EITHER, False, None),
        (_pool(_paused(CLAUDE)), ONLY_CLAUDE, False, 1),
        (_pool(_paused(CLAUDE)), (), False, None),  # nothing known of what it needs
        (_pool(_paused(CLAUDE), codex="missing"), EITHER, False, 1),  # the other one is not there to fall back on
        (_pool(_paused(CLAUDE, 5), _paused(CODEX, 2)), EITHER, False, 2),  # the first to come back will do
        (_pool(_paused(CLAUDE, 5), _paused(CODEX, 2)), (*EITHER, (CLAUDE,)), False, 5),  # each session needs one
        (_pool(_paused(CLAUDE)), EITHER, True, 1),  # kept: the first of its list, though the other is free
        (_pool(_paused(CODEX)), EITHER, True, None),
        (_pool(_paused(CLAUDE), codex="missing"), ((CODEX, CLAUDE),), True, 1),  # the first the pool has
        (_pool(_paused(CLAUDE)), ((BY_KEY,),), False, None),  # each signs in with its own account
        (_pool(_paused(CLAUDE)), ((GLM,),), False, None),
        (_pool(_paused(BY_KEY)), ((CLAUDE,),), False, None),
        (_pool(_paused(BY_KEY)), ((GLM,),), False, None),
    ],
)
def test_a_pool_is_paused_for_a_run_while_a_session_has_every_harness_paused(
    pool: PoolLoad, needs: Needs, *, kept: bool, ends: int | None
) -> None:
    assert _ends(pool, needs, kept=kept) == ends


def test_a_run_that_can_fall_back_goes_to_the_highest_pool_and_another_to_the_next() -> None:
    pools = [_pool(_paused(CLAUDE), priority=10), _pool(name="low")]

    for needs, pool in ((EITHER, "a/high"), (ONLY_CLAUDE, "a/low")):
        for picked in (pick(pools, needs=needs), pick_past_cap(pools, needs)):
            assert picked.pool is not None
            assert picked.pool.pool == pool


def test_with_no_other_pool_the_hold_names_the_harness_and_the_end() -> None:
    picked = pick([_pool(_paused(CLAUDE))], needs=ONLY_CLAUDE)

    assert (picked.pool, picked.hold) == (None, Hold.POOL_PAUSED)
    assert "Claude Code" in picked.detail
    assert "2027-01-02 13:00 UTC" in picked.detail


def test_the_pools_own_pause_holds_every_run_whatever_it_can_fall_back_on() -> None:
    own = PoolPause(pool="a/high", paused_until=None, reason="holiday", set_by="person ada", set_at=NOW)

    assert pause_for(_pool(_paused(CLAUDE), pause=own), EITHER) == own


@pytest.mark.parametrize(("minutes", "granted"), [(-1, False), (1, True)])
def test_a_persons_run_is_spared_once_its_session_had_no_harness_left(minutes: int, *, granted: bool) -> None:
    pool = _pool(_paused(CLAUDE, since=NOW - timedelta(hours=1)), _paused(CODEX))  # the last one was paused now
    created = NOW + timedelta(minutes=minutes)
    request = SlotRequest(
        run_id="r", project="a", task_key="a/1", asked_at=NOW, by_person=True, created_at=created, needs=EITHER
    )

    assert (pick_for(request, [pool]).pool is not None) == granted
    low = _pool(name="low", priority=-1)
    assert pick_for(request, [pool, low]).pool == low  # one that is not paused first, spared or not

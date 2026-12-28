"""Only a pool with a harness for each of the run's sessions takes it (`fact.core.pool_choice`)."""

from datetime import UTC, datetime

import pytest
from fact.core.capacity import RunnerSeen
from fact.core.harness_needs import HarnessOption, Needs
from fact.core.pool_choice import pick, pick_for, pick_past_cap
from fact.core.pools import GITHUB_POOL
from fact.core.scheduler import Hold, PoolLoad, SlotRequest

SEEN = datetime(2026, 12, 28, tzinfo=UTC)
CLAUDE, CODEX = HarnessOption(name="claude-code", label="Claude Code"), HarnessOption(name="codex", label="Codex")
GLM = HarnessOption(name="claude-code", label="Claude Code", signs_in=False, secrets=("ZAI_API_KEY",))


def _runner(*signed_in: str, machine: str = "m", way: str = "subscription", lacks: tuple[str, ...] = ()) -> RunnerSeen:
    ways = {name: way if name in signed_in else "missing" for name in ("claude-code", "codex")}
    return RunnerSeen.model_validate(
        {
            "machine_id": machine,
            "slots": 2,
            "free": 2,
            "last_seen": SEEN,
            "harness_sign_ins": ways,
            "secrets_missing": list(lacks),
        }
    )


def _pool(name: str, *runners: RunnerSeen, priority: int = 0, **extra: object) -> PoolLoad:
    fields = {"pool_type": "docker", "max_concurrent_runs": 2, "runners": list(runners), **extra}
    return PoolLoad.model_validate({"pool": f"a/{name}", "project": "a", "priority": priority, **fields})


CODEX_FIRST = [_pool("codex", _runner("codex"), priority=10), _pool("claude", _runner("claude-code"))]


@pytest.mark.parametrize(
    ("needs", "pool"),
    [
        ((), "a/codex"),  # not known: any pool
        (((CLAUDE,),), "a/claude"),
        (((CLAUDE, CODEX),), "a/codex"),  # either: the highest
        (((CLAUDE,), (CLAUDE, CODEX)), "a/claude"),  # one pool for every session
    ],
)
def test_the_highest_pool_with_a_harness_for_each_session_takes_the_run(needs: Needs, pool: str) -> None:
    for picked in (pick(CODEX_FIRST, needs=needs), pick_past_cap(CODEX_FIRST, needs)):
        assert picked.pool is not None
        assert picked.pool.pool == pool


@pytest.mark.parametrize(
    ("needs", "detail"),
    [
        (((CLAUDE,),), "No runner pool has Claude Code"),
        (((GLM,),), "No runner pool has Claude Code (ZAI_API_KEY)"),
    ],
)
def test_with_no_pool_that_has_it_the_reason_names_the_missing_harness(needs: Needs, detail: str) -> None:
    pools = [_pool("codex", _runner("codex", lacks=("ZAI_API_KEY",)))]

    for picked in (pick(pools, needs=needs), pick_past_cap(pools, needs)):
        assert (picked.pool, picked.hold, picked.detail) == (None, Hold.HARNESS, detail)


def test_two_harnesses_in_two_pools_are_no_pool_with_both() -> None:
    picked = pick(CODEX_FIRST, needs=((CLAUDE,), (CODEX,)))

    assert picked.detail == "No runner pool has both Claude Code and Codex"


def test_a_pool_that_fits_but_is_full_or_not_connected_keeps_its_own_reason() -> None:
    codex = _pool("codex", _runner("codex"))
    full, gone = _pool("claude", _runner("claude-code"), slots=2), _pool("claude")

    assert pick([codex, full], needs=((CLAUDE,),)).hold == Hold.CAP
    assert pick([codex, gone], needs=((CLAUDE,),)).hold == Hold.RUNNERS


def test_a_pool_has_only_what_every_connected_machine_signs_in_to_either_way() -> None:
    one_lacks = _pool("mixed", _runner("claude-code", "codex"), _runner("claude-code", machine="n"))
    two_ways = _pool("ways", _runner("codex"), _runner("codex", machine="n", way="api key"))

    assert pick([one_lacks], needs=((CODEX,),)).hold == Hold.HARNESS
    assert pick([two_ways], needs=((CODEX,),)).pool == two_ways


def test_a_github_pool_has_no_machine_to_ask_so_it_takes_any_run() -> None:
    github = _pool("jobs", pool_type=GITHUB_POOL)

    assert pick([github], needs=((CLAUDE,),)).pool == github


def test_a_run_kept_to_a_pool_without_its_harness_waits_for_it_and_never_takes_another() -> None:
    kept = SlotRequest(run_id="r", project="a", task_key="a/1", asked_at=SEEN, needs=((CLAUDE,),), kept_pool="a/codex")

    picked = pick_for(kept, CODEX_FIRST)

    detail = "the run keeps to runner pool a/codex, which does not have Claude Code"
    assert (picked.pool, picked.hold, picked.detail) == (None, Hold.HARNESS, detail)

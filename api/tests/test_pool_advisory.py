"""`AdvisoryLease` (Postgres): a call that finds the pool held is never lost, even one landing as the holder lets go."""

import pytest
from fact.api.pool_advisory import AdvisoryLease
from fact.api.pool_lock import pool_lease
from fastapi import FastAPI

POOL = "acme"

pytestmark = pytest.mark.usefixtures("postgres_only")


async def test_a_call_finding_the_pool_held_makes_the_holder_run_once_more(app: FastAPI) -> None:
    holder = pool_lease(app.state.sessions, POOL)
    assert isinstance(holder, AdvisoryLease)
    assert await holder.acquire()

    assert not await AdvisoryLease(app.state.sessions, POOL).acquire()

    assert not await holder.release()  # it runs once more for the call it turned away
    assert await holder.release()
    after = AdvisoryLease(app.state.sessions, POOL)
    assert await after.acquire()  # let go: free for the next call
    await after.drop()


async def test_a_call_landing_just_before_the_holder_lets_go_is_not_lost(app: FastAPI) -> None:
    holder = AdvisoryLease(app.state.sessions, POOL)
    assert await holder.acquire()
    let_go = holder._let_go  # noqa: SLF001
    turned_away: list[bool] = []

    async def caller_comes_first() -> None:  # after the holder found no request, before it commits
        turned_away.append(not await AdvisoryLease(app.state.sessions, POOL).acquire())
        await let_go()

    holder._let_go = caller_comes_first  # type: ignore[method-assign]  # noqa: SLF001

    assert not await holder.release()  # it took the pool again to run for that call
    assert turned_away == [True]
    holder._let_go = let_go  # type: ignore[method-assign]  # noqa: SLF001
    assert await holder.release()

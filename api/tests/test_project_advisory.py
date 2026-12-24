"""`AdvisoryLease` (Postgres): a call that finds the project held is never lost, even one landing as the holder lets go."""

import pytest
from fact.api.project_advisory import AdvisoryLease
from fact.api.project_lock import project_lease
from fastapi import FastAPI
from sqlalchemy import func, select

PROJECT = "acme"

pytestmark = pytest.mark.usefixtures("postgres_only")


async def test_a_call_finding_the_project_held_makes_the_holder_run_once_more(app: FastAPI) -> None:
    holder = project_lease(app.state.sessions, PROJECT)
    assert isinstance(holder, AdvisoryLease)
    assert await holder.acquire()

    assert not await AdvisoryLease(app.state.sessions, PROJECT).acquire()

    assert not await holder.release()  # it runs once more for the call it turned away
    assert await holder.release()
    after = AdvisoryLease(app.state.sessions, PROJECT)
    assert await after.acquire()  # let go: free for the next call
    await after.drop()


async def test_a_call_landing_just_before_the_holder_lets_go_is_not_lost(app: FastAPI) -> None:
    holder = AdvisoryLease(app.state.sessions, PROJECT)
    assert await holder.acquire()
    let_go = holder._let_go  # noqa: SLF001
    turned_away: list[bool] = []

    async def caller_comes_first() -> None:  # after the holder found no request, before it commits
        turned_away.append(not await AdvisoryLease(app.state.sessions, PROJECT).acquire())
        await let_go()

    holder._let_go = caller_comes_first  # type: ignore[method-assign]  # noqa: SLF001

    assert not await holder.release()  # it took the project again to run for that call
    assert turned_away == [True]
    holder._let_go = let_go  # type: ignore[method-assign]  # noqa: SLF001
    assert await holder.release()


async def test_dropping_after_the_connection_died_raises_nothing_and_frees_the_project(app: FastAPI) -> None:
    holder = AdvisoryLease(app.state.sessions, PROJECT)
    assert await holder.acquire()
    held = holder._held  # noqa: SLF001
    assert held is not None
    pid = (await held.execute(select(func.pg_backend_pid()))).scalar_one()
    async with app.state.sessions() as admin:
        await admin.execute(select(func.pg_terminate_backend(pid)))

    await holder.drop()  # the error start_next is handling stays the one it raises

    after = AdvisoryLease(app.state.sessions, PROJECT)
    assert await after.acquire()
    await after.drop()

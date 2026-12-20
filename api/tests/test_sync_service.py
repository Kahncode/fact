"""The task sync service's full passes: one lease holder at a time, the interval kept across restarts, on both DBs."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fact.api.sync import service
from fact.api.sync.lease import FULL_PASS, TTL, Lease
from fact.api.sync.run import SyncReport
from fact.api.sync.service import Service, full_pass, serve
from fastapi import FastAPI
from sentry_stub import reporting
from starlette.datastructures import State

START = datetime(2026, 12, 1, 12, tzinfo=UTC)
HOUR = 3600.0


class Clock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now


class Passes:
    """`sync_and_start` as the service calls it: counts the passes, raises or stops the service when told."""

    def __init__(self) -> None:
        self.count = 0
        self.raises = False
        self.stop: asyncio.Event | None = None  # set during the pass: the service is stopped meanwhile

    async def __call__(self, _state: State, _app: Any, _deadline: Any, **_: Any) -> SyncReport:  # noqa: ANN401
        self.count += 1
        if self.stop is not None:
            self.stop.set()
        if self.raises:
            raise RuntimeError
        return SyncReport()


@pytest.fixture
def passes(monkeypatch: pytest.MonkeyPatch) -> Passes:
    fake = Passes()
    monkeypatch.setattr(service, "sync_and_start", fake)
    return fake


def _service(app: FastAPI, clock: Clock, holder: str = "one") -> Service:
    return Service(app.state, None, HOUR, 60, holder=holder, clock=clock)


async def test_two_holders_never_hold_the_lease_together_and_a_dead_ones_is_taken_over(app: FastAPI) -> None:
    clock = Clock()
    leases = [Lease(app.state.sessions, FULL_PASS, f"holder-{n}", clock) for n in range(6)]

    taken = await asyncio.gather(*(lease.acquire() for lease in leases))

    assert sum(taken) == 1
    holder = leases[taken.index(True)]
    other = leases[taken.index(False)]
    clock.now += TTL - timedelta(seconds=1)
    assert not await other.acquire()  # alive: it renews within the TTL
    clock.now += timedelta(seconds=2)
    assert await other.acquire()  # dead: taken over
    assert not await holder.update()  # the old holder learns it lost it


async def test_a_pass_is_due_an_hour_after_the_last_started_also_after_a_restart(app: FastAPI, passes: Passes) -> None:
    clock = Clock()
    assert await full_pass(_service(app, clock)) == HOUR

    clock.now += timedelta(minutes=10)
    restarted = _service(app, clock, holder="two")  # a new process

    assert await full_pass(restarted) == pytest.approx(HOUR - 600)
    assert passes.count == 1
    clock.now += timedelta(minutes=50)
    await full_pass(restarted)
    assert passes.count == 2  # noqa: PLR2004


async def test_a_pass_the_service_stopped_starts_again_at_once_its_check_in_closed(
    app: FastAPI, passes: Passes
) -> None:
    clock = Clock()
    stopped = _service(app, clock)
    passes.stop = stopped.stop
    with reporting() as sent:
        await full_pass(stopped)  # cut: the stop came while it ran
        passes.stop = None
        clock.now += timedelta(minutes=1)
        await full_pass(_service(app, clock, holder="two"))

    assert passes.count == 2  # noqa: PLR2004
    cut, closed, new, ended = sent.check_ins
    assert (cut["status"], closed["status"], closed["check_in_id"]) == ("in_progress", "ok", cut["check_in_id"])
    assert (new["status"], ended["status"], ended["check_in_id"]) == ("in_progress", "ok", new["check_in_id"])


async def test_a_pass_that_raised_checks_in_error_ends_and_waits_for_its_interval(app: FastAPI, passes: Passes) -> None:
    passes.raises = True
    with reporting() as sent:
        wait = await full_pass(_service(app, Clock()))

    assert wait == HOUR  # the service goes on: the next pass on its interval
    assert [c["status"] for c in sent.check_ins] == ["in_progress", "error"]


async def test_the_service_ends_once_stopped(app: FastAPI, passes: Passes) -> None:
    svc = _service(app, Clock())
    svc.stop.set()

    await asyncio.wait_for(serve(svc, grace=1), timeout=5)

    assert passes.count == 0

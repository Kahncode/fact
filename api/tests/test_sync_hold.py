"""One pass over a project at a time: its hold renewed, lost, and taken over once its holder died, on both databases."""

# ruff: noqa: F811 - fixtures imported from sync_service_env by name

import asyncio
from datetime import timedelta

import pytest
from fact.api.sync import renewal
from fact.api.sync.hold import Hold
from fact.api.sync.renewal import TTL, LostHoldError
from fact.api.sync.service import look_once
from fastapi import FastAPI
from sync_service_env import SOON, Clock, Passes, add_projects, alone, drain, passes, project_of, service_of  # noqa: F401 - fixtures


async def test_two_instances_never_pass_a_project_together_and_a_dead_ones_is_taken_over(
    app: FastAPI, passes: Passes
) -> None:
    await add_projects(app, "p")
    passes.block("p")
    clock = Clock()
    one, two = service_of(app, clock), service_of(app, clock)

    await asyncio.gather(look_once(one), look_once(two))

    assert len(one.passes) + len(two.passes) == 1
    (task,) = [*one.passes, *two.passes]
    task.cancel()  # it dies: nothing renews its hold any more, nor frees it
    await asyncio.wait({task}, timeout=SOON)
    one.passes.clear()
    two.passes.clear()
    dead = Hold(app.state.sessions, "p", clock)
    assert await dead.take(next_due=clock.now + timedelta(hours=1))
    clock.now += TTL - timedelta(seconds=1)
    await look_once(two)
    assert not two.passes  # alive: it renews within the TTL
    clock.now += timedelta(seconds=2)
    passes.blocked["p"].set()
    await look_once(two)
    assert len(two.passes) == 1  # dead: taken over, though its next pass was not due
    assert not await dead.renew()  # the old holder learns it lost it
    await drain(two)


class FailingRenewals(Hold):
    """A hold whose renewals raise `failures` times, the clock moving `step` each, then succeed."""

    def __init__(self, app: FastAPI, clock: Clock, failures: int, step: timedelta) -> None:
        super().__init__(app.state.sessions, "p", clock)
        self.clock, self.failures, self.step = clock, failures, step
        self.renewed = asyncio.Event()

    async def renew(self) -> bool:
        if self.failures:
            self.failures -= 1
            self.clock.now += self.step
            raise ConnectionError
        ours = await super().renew()
        self.renewed.set()
        return ours


async def test_a_renewal_that_raises_is_tried_again_and_the_project_stays_held(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    await add_projects(app, "p")
    monkeypatch.setattr(renewal, "RENEW", timedelta(0))
    held = FailingRenewals(app, Clock(), failures=1, step=timedelta(seconds=20))
    assert await held.take()

    async with held.held():
        await asyncio.wait_for(held.renewed.wait(), timeout=SOON)

    assert (await project_of(app, "p")).sync_holder == held.holder


async def test_renewals_failing_until_the_ttl_ran_out_lose_the_project(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    await add_projects(app, "p")
    monkeypatch.setattr(renewal, "RENEW", timedelta(0))
    held = FailingRenewals(app, Clock(), failures=10, step=TTL / 2)
    assert await held.take()

    with pytest.raises(LostHoldError):
        async with held.held():
            await asyncio.wait_for(asyncio.Event().wait(), timeout=SOON)

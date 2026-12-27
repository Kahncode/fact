"""One reader of a repository's to-read list at a time: its lease taken over once its holder died, on both databases."""

# ruff: noqa: F811 - fixtures imported from read_list_env by name

import asyncio
from datetime import timedelta
from typing import Any

import pytest
from fact.api.sync import read_list, renewal
from fact.api.sync.lease import Lease
from fact.api.sync.read_list import lease_name
from fact.api.sync.renewal import TTL
from fact.core.model_columns import utcnow
from fact.core.task_mirror_models import SyncLease
from fastapi import FastAPI
from mirror_github import REPO, MirrorGitHub
from read_list_env import add, github, read, settings  # noqa: F401 - fixtures
from sqlalchemy import update
from sync_service_env import SOON, Clock


async def test_two_holders_never_hold_the_lease_together_and_a_dead_ones_is_taken_over(app: FastAPI) -> None:
    clock = Clock()
    leases = [Lease(app.state.sessions, lease_name(REPO), f"holder-{n}", clock) for n in range(6)]

    taken = await asyncio.gather(*(lease.acquire(REPO) for lease in leases))

    assert sum(taken) == 1
    holder, other = leases[taken.index(True)], leases[taken.index(False)]
    clock.now += TTL - timedelta(seconds=1)
    assert not await other.acquire(REPO)  # alive: it renews within the TTL
    clock.now += timedelta(seconds=2)
    assert await other.acquire(REPO)  # dead: taken over
    assert not await holder.renew()  # the old holder learns it lost it


async def test_a_list_whose_reader_died_is_read_once_its_lease_expired(app: FastAPI, github: MirrorGitHub) -> None:
    await add(app, 1)
    clock = Clock()
    clock.now = utcnow()
    dead = Lease(app.state.sessions, lease_name(REPO), "dead", clock)
    assert await dead.acquire(REPO)
    assert (await read(app, github)).read == 0  # alive as far as anyone knows

    clock.now -= 2 * TTL
    assert await dead.renew()  # its last renewal, two TTLs ago

    assert (await read(app, github)).read == 1


async def test_a_reader_whose_lease_was_taken_over_stops_and_leaves_it_to_the_other(
    app: FastAPI, github: MirrorGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def taken_over(*_: Any) -> None:  # noqa: ANN401
        async with app.state.sessions() as session:
            await session.execute(update(SyncLease).where(SyncLease.name == lease_name(REPO)).values(holder="other"))
            await session.commit()
        await asyncio.wait_for(asyncio.Event().wait(), timeout=SOON)  # GitHub answers no more

    monkeypatch.setattr(renewal, "RENEW", timedelta(0))
    monkeypatch.setattr(read_list, "read_batch", taken_over)
    await add(app, 1)

    done = await read(app, github)

    assert (done.read, done.failed) == (0, False)
    async with app.state.sessions() as session:
        row = await session.get(SyncLease, lease_name(REPO))
        assert row is not None
        assert row.holder == "other"

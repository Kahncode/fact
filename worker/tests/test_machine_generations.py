"""Only a machine's newest worker generation advertises its slots, holds and runs, counting the others' workspaces."""

import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from fact.core import generations
from fact.core.subscription_usage import SubscriptionUsage
from fact.worker.capacity import Advertiser
from fact.worker.machine_generations import FRESH, MachineGenerations, heartbeat_path
from fact.worker.machine_slots import MachineSlots
from fact.worker.runner_pools import SLOTS_SUBDIR
from fact.worker.serving_holds import Serving, ServingHolds
from fact.worker.slots import Slots
from fact.worker.wake import Wake

POOL = "acme/pc"
SIZE = 12


class StandInApi:
    """What the API holds of each pool for the one machine: the last heartbeat wins (`fact.api.capacity.record`)."""

    def __init__(self) -> None:
        self.pools: dict[str, dict[str, Any]] = {}
        self.beats = 0

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.beats += 1
        for pool in json.loads(request.content)["pools"]:
            self.pools[pool["pool"]] = pool
        return httpx.Response(200, json={})


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    return tmp_path / "données runner"


def _generation(data_dir: Path) -> str:
    directory = generations.generations_dir(data_dir)
    generation = generations.create(directory, "a" * 40)
    generations.mark_started(directory, generation.id)
    return generation.id


def _advertiser(  # noqa: PLR0913 - one generation's runner, as `run_runner` builds it
    http: httpx.AsyncClient,
    data_dir: Path,
    generation: str,
    *,
    serving: Callable[[str], bool] | None,
    replaces: bool = True,
    runs: tuple[str, ...] = (),
) -> Advertiser:
    slots = Slots(POOL, MachineSlots(SIZE), data_dir / SLOTS_SUBDIR / f"{generation}-acme.pc.json")
    for run_id in runs:
        slots.claim(run_id, f"wf-{run_id}")
    holds = ServingHolds([POOL], replaces=replaces)
    if serving is not None:  # None: still starting
        holds.started(Serving(serving, lambda _project: True, lambda _pool: None), Wake())
    return Advertiser(
        http,
        "http://api.test",
        "pc",
        {POOL: slots},
        holds=holds,
        record=heartbeat_path(data_dir, generation),
        generations=MachineGenerations(data_dir, generation),
    )


@asynccontextmanager
async def _api() -> AsyncIterator[tuple[StandInApi, httpx.AsyncClient]]:
    api = StandInApi()
    async with httpx.AsyncClient(transport=httpx.MockTransport(api.handle)) as http:
        yield api, http


async def test_an_older_generation_that_refused_the_project_never_holds_the_newest_ones_pool(data_dir: Path) -> None:
    older, newest = _generation(data_dir), _generation(data_dir)
    async with _api() as (api, http):
        refused = _advertiser(http, data_dir, older, serving=lambda _p: False, runs=("run-a",))
        serving = _advertiser(http, data_dir, newest, serving=lambda _p: True, runs=("run-b", "run-c"))

        for _ in range(3):
            await serving.beat()
            await refused.beat()
            await refused.after_step(SubscriptionUsage())  # its agent step ending advertises nothing either

        pool = api.pools[POOL]
        assert (api.beats, pool["hold"], pool["free"]) == (3, None, SIZE - 3)
        assert pool["runs"] == ["run-a", "run-b", "run-c"]  # the older one's run under its pool, as the newest's
        assert not heartbeat_path(data_dir, older).exists()  # `fact runner status` reads the newest's alone
        assert json.loads(heartbeat_path(data_dir, newest).read_text(encoding="utf-8"))["pools"] == [pool]


async def test_a_gone_generations_slots_take_none_and_the_newest_still_holds_what_it_cannot_run(data_dir: Path) -> None:
    gone = _generation(data_dir)
    newest = _generation(data_dir)
    async with _api() as (api, http):
        _advertiser(http, data_dir, gone, serving=None, runs=("run-old",))  # its slots' record, on disk
        generations.generations_dir(data_dir).joinpath(f"{gone}.json").unlink()  # drained and deleted
        await _advertiser(http, data_dir, newest, serving=lambda _p: False).beat()

    pool = api.pools[POOL]
    assert (pool["runs"], pool["free"]) == ([], 0)
    assert pool["hold"] == "still getting the acme project ready"


async def test_a_new_generation_takes_over_at_its_first_heartbeat_with_no_gap_and_no_hold(data_dir: Path) -> None:
    older = _generation(data_dir)
    async with _api() as (api, http):
        current = _advertiser(http, data_dir, older, serving=lambda _p: True, replaces=False)
        newest = _generation(data_dir)  # recorded: its runner sends nothing until its workers have started
        await current.beat()
        before = api.beats
        assert before == 1  # the older one keeps the machine connected meanwhile

        starting = _advertiser(http, data_dir, newest, serving=None)  # it replaces the older one: no hold
        await starting.beat()
        await current.beat()

        assert (api.beats - before, api.pools[POOL]["hold"], api.pools[POOL]["free"]) == (1, None, SIZE)


def test_an_older_generation_advertises_again_once_the_newest_ones_heartbeat_is_stale(data_dir: Path) -> None:
    older, newest = _generation(data_dir), _generation(data_dir)
    record = heartbeat_path(data_dir, newest)
    record.parent.mkdir(parents=True)
    sent = datetime(2026, 12, 20, 10, tzinfo=UTC)
    record.write_text(json.dumps({"sent_at": sent.isoformat()}), encoding="utf-8")

    assert not MachineGenerations(data_dir, older, now=lambda: sent + FRESH).advertises()
    assert MachineGenerations(data_dir, older, now=lambda: sent + 2 * FRESH).advertises()

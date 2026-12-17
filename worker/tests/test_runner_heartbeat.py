"""A runner's heartbeat says, per pool, the runs holding its slots, its fact version and the secret names it lacks."""

from pathlib import Path

import httpx
from fact.core.version import VERSION
from fact.worker.capacity import Advertiser
from fact.worker.machine_slots import MachineSlots
from fact.worker.slots import Slots


async def test_each_pool_carries_its_held_runs_the_version_and_the_secret_names_it_lacks(tmp_path: Path) -> None:
    slots = Slots("acme/docker", MachineSlots(2), tmp_path / "slots.json")
    slots.claim("run-b", "wf-b")
    slots.claim("run-a", "wf-a")
    missing = {"acme/docker": ["CODEX_API_KEY"]}
    async with httpx.AsyncClient() as http:
        advertiser = Advertiser(http, "http://api.test", "pc-1", {"acme/docker": slots}, missing=missing)

        (pool,) = advertiser.heartbeat()["pools"]

    assert (pool["free"], pool["runs"], pool["version"]) == (0, ["run-a", "run-b"], VERSION)
    assert pool["missing_secrets"] == ["CODEX_API_KEY"]  # names only: the runner never sends a value

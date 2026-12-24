"""A runner's heartbeat says, per pool, the runs holding its slots, its fact version and the secret names it lacks."""

from pathlib import Path

import httpx
import pytest
from fact.core.version import VERSION
from fact.sdk import claude_code, harness, secret
from fact.worker.capacity import Advertiser
from fact.worker.machine_slots import MachineSlots
from fact.worker.slots import Slots


async def test_each_pool_carries_its_held_runs_the_version_and_the_secret_names_it_lacks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("LACKED_KEY_FOR_THIS_TEST", raising=False)
    monkeypatch.setenv("HELD_KEY_FOR_THIS_TEST", "held")
    slots = Slots("acme/docker", MachineSlots(2), tmp_path / "slots.json")
    slots.claim("run-b", "wf-b")
    slots.claim("run-a", "wf-a")
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "held")  # Claude Code signs in with it: its token is not missing
    env = {"HELD": secret("HELD_KEY_FOR_THIS_TEST"), "LACKED": secret("LACKED_KEY_FOR_THIS_TEST")}
    declared = {"acme/docker": [harness(command=["my-agent"], env=env), claude_code()]}
    async with httpx.AsyncClient() as http:
        advertiser = Advertiser(http, "http://api.test", "pc-1", {"acme/docker": slots}, harnesses=declared)

        (pool,) = advertiser.heartbeat()["pools"]

    assert (pool["free"], pool["runs"], pool["version"]) == (0, ["run-a", "run-b"], VERSION)
    assert pool["missing_secrets"] == ["LACKED_KEY_FOR_THIS_TEST"]  # names only: the runner never sends a value

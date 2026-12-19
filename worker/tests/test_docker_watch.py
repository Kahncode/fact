"""A runner on a `docker` pool without Docker stays up, holds its slots, refuses once and resolves once Docker answers."""

import json
from pathlib import Path

import httpx
from fact.core.refusals import RefusalWorker
from fact.core.runner_settings import RunnerPool
from fact.worker.capacity import Advertiser
from fact.worker.docker_watch import HOLD, DockerWatch
from fact.worker.machine_slots import MachineSlots
from fact.worker.refusals import Who
from fact.worker.sandboxes import DockerUnavailableError
from fact.worker.slots import Slots

KEY = "machine_refused:runner:kryopc:docker"


class Docker:
    """`docker info`, down until started."""

    def __init__(self) -> None:
        self.up = False

    async def __call__(self, _cwd: Path) -> None:
        if not self.up:
            msg = "Docker is not available (`docker info` exited 1)"
            raise DockerUnavailableError(msg)


def _slots(advertiser: Advertiser) -> list[dict]:
    keys = ("pool", "type", "slots", "free", "hold")
    return [{k: p[k] for k in keys} for p in advertiser.heartbeat()["pools"]]


async def test_a_runner_without_docker_holds_refuses_once_and_resolves_once_docker_answers(tmp_path: Path) -> None:
    calls: list[tuple[str, dict]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        calls.append((request.url.path, json.loads(request.content)))
        return httpx.Response(204)

    docker, holds = Docker(), {}
    slots = Slots("docker", MachineSlots(2), tmp_path / "slots.json", on_hold=lambda: "docker" in holds)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        who = Who(RefusalWorker.RUNNER, "kryopc", ("docker",))
        watch = DockerWatch(http, "http://api.test", who, ["docker"], holds, cwd=tmp_path, check=docker)
        pools = {"docker": RunnerPool(pool="acme/docker")}  # how it runs pool `docker`
        advertiser = Advertiser(http, "http://api.test", "kryopc", {"docker": slots}, holds=holds, pools=pools)

        await watch.check()
        await watch.check()  # still down: one refusal

        assert _slots(advertiser) == [{"pool": "docker", "type": "docker", "slots": 2, "free": 0, "hold": HOLD}]
        assert slots.free() == 0  # its slots poll for no run
        ((path, body),) = calls
        assert (path, body["project"], body["dedupe_key"]) == ("/api/v1/runner/notifications", None, KEY)
        assert body["title"] == "Runner `kryopc` (pool `docker`): Docker is not available"
        assert (body["refusal"]["class"], body["refusal"]["machine_id"]) == ("machine", "kryopc")

        docker.up = True
        await watch.check()

        assert _slots(advertiser) == [{"pool": "docker", "type": "docker", "slots": 2, "free": 2, "hold": None}]
        assert calls[1:] == [("/api/v1/runner/notifications/resolve", {"dedupe_key": KEY})]

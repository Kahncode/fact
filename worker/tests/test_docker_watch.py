"""A runner on a `docker` pool whose Docker does not work stays up, holds its slots, refuses once and resolves once it does."""

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from fact.core.runner_settings import RunnerPool
from fact.worker.capacity import Advertiser
from fact.worker.container_check import ContainersFailError
from fact.worker.docker_watch import HOLD, HOLD_CONTAINERS, DockerWatch
from fact.worker.machine_slots import MachineSlots
from fact.worker.refusals import Who
from fact.worker.runners.docker_failures import DockerFailures
from fact.worker.sandboxes import DockerUnavailableError
from fact.worker.slots import Slots

KEY = "machine_refused:runner:kryopc:docker"


class Docker:
    """`docker info`, down until started, and its test container, which starts unless `stuck`."""

    def __init__(self, *, up: bool = False) -> None:
        self.up, self.stuck = up, False
        self.tried = asyncio.Queue[None]()  # one item per test container

    async def try_container(self, _cwd: Path) -> None:
        self.tried.put_nowait(None)
        if self.stuck:
            msg = "Docker cannot start containers on this machine"
            raise ContainersFailError(msg)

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
        who = Who("kryopc", ("docker",))
        watch = DockerWatch(
            http,
            "http://api.test",
            who,
            ["docker"],
            holds,
            cwd=tmp_path,
            check=docker,
            try_container=docker.try_container,
        )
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


class Watched:
    """A runner's watch on `docker`, started while all is well, and what it sent since."""

    def __init__(self, http: httpx.AsyncClient, docker: Docker, sent: list[str], cwd: Path) -> None:
        self.docker, self.sent, self.failures = docker, sent, DockerFailures()
        self.holds: dict[str, str] = {}
        self.watch = DockerWatch(
            http,
            "http://api.test",
            Who("kryopc", ("docker",)),
            ["docker"],
            self.holds,
            cwd=cwd,
            check=docker,
            try_container=docker.try_container,
            failures=self.failures,
        )


@pytest.fixture
async def watched(tmp_path: Path) -> AsyncIterator[Watched]:
    sent: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        sent.append(request.url.path.removeprefix("/api/v1/runner/"))
        return httpx.Response(204)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        started = Watched(http, Docker(up=True), sent, tmp_path)
        await started.watch.check()  # the runner's start, which tries one container
        started.docker.tried.get_nowait()
        sent.clear()
        yield started


async def test_docker_that_answers_but_starts_no_container_holds_the_runner_until_one_starts(watched: Watched) -> None:
    docker, watch = watched.docker, watched.watch
    docker.stuck = True
    watched.failures.note(["run"], "no answer in 60 s")

    await watch.check()
    docker.tried.get_nowait()
    await watch.check()  # held: tried again though no command ran since
    docker.tried.get_nowait()

    assert watched.holds == {"docker": HOLD_CONTAINERS}
    assert watched.sent == ["notifications"]

    docker.stuck = False
    await watch.check()

    assert watched.holds == {}
    assert watched.sent == ["notifications", "notifications/resolve"]


async def test_a_container_is_tried_only_after_a_command_failed_and_one_that_starts_holds_nothing(
    watched: Watched,
) -> None:
    await watched.watch.check()
    assert watched.docker.tried.empty()  # all is well: `docker info` alone

    watched.failures.note(["run"], "exit 125")
    await watched.watch.check()
    await watched.watch.check()

    assert watched.docker.tried.qsize() == 1
    assert (watched.holds, watched.sent) == ({}, [])


async def test_a_failed_command_has_docker_checked_at_once(watched: Watched) -> None:
    running = asyncio.create_task(watched.watch.run(interval_s=3600))
    try:
        watched.failures.note(["run"], "no answer in 60 s")
        await watched.docker.tried.get()
    finally:
        running.cancel()

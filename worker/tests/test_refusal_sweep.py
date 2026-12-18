"""
A worker resolves the factory problems a previous process sent once nothing fails on them, as a restart forgets them.

Its first config round sweeps them (`RefusalBook.round_done`); a runner's Docker refusal goes at its first `docker
info` that passes (`DockerWatch`). A project sharing a served project's home is refused by home, whatever the order.
"""

import json
from dataclasses import replace
from pathlib import Path

import httpx
from config_world import NEW_SHA, OLD_SHA, World, _started, version
from fact.core.refusals import RefusalClass, RefusalWorker
from fact.worker.config_versions import ConfigVersions
from fact.worker.docker_watch import DockerWatch
from fact.worker.load_errors import IncompatibleProjectError
from fact.worker.refusals import Who, sweep_control, sweep_runner

API = "http://api.test"


async def test_the_first_round_sweeps_what_a_previous_process_sent_but_what_still_fails() -> None:
    pool = IncompatibleProjectError("names pool gpu", refusal_class=RefusalClass.FACTORY, cause="pool", subject="gpu")
    world = World(failing=[pool])
    versions = await _started(world)
    world.head = NEW_SHA

    await versions.check()
    await versions.check()  # swept once

    assert world.swept == [{"factory_refused:pool:gpu"}]


async def test_a_failed_sweep_is_tried_again_after_the_next_round() -> None:
    world = World()
    failures = [httpx.ConnectError("API down")]

    async def sweep(failing: set[str]) -> None:
        if failures:
            raise failures.pop()
        world.swept.append(failing)

    versions = ConfigVersions(replace(world.ops(), sweep=sweep), watch=lambda: True)
    await versions.start([version(OLD_SHA)], [])

    await versions.check()
    await versions.check()
    await versions.check()

    assert world.swept == [set()]


async def test_the_control_worker_sweeps_its_own_and_the_settings_problems_but_those_still_failing_or_a_runners() -> (
    None
):
    listed = [
        "factory_refused:fact_version:~9.0",  # the upgrade it needed is done
        "factory_refused:pool:gpu",  # still failing
        "machine_refused:control:git",
        "machine_refused:runner:kryopc:docker",  # a runner's own
        "version_refused:acme:abc:",  # a project's: resolved when it loads
    ]
    by_runner = {"class": "factory", "worker": "runner", "machine_id": "kryopc", "project": "acme"}
    sent = [{"dedupe_key": key} for key in listed]
    sent.append({"dedupe_key": "factory_refused:fact_version:~8.0", "refusal": by_runner})  # the runner's to resolve
    resolved: list[tuple[str, dict]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            items = [{"id": i, **item} for i, item in enumerate(sent)]
            return httpx.Response(200, json={"items": items, "count": len(items)})
        resolved.append((request.url.path, json.loads(request.content)))
        return httpx.Response(204)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        await sweep_control(http, API, {"factory_refused:pool:gpu"})

    assert resolved == [
        ("/api/v1/refusals/resolve", {"dedupe_key": "factory_refused:fact_version:~9.0"}),
        ("/api/v1/refusals/resolve", {"dedupe_key": "machine_refused:control:git"}),
    ]


async def test_a_runner_sweeps_its_own_machine_by_key_but_docker_and_what_still_fails() -> None:
    sent: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content)["dedupe_key"])
        return httpx.Response(204)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        who = Who(RefusalWorker.RUNNER, "kryopc", ("docker",))
        await sweep_runner(http, API, who, {"machine_refused:runner:kryopc:git"})

    assert sent == [
        "machine_refused:runner:kryopc:filesystem",
        "machine_refused:runner:kryopc:load",
        "machine_refused:runner:kryopc:secret",  # a secret since added to its .env
    ]


async def test_a_runner_restarted_once_docker_is_up_resolves_its_docker_refusal(tmp_path: Path) -> None:
    calls: list[tuple[str, dict]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        calls.append((request.url.path, json.loads(request.content)))
        return httpx.Response(204)

    async def docker_up(_cwd: Path) -> None:
        return None

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        who = Who(RefusalWorker.RUNNER, "kryopc", ("docker",))
        watch = DockerWatch(http, API, who, ["docker"], {}, cwd=tmp_path, check=docker_up)
        await watch.check()
        await watch.check()  # once

    assert calls == [("/api/v1/runner/notifications/resolve", {"dedupe_key": "machine_refused:runner:kryopc:docker"})]


async def test_a_twin_checked_before_the_project_serving_their_home_is_refused_by_home() -> None:
    """The home's `.fact/` moved: the twin's new build id is not the served project's old one, but its home is."""
    world = World(registry={"twin": "o/acme", "acme": "o/acme"})
    versions = ConfigVersions(world.ops(), watch=lambda: True)
    await versions.start([version(OLD_SHA)], [], homes={"twin": "o/acme", "acme": "o/acme"})  # the twin first
    world.head = NEW_SHA

    await versions.check()

    assert set(versions.current) == {"acme"}
    assert versions.current["acme"].home_sha == NEW_SHA
    assert [(r.project, r.refusal_class, r.cause) for r in world.refusals] == [
        ("twin", RefusalClass.FACTORY, "shared_home")
    ]

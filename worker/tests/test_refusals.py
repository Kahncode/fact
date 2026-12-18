"""A refused version is told once per version, a factory problem once per machine or setting, and a loaded version resolves its refusals."""

import json
from dataclasses import replace

import httpx
from fact.core.refusals import RefusalClass, RefusalWorker
from fact.worker.generation import Refused
from fact.worker.refusals import Who, notify_refused, resolve_key, resolve_refusals


async def test_a_refused_version_sends_one_error_notification_per_version() -> None:
    sent: list[dict] = []
    paths: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        paths.append(request.url.path)
        return httpx.Response(201, json={"id": len(sent)})

    sha = "a" * 40
    build = "sandbox 'base' failed to build: #5 DONE 0.4s"
    first = Refused("acme", build, sha, "base", RefusalClass.PROJECT, file=".fact/sandboxes/base/Dockerfile")
    restart = replace(first, error=build.replace("0.4s", "0.7s"))  # build output differs
    runner = Who(RefusalWorker.RUNNER, "kryopc", ("docker",))
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        await notify_refused(http, "http://api.test", [first])
        await notify_refused(http, "http://api.test", [restart], runner)  # a runner's own route

    assert paths == ["/api/v1/notifications", "/api/v1/runner/notifications"]
    assert (sent[0]["notification_type"], sent[0]["project"], sent[0]["body"]) == ("error", "acme", first.error)
    assert sent[0]["dedupe_key"] == sent[1]["dedupe_key"]  # the API keeps one per key: a restart repeats nothing
    assert sent[1]["refusal"] == {
        "class": "project",
        "worker": "runner",
        "machine_id": "kryopc",
        "pool": "docker",
        "home_sha": sha,
        "sandbox": "base",
        "file": ".fact/sandboxes/base/Dockerfile",
        "line": None,
        "project": None,  # its notification names its project
    }


async def test_a_factory_problem_is_one_notification_with_no_project_named_by_its_machine() -> None:
    sent: list[dict] = []

    def handle(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(204)

    docker = [Refused(p, "Docker is not available", "a" * 40, cause="docker", pool="docker") for p in ("a", "b")]
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        await notify_refused(http, "http://api.test", docker, Who(RefusalWorker.RUNNER, "kryopc"))
        await notify_refused(http, "http://api.test", docker[:1])  # the control worker: never its host name

    assert {s["dedupe_key"] for s in sent[:2]} == {"machine_refused:runner:kryopc:docker"}
    assert [s["project"] for s in sent] == [None, None, None]
    assert sent[0]["title"] == "Runner `kryopc` (pool `docker`): Docker is not available"
    assert (sent[2]["dedupe_key"], sent[2]["title"]) == (
        "machine_refused:control:docker",
        "Worker `control`: Docker is not available",
    )
    assert sent[0]["refusal"]["project"] is None  # a machine is of no project


async def test_a_runner_names_the_failing_projects_pool_even_one_joined_since_it_started() -> None:
    sent: list[dict] = []

    def handle(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(204)

    pools = {"_factory/docker": object()}
    who = Who(RefusalWorker.RUNNER, "kryopc", pools)
    pools["acme/default"] = object()  # joined while it runs
    disk = Refused("acme", "No such file or directory", cause="filesystem")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        await notify_refused(http, "http://api.test", [disk], who)

    assert sent[0]["refusal"]["pool"] == "acme/default"  # the API addresses it to the pool's project
    assert sent[0]["title"] == "Runner `kryopc` (pool `acme/default`): a disk or file-system error"


async def test_a_factory_refusal_names_the_project_whose_config_could_name_another_pool() -> None:
    sent: list[dict] = []

    def handle(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(201, json={"id": 1})

    pool = Refused("acme", "names pool gpu", "a" * 40, None, RefusalClass.FACTORY, "pool", "gpu", ".fact/project.yaml")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        await notify_refused(http, "http://api.test", [pool])

    assert (sent[0]["project"], sent[0]["dedupe_key"]) == (None, "factory_refused:pool:gpu")
    assert (sent[0]["refusal"]["project"], sent[0]["refusal"]["file"]) == ("acme", ".fact/project.yaml")


async def test_a_project_whose_version_loads_resolves_its_refusals_by_project_and_a_cause_that_passes_by_key() -> None:
    sent: list[tuple[str, dict]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        sent.append((request.url.path, json.loads(request.content)))
        return httpx.Response(204)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        await resolve_refusals(http, "http://api.test", "acme")
        await resolve_key(http, "http://api.test", "machine_refused:control:git")

    assert (
        sent
        == [  # the API matches `version_refused:acme:` by key, so one an older worker sent without a project too
            ("/api/v1/refusals/resolve", {"project": "acme"}),
            ("/api/v1/refusals/resolve", {"dedupe_key": "machine_refused:control:git"}),
        ]
    )


async def test_a_runner_sends_and_resolves_a_factory_refusal_of_its_project_through_its_routes() -> None:
    sent: list[tuple[str, dict]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        sent.append((request.url.path, json.loads(request.content)))
        return httpx.Response(204)

    who = Who(RefusalWorker.RUNNER, "kryopc", ("acme/docker",))
    newer = Refused("acme", "needs fact ~9.0", "a" * 40, None, RefusalClass.FACTORY, "fact_version", "~9.0")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        await notify_refused(http, "http://api.test", [newer], who)
        await resolve_key(http, "http://api.test", "factory_refused:fact_version:~9.0", who)

    (path, body), resolved = sent
    assert (path, body["project"], body["dedupe_key"]) == (
        "/api/v1/runner/notifications",
        None,
        "factory_refused:fact_version:~9.0",
    )
    assert (body["refusal"]["worker"], body["refusal"]["project"]) == ("runner", "acme")
    assert resolved == ("/api/v1/runner/refusals/resolve", {"dedupe_key": "factory_refused:fact_version:~9.0"})

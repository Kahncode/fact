"""A new config version is served once the API recorded its repositories (`version_repositories.admit`)."""

import json
from dataclasses import replace

import httpx
from config_world import NEW_SHA, OLD_SHA, World, version
from fact.core.project_config import RepositoryConfig
from fact.worker.bases import BaseVersion
from fact.worker.config_versions import ConfigVersions
from fact.worker.loader import ProjectWorkflows
from fact.worker.version_repositories import admit

API = "http://api.test"
LISTED = (RepositoryConfig(full_name="o/acme", role="app"), RepositoryConfig(full_name="o/lib", role="lib"))


class FakeApi:
    """
    The two routes a new version is reported to: `repositories` answers each call with the next status.

    What was sent is recorded, to `version-needs` apart.
    """

    def __init__(self, *statuses: int) -> None:
        self.statuses = list(statuses)
        self.sent: list[dict] = []
        self.needs: list[dict] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/version-needs"):
            self.needs.append(json.loads(request.content))
            return httpx.Response(204)
        assert (request.method, request.url.path) == ("PUT", "/api/v1/runner/projects/acme/repositories")
        self.sent.append(httpx.Response(200, content=request.content).json())
        status = self.statuses.pop(0)
        return httpx.Response(status, json={"detail": "restarting"})


async def _versions(world: World, api: FakeApi) -> ConfigVersions:
    ops = world.ops()
    http = httpx.AsyncClient(transport=httpx.MockTransport(api.handle))

    async def load(project: str, home: str, sha: str) -> ProjectWorkflows:  # the runner's load
        loaded = replace(await ops.load(project, home, sha), repositories=LISTED)
        await admit(http, API, loaded)
        return loaded

    versions = ConfigVersions(replace(ops, load=load), watch=lambda: True)
    old = version(OLD_SHA)
    await versions.start([old], [])
    world.current = old.version
    return versions


async def test_the_api_not_answering_decides_nothing_and_the_version_is_tried_again() -> None:
    world, api = World(), FakeApi(httpx.codes.SERVICE_UNAVAILABLE, httpx.codes.OK)
    versions = await _versions(world, api)
    world.head = NEW_SHA

    await versions.check()
    assert world.current == version(OLD_SHA).version
    await versions.check()

    assert world.current == version(NEW_SHA).version
    assert world.refusals == []  # a `machine` failure, notified only once it lasts
    assert api.statuses == []  # asked twice
    assert [body["version"] for body in api.needs] == [version(NEW_SHA).version]  # before it is served
    assert [[r["full_name"] for r in body["repositories"]] for body in api.sent][-1] == ["o/acme", "o/lib"]


async def test_the_version_s_repository_base_is_sent_so_the_api_records_its_pushes() -> None:
    api = FakeApi(httpx.codes.OK, httpx.codes.OK)
    stock = BaseVersion("stock", None, ".fact", OLD_SHA, "t" * 40)
    shared = BaseVersion("acme/shared", "v1", ".fact", NEW_SHA, "t" * 40)
    async with httpx.AsyncClient(transport=httpx.MockTransport(api.handle)) as http:
        await admit(http, API, replace(version(OLD_SHA), base=stock))
        await admit(http, API, replace(version(NEW_SHA), base=shared))
    assert [body["base"] for body in api.sent] == [None, {"repo": "acme/shared", "ref": "v1"}]

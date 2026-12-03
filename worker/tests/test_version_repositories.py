"""A new config version is served only once the API admits its repositories (`version_repositories.admit`)."""

from dataclasses import replace

import httpx
from config_world import NEW_SHA, OLD_SHA, World, version
from fact.core.project_config import RepositoryConfig
from fact.core.refusals import RefusalClass
from fact.worker.config_versions import ConfigVersions
from fact.worker.loader import ProjectWorkflows
from fact.worker.version_repositories import admit

API = "http://api.test"
REFUSAL = "none of acme's admins is admin on o/lib on GitHub: a project lists only repositories its admins administer"
LISTED = (RepositoryConfig(full_name="o/acme", role="app"), RepositoryConfig(full_name="o/lib", role="lib"))


class FakeApi:
    """`PUT /projects/{project}/repositories`: answers each call with the next status, recording what was sent."""

    def __init__(self, *statuses: int) -> None:
        self.statuses = list(statuses)
        self.sent: list[dict] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        assert (request.method, request.url.path) == ("PUT", "/api/v1/projects/acme/repositories")
        self.sent.append(httpx.Response(200, content=request.content).json())
        status = self.statuses.pop(0)
        return httpx.Response(status, json={"detail": REFUSAL if status == httpx.codes.CONFLICT else "GitHub is down"})


async def _versions(world: World, api: FakeApi) -> ConfigVersions:
    ops = world.ops()
    http = httpx.AsyncClient(transport=httpx.MockTransport(api.handle))

    async def load(project: str, home: str, sha: str) -> ProjectWorkflows:  # the control worker's load
        loaded = replace(await ops.load(project, home, sha), repositories=LISTED)
        await admit(http, API, loaded)
        return loaded

    versions = ConfigVersions(replace(ops, load=load), watch=lambda: True)
    old = version(OLD_SHA)
    await versions.start([old], [])
    world.current = old.version
    return versions


async def test_a_version_adding_a_repository_its_admins_do_not_administer_is_refused_and_the_current_stays() -> None:
    world, api = World(), FakeApi(httpx.codes.CONFLICT)
    versions = await _versions(world, api)
    world.head = NEW_SHA

    await versions.check()
    await versions.check()  # settled by the commit: not asked again

    assert world.current == version(OLD_SHA).version
    assert world.polling == {version(OLD_SHA).version}
    assert [(r.home_sha, r.refusal_class, r.file, r.error) for r in world.refusals] == [
        (NEW_SHA, RefusalClass.PROJECT, ".fact/project.yaml", REFUSAL)
    ]
    assert [[r["full_name"] for r in body["repositories"]] for body in api.sent] == [["o/acme", "o/lib"]]


async def test_github_not_answering_decides_nothing_and_the_version_is_tried_again() -> None:
    world, api = World(), FakeApi(httpx.codes.SERVICE_UNAVAILABLE, httpx.codes.OK)
    versions = await _versions(world, api)
    world.head = NEW_SHA

    await versions.check()
    assert world.current == version(OLD_SHA).version
    await versions.check()

    assert world.current == version(NEW_SHA).version
    assert world.refusals == []  # a `machine` failure, notified only once it lasts
    assert api.statuses == []  # asked twice

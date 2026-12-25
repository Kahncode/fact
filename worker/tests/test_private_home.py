"""A project whose home is private loads with the API's read token, on a machine whose git GitHub refuses."""

import json
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path

import httpx
import pytest
from fact.core.refusals import RefusalClass
from fact.core.settings import Settings
from fact.core.settings_sections import ProjectRef
from fact.worker import host_git, process, remote_git
from fact.worker.bases import Bases
from fact.worker.config_versions import ConfigVersions
from fact.worker.generation import Refused, Served, load_projects
from fact.worker.git_token import auth_header
from fact.worker.load_errors import WorkflowLoadError
from fact.worker.loader import Home, ProjectWorkflows, default_branch_sha
from fact.worker.process import version_ops
from fact.worker.read_token import api_read_token
from fact.worker.registry import StaticRegistry
from fact.worker.version_workers import Machine, VersionWorkers
from home_repo import HELLO, HOME, _git, _project
from private_home import TOKEN, PrivateHome, serving
from structlog.testing import capture_logs

pytestmark = pytest.mark.usefixtures("runs_local")

FACTORY = "f" * 40
SECRETS = (TOKEN, auth_header(TOKEN).rpartition(" ")[2])  # as minted, and as its header carries it
VersionsOf = Callable[[httpx.AsyncClient, str], ConfigVersions]
FILES = {".fact/workflows/hello.py": HELLO}


@dataclass
class Api:
    """The API as a runner calls it: it mints the home's token while `reaches`, and records the other calls."""

    reaches: bool = True
    token: str = TOKEN
    asked: list[str] = field(default_factory=list)  # each token request: its path and body
    sent: list[tuple[str, str]] = field(default_factory=list)  # each other request: its path and body

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = request.content.decode()
        if request.url.path.endswith("/base-token"):
            self.asked.append(f"{request.url.path} {body}")
            return httpx.Response(200, json={"token": self.token}) if self.reaches else httpx.Response(403)
        self.sent.append((request.url.path, body))
        return httpx.Response(200, json={"repositories": []})


@dataclass(frozen=True)
class Clones:
    """The runner's `LocalRunner` as the loader uses it: the clone URL of the home."""

    home: PrivateHome

    def remote_url(self, _name: str) -> str:
        return self.home.url


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[PrivateHome]:
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "no-login"))  # this machine has no git login
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.delenv("GIT_ASKPASS", raising=False)
    with serving(PrivateHome(tmp_path)) as served:
        monkeypatch.setattr(remote_git, "GITHUB_URL", served.base_url)
        yield served


@pytest.fixture
def argv(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every argument of every git command the runner starts."""
    seen: list[str] = []
    spawn = host_git.spawn

    async def recorded(command: list[str], *args: object) -> object:
        seen.extend(command)
        return await spawn(command, *args)  # type: ignore[arg-type]

    monkeypatch.setattr(host_git, "spawn", recorded)
    return seen


class NoTemporal:
    """The runner's Temporal clients: none is called, as `versions_of` runs no workers."""

    def of(self, _project: str) -> None:
        return None


@asynccontextmanager
async def _no_workers(_version: ProjectWorkflows) -> AsyncIterator[None]:
    yield


@pytest.fixture
def versions_of(settings: Settings, home: PrivateHome, monkeypatch: pytest.MonkeyPatch) -> VersionsOf:
    """Return the config rounds of a runner serving nothing yet, with `project` registered since it started."""

    async def current(_client: None, _version: ProjectWorkflows) -> None:
        return None

    monkeypatch.setattr(process, "set_current_version", current)

    def versions(http: httpx.AsyncClient, project: str) -> ConfigVersions:
        clones = Clones(home)
        workers = VersionWorkers(NoTemporal(), settings, http, clones, Machine("pc", {}), None)  # type: ignore[arg-type]
        bases = Bases.of(settings, clones.remote_url, api_read_token(http, "http://api"))
        registry = StaticRegistry([ProjectRef(name=project, home=HOME)])
        ops = version_ops(workers, Served([], current=True), FACTORY, registry, bases=bases)
        return ConfigVersions(replace(ops, start=_no_workers), watch=lambda: True)

    return versions


def _http(api: Api) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(api))


async def test_a_project_registered_since_loads_its_private_home_and_follows_its_commits(
    home: PrivateHome, versions_of: VersionsOf, argv: list[str], settings: Settings
) -> None:
    api, project = Api(), _project()
    home.push(FILES)
    with capture_logs() as logs:
        async with _http(api) as http:
            versions = versions_of(http, project)
            await versions.check()  # its head read (`ls-remote`), its clone made
            first = versions.current[project]
            outside = home.push({"README.md": "new\n"})
            await versions.check()  # the commit fetched into the clone: the same `.fact/`, nothing loaded
            assert versions.current[project] is first
            assert _git("cat-file", "-t", outside, cwd=first.home_clone) == "commit"

    commands = [arg for arg in argv if arg in {"ls-remote", "clone", "fetch"}]
    assert commands == [c for c in ("ls-remote", "clone", "ls-remote", "fetch") for _ in range(2)]  # refused, then read
    assert api.asked == [f'/api/v1/runner/projects/{project}/base-token {{"repository":"{HOME}"}}'] * 4
    config = (first.home_clone / ".git" / "config").read_text(encoding="utf-8")
    for text in (*argv, config, str(logs)):
        assert not any(secret in text for secret in SECRETS)
    assert settings.pinned_dir in first.home_clone.parents


async def test_a_public_home_loads_at_the_runners_start_without_asking_the_api_for_a_token(
    home: PrivateHome, settings: Settings
) -> None:
    home.private, api = False, Api()
    home.push(FILES)
    assert (await _load_at_start(settings, home, api))[0]
    assert api.asked == []


async def test_a_private_home_loads_at_the_runners_start(home: PrivateHome, settings: Settings) -> None:
    home.push(FILES)
    loaded, refused = await _load_at_start(settings, home, Api())
    assert (len(loaded), refused) == (1, [])


async def _load_at_start(
    settings: Settings, home: PrivateHome, api: Api
) -> tuple[list[ProjectWorkflows], list[Refused]]:
    refused: list[Refused] = []
    clones, refs = Clones(home), [ProjectRef(name=_project(), home=HOME)]
    async with _http(api) as http:
        bases = Bases.of(settings, clones.remote_url, api_read_token(http, "http://api"))
        loaded = await load_projects(
            settings,
            clones,  # type: ignore[arg-type] - its clone URLs are all the loader asks
            FACTORY,
            refs,
            refused=refused,
            bases=(bases, {}),
        )
    return loaded, refused


async def test_a_project_refused_for_access_loads_once_access_works_and_its_refusal_is_resolved(
    home: PrivateHome, versions_of: VersionsOf
) -> None:
    api, project = Api(reaches=False), _project()
    home.push(FILES)
    async with _http(api) as http:
        versions = versions_of(http, project)
        await versions.check()
        assert versions.current == {}
        (notified,) = [json.loads(body) for path, body in api.sent if path.endswith("/notifications")]
        assert (notified["refusal"]["class"], notified["project"]) == (RefusalClass.ACCESS, project)
        assert HOME in notified["body"]

        api.reaches = True
        await versions.check()

    assert project in versions.current
    resolved = [json.loads(body) for path, body in api.sent if path.endswith("/refusals/resolve")]
    assert {"project": project} in resolved


async def test_a_token_github_refuses_is_an_access_refusal_that_does_not_show_it(
    home: PrivateHome, tmp_path: Path
) -> None:
    home.push(FILES)
    wrong = "ghs_" + "expired_9"
    async with _http(Api(token=wrong)) as http:
        source = Home("acme", HOME, home.url, api_read_token(http, "http://api"))
        with pytest.raises(WorkflowLoadError) as refused:
            await default_branch_sha(source, tmp_path)

    assert refused.value.refusal_class == RefusalClass.ACCESS
    assert HOME in str(refused.value)
    assert wrong not in str(refused.value)

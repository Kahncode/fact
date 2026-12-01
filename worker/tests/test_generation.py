"""A worker serving a generation loads its recorded home SHAs; only the newest one makes its versions current."""

import json
import subprocess
import uuid
from dataclasses import replace
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from fact.core import generations
from fact.core.refusals import RefusalClass, RefusalWorker
from fact.core.settings import ProjectRef, Settings
from fact.core.version import VERSION
from fact.worker.generation import (
    GenerationMismatchError,
    Refused,
    Served,
    make_current,
    record_drained,
    record_replaced,
    serve,
    still_newest,
)
from fact.worker.loader import ProjectWorkflows, factory_sha, load_project
from fact.worker.refusals import Who, notify_refused, resolve_refusals
from fact.worker.runners import LocalRunner

HELLO = """
from fact.sdk import Workflow, workflow

TEXT = "{text}"


@workflow("hello")
class Hello(Workflow):
    async def steps(self) -> None:
        return None
"""


def _git(*args: str, cwd: Path) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)  # noqa: S603, S607
    return result.stdout.strip()


class Home:
    """A bare repository standing in for the project's home, with a clone to push commits from."""

    def __init__(self, root: Path) -> None:
        self.bare, self.seed = root / "home.git", root / "seed"
        _git("init", "--bare", "-b", "main", str(self.bare), cwd=root)
        _git("clone", str(self.bare), str(self.seed), cwd=root)
        _git("config", "user.name", "seed", cwd=self.seed)
        _git("config", "user.email", "seed@example.com", cwd=self.seed)

    def push(self, text: str) -> str:
        path = self.seed / ".fact" / "workflows" / "hello.py"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(HELLO.replace("{text}", text), encoding="utf-8")
        _git("add", ".", cwd=self.seed)
        _git("commit", "-m", text, cwd=self.seed)
        _git("push", "origin", "HEAD:main", cwd=self.seed)
        return _git("rev-parse", "HEAD", cwd=self.seed)


@pytest.fixture
def project() -> str:
    return f"gen-{uuid.uuid4().hex[:8]}"  # fresh module names per test


@pytest.fixture
def refs(project: str) -> list[ProjectRef]:
    return [ProjectRef(name=project, home="acme/home")]  # the registry: one project


@pytest.fixture
def home(tmp_path: Path) -> Home:
    return Home(tmp_path)


@pytest.fixture
def runner(settings: Settings, home: Home) -> LocalRunner:
    return LocalRunner(settings, remote_url=lambda _name: home.bare.as_uri())


async def load_project_head(settings: Settings, runner: LocalRunner, project: str) -> ProjectWorkflows:
    return await load_project(project, "acme/home", runner.remote_url, settings.pinned_dir, await factory_sha())


def _dir(settings: Settings) -> Path:
    return generations.generations_dir(settings.data_dir)


async def test_the_newest_generation_records_the_heads_it_loads(
    settings: Settings, refs: list[ProjectRef], project: str, home: Home, runner: LocalRunner
) -> None:
    head = home.push("first")
    created = generations.create(_dir(settings), await factory_sha())

    served = await serve(settings, runner, created.id, refs)

    assert served.current
    assert [p.home_sha for p in served.projects] == [head]
    recorded = generations.read(_dir(settings), created.id)
    assert recorded.projects == {project: head}
    assert recorded.configs == {project: served.projects[0].config_version}  # with the home SHA, its build id


async def test_a_restart_serves_the_version_loaded_while_running_and_the_one_still_draining(
    settings: Settings, refs: list[ProjectRef], project: str, home: Home, runner: LocalRunner
) -> None:
    home.push("first")
    created = generations.create(_dir(settings), await factory_sha())
    old = (await serve(settings, runner, created.id, refs)).projects[0]
    home.push("second")  # `.fact/` changed: the running worker loaded it and made it current
    new = await load_project_head(settings, runner, project)
    record_replaced(settings, created.id, old, new)

    served = await serve(settings, runner, created.id, refs)

    assert [p.version for p in served.projects] == [new.version]  # made current at start
    assert [p.version for p in served.draining] == [old.version]  # served, not current, while runs are pinned to it
    recorded = generations.read(_dir(settings), created.id)
    assert {v for _, v in recorded.versions()} == {old.version, new.version}  # `fact dev` keeps its worker for both
    record_drained(settings, created.id, old)
    assert generations.read(_dir(settings), created.id).draining == {}


async def test_an_older_generation_loads_its_recorded_sha_and_is_never_current(
    settings: Settings, refs: list[ProjectRef], home: Home, runner: LocalRunner
) -> None:
    factory = await factory_sha()
    first = home.push("first")
    older = generations.create(_dir(settings), factory)
    await serve(settings, runner, older.id, refs)
    home.push("second")  # the head moves on, and a newer generation is started
    generations.create(_dir(settings), factory)

    served = await serve(settings, runner, older.id, refs)

    assert not served.current
    assert [p.home_sha for p in served.projects] == [first]
    client = MagicMock()
    client.workflow_service.set_worker_deployment_current_version = AsyncMock()
    await make_current(client, served)
    client.workflow_service.set_worker_deployment_current_version.assert_not_awaited()


async def test_an_older_generation_skips_a_project_it_never_recorded(
    settings: Settings, refs: list[ProjectRef], home: Home, runner: LocalRunner
) -> None:
    home.push("first")
    factory = await factory_sha()
    older = generations.create(_dir(settings), factory)  # its worker never recorded anything
    generations.create(_dir(settings), factory)

    served = await serve(settings, runner, older.id, refs)

    assert served.projects == []
    assert generations.read(_dir(settings), older.id).projects == {}


async def test_a_worker_refuses_another_pins_generation(
    settings: Settings, refs: list[ProjectRef], runner: LocalRunner
) -> None:
    other = generations.create(_dir(settings), "0" * 40)

    with pytest.raises(GenerationMismatchError):
        await serve(settings, runner, other.id, refs)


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
    runner = Who(RefusalWorker.RUNNER, "kryopc", "docker")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        await notify_refused(http, "http://api.test", [first])
        await notify_refused(http, "http://api.test", [restart], runner)  # a runner's own route

    assert paths == ["/api/v1/notifications", "/api/v1/runner/notifications"]
    assert (sent[0]["kind"], sent[0]["project"], sent[0]["body"]) == ("error", "acme", first.error)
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


async def test_the_newest_generation_records_the_projects_it_refuses_as_incompatible_until_they_load(
    settings: Settings, refs: list[ProjectRef], project: str, home: Home, runner: LocalRunner
) -> None:
    yaml = home.seed / ".fact" / "project.yaml"
    yaml.parent.mkdir(parents=True, exist_ok=True)
    body = f"name: {project}\nfact: '~0.0'\nrepositories: [{{full_name: acme/home, role: app}}]\nworkflows: {{default: hello}}\n"
    yaml.write_text(body, encoding="utf-8")
    home.push("first")
    created = generations.create(_dir(settings), await factory_sha())

    served = await serve(settings, runner, created.id, refs)

    assert served.projects == []
    assert [(r.incompatible, r.refusal_class) for r in served.refused] == [(True, RefusalClass.PROJECT)]
    reason = generations.refused_incompatible(settings.data_dir, project)
    assert "declares fact '~0.0'" in reason  # what the API holds the project's tasks on

    yaml.write_text(body.replace("~0.0", f"~{VERSION}"), encoding="utf-8")
    head = home.push("second")  # the running worker loads the fixed head and makes it the project's first version
    record_replaced(settings, created.id, None, await load_project_head(settings, runner, project))

    assert generations.refused_incompatible(settings.data_dir, project) == ""
    recorded = generations.read(_dir(settings), created.id)
    assert (recorded.projects, recorded.draining) == ({project: head}, {})


async def test_a_project_whose_version_loads_takes_its_refusals_out_of_the_inbox() -> None:
    resolved: list[str] = []
    listed = [
        {"id": 1, "project_id": 7, "dedupe_key": "version_refused:acme:abc:"},
        {
            "id": 2,
            "project_id": 8,
            "dedupe_key": "version_refused:acme-two:def:",
        },  # another project, sharing the prefix
        {"id": 3, "project_id": None, "dedupe_key": "version_refused:acme:0123:"},  # an older worker sent no project
    ]

    def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            by_project = "project" in request.url.params
            items = [n for n in listed if not by_project or n["project_id"] is not None]
            return httpx.Response(200, json={"items": items, "count": len(items)})
        resolved.append(request.url.path)
        return httpx.Response(200, json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        await resolve_refusals(http, "http://api.test", "acme")

    assert resolved == ["/api/v1/notifications/1/resolve", "/api/v1/notifications/3/resolve"]


def test_only_the_newest_generation_keeps_watching_its_projects(settings: Settings) -> None:
    older = generations.create(_dir(settings), "f" * 40)
    served = Served([], current=True, generation=older.id)  # newest when its worker started
    assert still_newest(settings, served)

    generations.create(_dir(settings), "f" * 40)  # `fact use` while it runs: a newer generation

    assert not still_newest(settings, served)

"""The Settings tab's routes: workflow files read from GitHub, the GitHub access check and the label sync."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from http import HTTPStatus

import httpx
import pytest
from fact.api import organizations
from fact.api.config_lines import section_lines
from fact.api.schemas import LineRange
from fact.core.factory_project import DEFAULT_ORGANIZATION, FACTORY_ORGANIZATION
from fact.core.github import FACT_LABELS, GitHubAppConfigError, GitHubNotFoundError, github_client
from fact.core.github import app as github_app
from fact.core.github.app import AppInfo, Installation, InstallationToken
from fact.core.models import Project, Repository
from fact.core.pools import RunnerPoolSettings
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import update

HOME = "Kahncode/remote"  # the `remote` project of the API tests' fact.yaml: no checkout, so read from GitHub
EXPIRES = datetime(2026, 11, 29, 13, tzinfo=UTC)
PROJECT_YAML = f"""name: remote
fact: "~0.12"
repositories:
  - full_name: {HOME}
    role: backend
task_source:
  type: github
  repo: {HOME}
workflows:
  default: standard
"""
STANDARD_YAML = """serves:
  types: [feature, bug]
stages:
  "*":
    model: opus
  checks:
    prompt: fix_checks
    max_fixes: 3
"""
STANDARD_PY = """from fact.sdk import Agent, ChangeSet, ClassifyRules, Workflow, workflow

METHOD = "rebase"


@workflow("standard")
class Standard(Workflow):
    implement = Agent("Implement")
    ship = ChangeSet(merge_method=METHOD, auto_merge=False, classify=ClassifyRules(api_paths=["api/openapi.json"]))


@workflow("hotfix")
class Hotfix(Standard):  # no `hotfix.yaml`: valid, and still listed with its change set
    pass
"""


@dataclass
class FakeGitHub:
    """GitHub as the App sees it: the repositories it is installed on, the home's files, the labels it was sent."""

    installed: set[str] = field(default_factory=lambda: {HOME})
    files: dict[str, str] = field(
        default_factory=lambda: {
            ".fact/project.yaml": PROJECT_YAML,
            ".fact/workflows/standard.yaml": STANDARD_YAML,
            ".fact/workflows/_draft.yaml": "not: [valid",
            ".fact/workflows/standard.py": STANDARD_PY,
        }
    )
    created: list[str] = field(default_factory=list)
    public: set[str] = field(default_factory=set)  # the installed repositories that are public on GitHub
    permissions: dict[str, str] = field(default_factory=dict)  # what the installation grants its tokens
    paths: list[str] = field(default_factory=list)  # each request's path, in order

    async def app_info(self) -> AppInfo:
        return AppInfo(id=12, slug="fact-factory", name="fact")

    async def installation_token(self, full_name: str) -> InstallationToken:
        if full_name not in self.installed:
            msg = f"the App is not installed on {full_name}"
            raise GitHubNotFoundError(msg, 404)
        return InstallationToken("ghs_secret", EXPIRES, Installation(34, "Kahncode"), self.permissions)

    async def is_public(self, full_name: str) -> bool:
        await self.installation_token(full_name)
        return full_name in self.public

    def api_client(self, token: str | None) -> httpx.AsyncClient:
        return github_client(token, api_url="https://gh.test", transport=httpx.MockTransport(self._handle))

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.paths.append(request.url.path)
        path = request.url.path.removeprefix(f"/repos/{HOME}/")
        if path == "contents/.fact/workflows":
            names = [f.rsplit("/", 1)[1] for f in self.files if f.startswith(".fact/workflows/")]
            return httpx.Response(200, json=[{"name": n, "type": "file"} for n in names])
        if path.startswith("contents/") and path.removeprefix("contents/") in self.files:
            return httpx.Response(200, text=self.files[path.removeprefix("contents/")])
        if path == "labels" and request.method == "GET":
            return httpx.Response(200, json=[])
        if path == "labels":
            self.created.append(request.content.decode())
            return httpx.Response(201, json={})
        return httpx.Response(404, json={"message": "Not Found"})


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> FakeGitHub:
    fake = FakeGitHub()
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: fake)
    return fake


@pytest.mark.usefixtures("github")
async def test_workflow_files_are_read_from_the_home_on_github(client: AsyncClient) -> None:
    answer = await client.get("/api/v1/projects/remote/workflows")

    assert answer.status_code == HTTPStatus.OK, answer.text
    assert answer.json() == {
        "error": None,
        "workflows": [
            {
                "name": "standard",
                "path": ".fact/workflows/standard.yaml",
                "types": ["feature", "bug"],
                "complexities": [],
                "stages": [
                    {"stage": "*", "harness": None, "model": "opus", "prompt": None, "max_fixes": None},
                    {"stage": "checks", "harness": None, "model": None, "prompt": "fix_checks", "max_fixes": 3},
                ],
                "change_sets": [  # from the code's declaration
                    {
                        "step": "ship",
                        "merge_method": "rebase",
                        "auto_merge": False,
                        "classify": {
                            "schema_paths": [],
                            "api_paths": ["api/openapi.json"],
                            "always_review_paths": [],
                            "review_spec_ambiguous": True,
                            "review_before_merge_paths": [],
                        },
                    }
                ],
                "lines": {"start": 1, "end": 8},  # the whole file, for its link on GitHub
            },
            {
                "name": "hotfix",
                "path": ".fact/workflows/standard.py",  # its code: it has no file of settings
                "types": [],
                "complexities": [],
                "stages": [],
                "change_sets": [
                    {
                        "step": "ship",
                        "merge_method": "rebase",
                        "auto_merge": False,
                        "classify": {
                            "schema_paths": [],
                            "api_paths": ["api/openapi.json"],
                            "always_review_paths": [],
                            "review_spec_ambiguous": True,
                            "review_before_merge_paths": [],
                        },
                    }
                ],
                "lines": None,
            },
        ],
    }


async def test_workflows_read_from_github_are_reused_within_the_cache_window(
    client: AsyncClient, github: FakeGitHub
) -> None:
    first = await client.get("/api/v1/projects/remote/workflows")
    read = len(github.paths)
    github.files[".fact/workflows/standard.yaml"] = "not: [valid"  # changed on GitHub since: not read again yet

    second = await client.get("/api/v1/projects/remote/workflows")

    assert read > 0
    assert len(github.paths) == read
    assert second.json() == first.json()


async def test_an_invalid_workflow_file_is_said_not_raised(client: AsyncClient, github: FakeGitHub) -> None:
    github.files[".fact/workflows/standard.yaml"] = "serves: {types: [poetry]}\n"

    answer = (await client.get("/api/v1/projects/remote/workflows")).json()

    assert answer["workflows"] == []
    assert "standard.yaml" in answer["error"]


async def test_the_access_check_reports_each_repository_never_the_token(
    client: AsyncClient, github: FakeGitHub
) -> None:
    github.installed = set()

    denied = await client.post("/api/v1/projects/remote/github/check")
    github.installed = {HOME}
    allowed = await client.post("/api/v1/projects/remote/github/check")

    assert denied.json()["repositories"] == [
        {
            "full_name": HOME,
            "ok": False,
            "installation_id": None,
            "account": None,
            "expires_at": None,
            "error": f"the App is not installed on {HOME}",
        }
    ]
    assert allowed.json() == {
        "app_slug": "fact-factory",
        "app_id": 12,
        "error": None,
        "repositories": [
            {
                "full_name": HOME,
                "ok": True,
                "installation_id": 34,
                "account": "Kahncode",
                "expires_at": "2026-11-29T13:00:00Z",
                "error": None,
            }
        ],
        "runner": None,  # not on a `github` pool
    }
    assert "ghs_secret" not in allowed.text


@pytest.mark.parametrize(
    ("permissions", "files", "problems"),
    [
        ({"actions": "write"}, [".github/workflows/fact-runner.yaml"], []),
        (
            {"actions": "read"},
            [],
            [
                f"the GitHub App lacks the actions: write permission on {HOME}, needed to dispatch runs",
                f"the runner workflow .github/workflows/fact-runner.yaml is not on {HOME}'s default branch main",
            ],
        ),
    ],
)
async def test_the_access_check_names_what_a_github_pool_lacks_to_dispatch(  # noqa: PLR0913, PLR0917 - the cases' fields
    app: FastAPI,
    client: AsyncClient,
    github: FakeGitHub,
    permissions: dict[str, str],
    files: list[str],
    problems: list[str],
) -> None:
    settings = app.state.settings
    app.state.settings = settings.model_copy(
        update={"pools": [*settings.pools, RunnerPoolSettings(name="actions", type="github")]}
    )
    github.files[".fact/project.yaml"] = PROJECT_YAML + "runner_pool: actions\n"
    github.files |= dict.fromkeys(files, "on: workflow_dispatch\n")
    github.permissions = permissions

    runner = (await client.post("/api/v1/projects/remote/github/check")).json()["runner"]

    assert runner["problems"] == problems
    assert (runner["actions_write"], runner["workflow_found"]) == (not problems, not problems)
    assert (runner["pool"], runner["repository"], runner["branch"]) == ("actions", HOME, "main")


async def test_labels_are_synced_on_the_task_repository(client: AsyncClient, github: FakeGitHub) -> None:
    answer = await client.post("/api/v1/projects/remote/labels/sync")

    assert answer.status_code == HTTPStatus.OK, answer.text
    assert answer.json()["repo"] == HOME
    assert answer.json()["changed"] == len(FACT_LABELS) == len(github.created)


async def test_a_project_without_a_task_source_has_no_labels_to_sync(client: AsyncClient, github: FakeGitHub) -> None:
    github.files[".fact/project.yaml"] = PROJECT_YAML.replace(f"task_source:\n  type: github\n  repo: {HOME}\n", "")

    answer = await client.post("/api/v1/projects/remote/labels/sync")

    assert answer.status_code == HTTPStatus.CONFLICT
    assert "names no task source" in answer.json()["detail"]


@pytest.mark.usefixtures("github")
async def test_each_setting_written_in_project_yaml_has_its_lines(client: AsyncClient) -> None:
    lines = (await client.get("/api/v1/projects/remote")).json()["settings_lines"]

    assert lines["repositories"] == {"start": 3, "end": 5}
    assert lines["workflows"] == {"start": 9, "end": 10}
    assert "runner_pool" not in lines  # left at its default: not written in the file


def test_a_section_ends_before_trailing_blank_and_comment_lines() -> None:
    text = "name: x\n\nrunner_pool:\n  max_concurrent_runs: 2\n\n# the budget\nbudget_usd_per_day: 5\n"

    assert section_lines(text) == {
        "name": LineRange(start=1, end=1),
        "runner_pool": LineRange(start=3, end=4),
        "budget_usd_per_day": LineRange(start=7, end=7),
    }


async def _set_visibility(client: AsyncClient, visibility: str) -> httpx.Response:
    return await client.put("/api/v1/projects/remote/visibility", json={"visibility": visibility})


async def _move_remote(app: FastAPI, organization: str) -> None:
    async with app.state.sessions() as session:
        org = (await organizations.ensure(session))[organization]
        await session.execute(update(Project).where(Project.name == "remote").values(organization_id=org.id))
        await session.commit()


@pytest.fixture
async def outside_factory(app: FastAPI) -> None:
    """Move `remote` to `default`: the tests' environment is a dev one, which puts every project in `_factory`."""
    await _move_remote(app, DEFAULT_ORGANIZATION)


@pytest.mark.usefixtures("outside_factory")
async def test_a_project_is_public_only_while_every_repository_is(
    app: FastAPI, client: AsyncClient, github: FakeGitHub
) -> None:
    other = "Kahncode/unreadable"  # the App is not installed on it
    remote = (await client.get("/api/v1/projects/remote")).json()
    async with app.state.sessions() as session:
        session.add(Repository(project_id=remote["id"], full_name=other))
        await session.commit()

    refused = await _set_visibility(client, "public")
    github.installed.add(other)
    github.public = {HOME, other}
    made = await _set_visibility(client, "public")

    assert remote["visibility"] == "private"
    assert refused.status_code == HTTPStatus.CONFLICT
    assert HOME in refused.json()["detail"]
    assert other in refused.json()["detail"]
    assert made.status_code == HTTPStatus.OK, made.text
    assert made.json()["visibility"] == "public"
    assert (await client.get("/api/v1/projects/remote")).json()["visibility"] == "public"


def _unconfigured(_settings: object = None) -> None:
    msg = "GITHUB_APP_ID is not set"
    raise GitHubAppConfigError(msg)


@pytest.mark.usefixtures("outside_factory")
@pytest.mark.parametrize(
    ("cause", "reason"),
    [("not-installed", "not readable by the App"), ("app-not-configured", "the GitHub App is not configured")],
)
async def test_public_is_refused_naming_each_repository_the_app_cannot_read(
    client: AsyncClient, github: FakeGitHub, monkeypatch: pytest.MonkeyPatch, cause: str, reason: str
) -> None:
    github.public = {HOME}  # public on GitHub, but the App cannot read it
    github.installed.discard(HOME)
    if cause == "app-not-configured":
        monkeypatch.setattr(github_app, "shared_app", _unconfigured)

    answer = await _set_visibility(client, "public")

    assert answer.status_code == HTTPStatus.CONFLICT, answer.text
    assert reason in answer.json()["detail"]
    assert HOME in answer.json()["detail"]
    assert (await client.get("/api/v1/projects/remote")).json()["visibility"] == "private"


@pytest.mark.usefixtures("outside_factory")
async def test_making_a_project_private_always_succeeds(client: AsyncClient, github: FakeGitHub) -> None:
    github.public = {HOME}
    await _set_visibility(client, "public")
    github.public = set()  # made private on GitHub since: nothing checks it again

    still = (await client.get("/api/v1/projects/remote")).json()
    private = await _set_visibility(client, "private")

    assert still["visibility"] == "public"
    assert private.status_code == HTTPStatus.OK, private.text
    assert private.json()["visibility"] == "private"


async def test_the_internal_project_is_never_public(app: FastAPI, client: AsyncClient, github: FakeGitHub) -> None:
    github.public = {HOME}
    await _move_remote(app, FACTORY_ORGANIZATION)

    answer = await _set_visibility(client, "public")

    assert answer.status_code == HTTPStatus.CONFLICT
    assert (await client.get("/api/v1/projects/remote")).json()["visibility"] == "private"

"""`GET /projects/{project}/repository-setup`: each repository's checklist, read from GitHub, nothing written."""

from dataclasses import dataclass, field
from http import HTTPStatus

import httpx
import pytest
from fact.api import organizations
from fact.core.factory_project import DEFAULT_ORGANIZATION
from fact.core.github import app as github_app
from fact.core.github.app_models import GitHubAppConfigError
from fact.core.models import Project, Repository
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from people import cookie_headers, person
from settings_env import HOME, FakeGitHub
from sqlalchemy import select

OTHER = "Kahncode/remote-lib"
REPO = {
    "default_branch": "main",
    "allow_squash_merge": True,
    "allow_merge_commit": True,
    "allow_rebase_merge": False,  # the workflows merge with `rebase`
    "allow_auto_merge": False,
    "delete_branch_on_merge": True,
}
URL = "/api/v1/projects/remote/repository-setup"


@dataclass
class SetupGitHub(FakeGitHub):
    """The Settings tests' GitHub, which also answers the repository's settings and rules, and keeps every request."""

    requests: list[httpx.Request] = field(default_factory=list)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path.removeprefix(f"/repos/{HOME}")
        answers = {"": REPO, "/rules/branches/main": [], "/branches/main": {"protected": False}}
        if path in answers:
            return httpx.Response(200, json=answers[path])
        return super()._handle(request)


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> SetupGitHub:
    fake = SetupGitHub()
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: fake)
    return fake


async def _add_repository(app: FastAPI, full_name: str) -> None:
    async with app.state.sessions() as session:
        project = await session.scalar(select(Project).where(Project.name == "remote"))
        session.add(Repository(project_id=project.id, full_name=full_name, default_branch="main"))
        await session.commit()


def _checks(setup: dict) -> dict[str, dict]:
    return {c["id"]: c for c in setup["checks"]}


async def test_every_repository_gets_every_check_and_github_is_only_read(
    app: FastAPI, client: AsyncClient, github: SetupGitHub
) -> None:
    await _add_repository(app, OTHER)
    response = await client.get(URL)
    assert response.status_code == HTTPStatus.OK
    setups = response.json()["repositories"]
    assert [s["full_name"] for s in setups] == [HOME, OTHER]
    for setup in setups:
        assert set(_checks(setup)) == {
            "access",
            "merge",
            "delete_branch",
            "labels",
            "fact_check",
            "branch_rules",
            "secret_scanning",
        }
        assert all(c["status"] in {"passed", "advice", "unknown"} and c["link"] for c in setup["checks"])
    home = _checks(setups[0])
    assert home["merge"]["status"] == "advice"  # `rebase` is off; GitHub's auto-merge off too, which fact never uses
    assert "Allow rebase merging" in home["merge"]["message"]
    assert "auto-merge" not in home["merge"]["message"]
    assert home["labels"]["status"] == "advice"  # none of fact's labels yet
    assert home["branch_rules"]["status"] == "advice"  # no ruleset: the recommended one is named
    assert _checks(setups[1])["access"]["status"] == "advice"  # the App is not installed on it
    assert _checks(setups[1])["access"]["link"] == "https://github.com/apps/fact-factory/installations/new"
    assert [r for r in github.requests if r.method != "GET"] == []


async def test_without_the_app_every_check_it_reads_is_unknown_and_the_answer_is_200(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unconfigured(_settings: object = None) -> None:
        msg = "set FACT_GITHUB_APP_ID"
        raise GitHubAppConfigError(msg)

    monkeypatch.setattr(github_app, "shared_app", unconfigured)
    response = await client.get(URL)
    assert response.status_code == HTTPStatus.OK
    checks = _checks(response.json()["repositories"][0])
    assert checks["access"]["status"] == "unknown"
    assert "not configured" in checks["access"]["message"]
    assert checks["access"]["link"] == f"https://github.com/{HOME}/settings/installations"


@pytest.mark.parametrize(
    ("role", "refused"),
    [(None, HTTPStatus.UNAUTHORIZED), ("viewer", HTTPStatus.FORBIDDEN), ("member", HTTPStatus.FORBIDDEN)],
)
async def test_only_an_admin_reads_the_checklist_even_of_a_public_project(
    app: FastAPI, github: SetupGitHub, role: str | None, refused: HTTPStatus
) -> None:
    async with app.state.sessions() as session, session.begin():
        row = await session.scalar(select(Project).where(Project.name == "remote"))
        row.organization = (await organizations.ensure(session))[DEFAULT_ORGANIZATION]
        row.visibility = "public"
    readers = {"admin": cookie_headers(await person(app, "admin", {"remote": "admin"}))}
    if role:
        readers[role] = cookie_headers(await person(app, role, {"remote": role}))
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as anyone:
        answer = await anyone.get(URL, headers=readers.get(role or "", {}))
        assert answer.status_code == refused
        assert github.requests == []  # refused before any GitHub call
        assert (await anyone.get(URL, headers=readers["admin"])).status_code == HTTPStatus.OK

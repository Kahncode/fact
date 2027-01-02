"""
A read token of a project's home or base: minted only through the installation of the home's own account, for a runner of its pools.

Project `fact` of the test settings has its home `Kahncode/fact` and pool `docker`.
"""

from datetime import UTC, datetime, timedelta
from http import HTTPStatus

import httpx
import pytest
from fact.api.auth import pool_tokens
from fact.core.github import GitHubError, GitHubNotFoundError, Installation, InstallationToken
from fact.core.github import app as github_app
from fastapi import FastAPI
from httpx import AsyncClient

URL = "/api/v1/runner/projects/fact/base-token"
TOKEN = "ghs_base_read_7"  # noqa: S105 - fake
HOME_ACCOUNT, OTHER = Installation(7, "Kahncode"), Installation(9, "someone-else")


class FakeApp:
    def __init__(self) -> None:
        self.minted: list[tuple[list[str], dict[str, str]]] = []
        self.installations = {"kahncode/fact": HOME_ACCOUNT, "kahncode/stock": HOME_ACCOUNT, "other/base": OTHER}

    async def installation(self, full_name: str) -> Installation:
        if (found := self.installations.get(full_name.lower())) is None:
            msg = f"the App is not installed on {full_name}"
            raise GitHubNotFoundError(msg)
        return found

    refusal: GitHubError | None = None  # what minting raises

    async def repositories_token(
        self, full_names: list[str], permissions: dict[str, str], *, fresh: bool = False
    ) -> InstallationToken:
        assert not fresh
        if self.refusal is not None:
            raise self.refusal
        self.minted.append((list(full_names), dict(permissions)))
        return InstallationToken(TOKEN, datetime(2026, 1, 1, tzinfo=UTC) + timedelta(hours=1), HOME_ACCOUNT)


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeApp:
    app = FakeApp()
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: app)
    return app


async def _runner(app: FastAPI, pool: str) -> dict[str, str]:
    async with app.state.sessions() as session:
        token = (await pool_tokens.create(session, pool, "test")).token
    return {"Authorization": f"Bearer {token}", "X-Fact-Machine-Id": "machine-1"}


@pytest.mark.parametrize("repository", ["Kahncode/fact", "Kahncode/stock"])
async def test_the_home_or_a_base_of_its_own_account_gets_a_read_token_narrowed_to_it(
    app: FastAPI, client: AsyncClient, fake: FakeApp, repository: str
) -> None:
    response = await client.post(URL, json={"repository": repository}, headers=await _runner(app, "fact/docker"))

    assert response.status_code == HTTPStatus.OK, response.text
    assert response.json()["token"] == TOKEN
    assert fake.minted == [([repository], {"contents": "read"})]


@pytest.mark.parametrize("base", ["other/base", "nobody/unknown"])
async def test_a_base_of_another_account_or_out_of_the_apps_reach_is_refused(
    app: FastAPI, client: AsyncClient, fake: FakeApp, base: str
) -> None:
    response = await client.post(URL, json={"repository": base}, headers=await _runner(app, "fact/docker"))

    assert response.status_code == HTTPStatus.FORBIDDEN
    assert fake.minted == []


@pytest.mark.parametrize(
    ("refusal", "status"),
    [
        (GitHubError("suspended", 403), HTTPStatus.FORBIDDEN),  # for good: the runner refuses the project for access
        (GitHubError("rate limit", 403, retry_after="60"), HTTPStatus.BAD_GATEWAY),  # passes: the runner tries again
    ],
)
async def test_github_refusing_to_mint_is_a_refusal_unless_it_is_a_rate_limit(
    app: FastAPI, client: AsyncClient, fake: FakeApp, refusal: GitHubError, status: HTTPStatus
) -> None:
    fake.refusal = refusal
    response = await client.post(URL, json={"repository": "Kahncode/fact"}, headers=await _runner(app, "fact/docker"))

    assert response.status_code == status
    assert "Kahncode/fact" in response.json()["detail"] or status != HTTPStatus.FORBIDDEN


async def test_a_runner_of_another_projects_pool_gets_nothing(app: FastAPI, client: AsyncClient, fake: FakeApp) -> None:
    response = await client.post(URL, json={"repository": "Kahncode/stock"}, headers=await _runner(app, "remote/x"))

    assert response.status_code == HTTPStatus.FORBIDDEN
    assert fake.minted == []


@pytest.mark.parametrize("call", ["installation", "repositories_token"])
async def test_github_timing_out_on_a_base_token_is_a_502_that_says_why(
    app: FastAPI, client: AsyncClient, fake: FakeApp, monkeypatch: pytest.MonkeyPatch, call: str
) -> None:
    async def timed_out(*_args: object, **_kwargs: object) -> None:
        msg = ""
        raise httpx.ReadTimeout(msg)

    monkeypatch.setattr(fake, call, timed_out)

    response = await client.post(URL, json={"repository": "Kahncode/fact"}, headers=await _runner(app, "fact/docker"))

    assert response.status_code == HTTPStatus.BAD_GATEWAY, response.text
    assert response.json()["detail"].endswith(": ReadTimeout")

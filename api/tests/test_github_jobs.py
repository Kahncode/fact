"""
A GitHub runners job exchanges its OIDC token for its run's credentials, and nothing else can.

Tokens are signed here with a test key, served as GitHub's JWKS through a mock transport. Project `fact` of the test
settings has repository `Kahncode/fact` on `main`, pool `docker`.
"""

from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fact.api.auth.run_tokens import ENDED_GRACE
from fact.api.github_jobs import record_dispatch
from fact.api.temporal_jwt import TemporalJwtSigner
from fact.core.github import Installation, InstallationToken
from fact.core.github import app as github_app
from fact.core.github.oidc import ISSUER, JWKS_URL, GitHubOidcVerifier
from fact.core.models import Project, Repository
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select

REPO = "Kahncode/fact"
ACTIONS_RUN = 7001
AUDIENCE = "fact"
URL = "/api/v1/runner/github-job/credentials"
RUNNER_WORKFLOW = f"{REPO}/.github/workflows/fact-runner.yaml@refs/heads/main"


class FakeApp:
    """The GitHub App: records the push tokens it minted."""

    def __init__(self) -> None:
        self.minted: list[tuple[list[str], dict[str, str]]] = []

    async def repositories_token(
        self, full_names: list[str], permissions: dict[str, str], **_: object
    ) -> InstallationToken:
        self.minted.append((list(full_names), dict(permissions)))
        return InstallationToken("ghs_fake", datetime.now(UTC) + timedelta(hours=1), Installation(7, "Kahncode"))


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeApp:
    app = FakeApp()
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: app)
    return app


@pytest.fixture(scope="module")
def key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def github(app: FastAPI, key: rsa.RSAPrivateKey) -> None:
    """Serve the test key as GitHub's JWKS, and give the API a Temporal key."""
    jwk = {**jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True), "kid": "gh", "alg": "RS256"}

    def jwks(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == JWKS_URL
        return httpx.Response(200, json={"keys": [jwk]})

    app.state.auth.github_oidc = GitHubOidcVerifier(AUDIENCE, transport=httpx.MockTransport(jwks))
    pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    app.state.temporal_jwt = TemporalJwtSigner(pem, timedelta(minutes=10))


def _oidc(key: rsa.RSAPrivateKey, **claims: Any) -> dict[str, str]:  # noqa: ANN401
    now = datetime.now(UTC)
    body = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=5)).timestamp()),
        "repository": REPO,
        "job_workflow_ref": RUNNER_WORKFLOW,
        "run_id": str(ACTIONS_RUN),
        **claims,
    }
    return {"Authorization": f"Bearer {jwt.encode(body, key, algorithm='RS256', headers={'kid': 'gh'})}"}


async def _run(app: FastAPI, client: AsyncClient, workflow_id: str, actions_run: int | None = None) -> str:
    body = {"workflow_id": workflow_id, "project": "fact", "task_key": "M1-03", "workflow_type": "task"}
    run_id = (await client.post("/api/v1/run-records", json=body)).json()["id"]
    if actions_run is not None:
        async with app.state.sessions() as session:
            await record_dispatch(session, run_id, REPO, actions_run)
    return run_id


async def _end(client: AsyncClient, run_id: str) -> None:
    ended = {"status": "finished", "outcome": "succeeded", "ended_at": datetime.now(UTC).isoformat()}
    assert (await client.patch(f"/api/v1/runs/{run_id}", json=ended)).status_code == HTTPStatus.OK


@pytest.mark.usefixtures("github")
async def test_the_dispatched_job_gets_its_runs_credentials_which_reach_that_run_alone(
    app: FastAPI, client: AsyncClient, key: rsa.RSAPrivateKey, fake: FakeApp
) -> None:
    run_id = await _run(app, client, "wf-1", ACTIONS_RUN)
    other = await _run(app, client, "wf-2")
    oidc = _oidc(key)

    issued = await client.post(URL, headers=oidc)

    assert issued.status_code == HTTPStatus.OK, issued.text
    body = issued.json()
    assert (body["run_id"], body["project"]) == (run_id, "fact")
    assert "harness" not in body  # no harness credential: the job's are the project's Actions secrets
    claims = jwt.decode(body["temporal"]["token"], key.public_key(), algorithms=["RS256"])
    assert (claims["sub"], claims["permissions"]) == (
        f"run:{run_id}",
        ["fact-fact:worker"],
    )  # its run's namespace alone
    # the OIDC token is good for the exchange alone
    assert (await client.post("/api/v1/runner/temporal-token", headers=oidc)).status_code == HTTPStatus.FORBIDDEN

    run_token = {"Authorization": f"Bearer {body['session']['token']}"}
    push = {"access": "write", "repositories": [REPO]}

    async def push_token(run: str) -> int:
        answer = await client.post(f"/api/v1/runner/runs/{run}/github-token", json=push, headers=run_token)
        return answer.status_code

    async def upload_url(run: str) -> int:
        url = {"key": f"runs/{run}/implement-1/output.log", "method": "PUT"}
        return (await client.post("/api/v1/artifact-urls", json=url, headers=run_token)).status_code

    async def record_step(run: str) -> int:
        step = {"stage_id": "implement", "executor": "agent", "attempt": 1, "started_at": datetime.now(UTC).isoformat()}
        created = await client.post(f"/api/v1/runs/{run}/steps", json=step, headers=run_token)
        if created.status_code != HTTPStatus.CREATED:
            return created.status_code
        done = {"status": "finished", "outcome": "passed"}
        return (await client.patch(f"/api/v1/steps/{created.json()['id']}", json=done, headers=run_token)).status_code

    async def status(run: str) -> httpx.Response:
        return await client.get(f"/api/v1/runner/runs/{run}/status", headers=run_token)

    assert (await push_token(run_id), await upload_url(run_id)) == (HTTPStatus.OK, HTTPStatus.OK)
    assert (await record_step(run_id), (await status(run_id)).json()["status"]) == (HTTPStatus.OK, "queued")
    for refused in (await push_token(other), await upload_url(other), await record_step(other)):
        assert refused == HTTPStatus.FORBIDDEN
    assert (await status(other)).status_code == HTTPStatus.FORBIDDEN
    # the step of another run, patched by its id, is refused too
    other_step = {"stage_id": "implement", "executor": "agent", "attempt": 1}
    other_id = (await client.post(f"/api/v1/runs/{other}/steps", json=other_step)).json()["id"]
    patched = await client.patch(f"/api/v1/steps/{other_id}", json={"status": "finished"}, headers=run_token)
    assert patched.status_code == HTTPStatus.FORBIDDEN
    assert fake.minted == [([REPO], {"contents": "write", "workflows": "write"})]
    for method, path in [("POST", "/api/v1/runner/temporal-token"), ("GET", "/api/v1/runner/projects")]:
        assert (await client.request(method, path, headers=run_token)).status_code == HTTPStatus.FORBIDDEN
    await _end(client, run_id)
    # an ended run gets no push token, and its job's watch reads the end from its status
    assert (await push_token(run_id), (await status(run_id)).json()["status"]) == (HTTPStatus.CONFLICT, "finished")
    # past the grace after its end, its token is no credential
    long_ago = (datetime.now(UTC) - ENDED_GRACE - timedelta(minutes=1)).isoformat()
    assert (await client.patch(f"/api/v1/runs/{run_id}", json={"ended_at": long_ago})).status_code == HTTPStatus.OK
    assert (await upload_url(run_id), (await status(run_id)).status_code) == (HTTPStatus.UNAUTHORIZED,) * 2


@pytest.mark.usefixtures("github")
@pytest.mark.parametrize(
    ("claims", "refused"),
    [
        ({"aud": "someone-else"}, HTTPStatus.UNAUTHORIZED),
        ({"exp": int((datetime.now(UTC) - timedelta(hours=1)).timestamp())}, HTTPStatus.UNAUTHORIZED),
        (
            {"repository": "Kahncode/elsewhere", "job_workflow_ref": RUNNER_WORKFLOW.replace("fact/", "elsewhere/")},
            HTTPStatus.FORBIDDEN,
        ),
        ({"job_workflow_ref": RUNNER_WORKFLOW.replace("refs/heads/main", "refs/heads/evil")}, HTTPStatus.FORBIDDEN),
        ({"job_workflow_ref": RUNNER_WORKFLOW.replace("fact-runner.yaml", "ci.yaml")}, HTTPStatus.FORBIDDEN),
        ({"run_id": str(ACTIONS_RUN + 1)}, HTTPStatus.FORBIDDEN),  # an Actions run fact did not dispatch
    ],
    ids=["audience", "expired", "repository", "branch", "workflow", "undispatched"],
)
async def test_a_token_of_another_job_is_refused(
    app: FastAPI, client: AsyncClient, key: rsa.RSAPrivateKey, claims: dict[str, Any], refused: HTTPStatus
) -> None:
    await _run(app, client, "wf-1", ACTIONS_RUN)
    assert (await client.post(URL, headers=_oidc(key, **claims))).status_code == refused


@pytest.mark.usefixtures("github")
async def test_the_job_of_an_ended_run_is_refused(app: FastAPI, client: AsyncClient, key: rsa.RSAPrivateKey) -> None:
    await _end(client, await _run(app, client, "wf-1", ACTIONS_RUN))
    assert (await client.post(URL, headers=_oidc(key))).status_code == HTTPStatus.FORBIDDEN


@pytest.mark.usefixtures("github", "fake")
async def test_a_recorded_dispatch_lets_its_job_in_and_is_recorded_once(
    app: FastAPI, client: AsyncClient, key: rsa.RSAPrivateKey
) -> None:
    run_id = await _run(app, client, "wf-1")
    other = await _run(app, client, "wf-2")
    dispatch = {"repository": REPO, "actions_run_id": ACTIONS_RUN}
    assert (await client.post(URL, headers=_oidc(key))).status_code == HTTPStatus.FORBIDDEN

    first = await client.put(f"/api/v1/runs/{run_id}/github-dispatch", json=dispatch)
    again = await client.put(f"/api/v1/runs/{run_id}/github-dispatch", json=dispatch)  # a retried activity
    taken = await client.put(f"/api/v1/runs/{other}/github-dispatch", json=dispatch)

    assert (first.status_code, again.status_code, taken.status_code) == (
        HTTPStatus.OK,
        HTTPStatus.OK,
        HTTPStatus.CONFLICT,
    )
    issued = await client.post(URL, headers=_oidc(key))
    assert issued.status_code == HTTPStatus.OK, issued.text
    assert issued.json()["run_id"] == run_id


@pytest.mark.usefixtures("github", "fake")
async def test_a_job_in_a_repository_no_admin_has_confirmed_is_refused(
    app: FastAPI, client: AsyncClient, key: rsa.RSAPrivateKey
) -> None:
    other = "Kahncode/other"
    run_id = await _run(app, client, "wf-1")
    async with app.state.sessions() as session:
        project = await session.scalar(select(Project).where(Project.name == "fact"))
        assert project is not None
        row = Repository(project_id=project.id, full_name=other)
        session.add(row)
        await record_dispatch(session, run_id, other, ACTIONS_RUN)
    job = _oidc(key, repository=other, job_workflow_ref=f"{other}/.github/workflows/fact-runner.yaml@refs/heads/main")

    refused = await client.post(URL, headers=job)
    async with app.state.sessions() as session, session.begin():
        confirmed = await session.scalar(select(Repository).where(Repository.full_name == other))
        assert confirmed is not None
        confirmed.confirmed_at = datetime.now(UTC)
    issued = await client.post(URL, headers=job)

    assert refused.status_code == HTTPStatus.FORBIDDEN
    assert issued.status_code == HTTPStatus.OK, issued.text

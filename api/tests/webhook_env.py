"""GitHub posting signed webhook deliveries to the API, its fixtures, and a Temporal that records the signals they send."""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fact.api.auth.webhook import signature
from fact.core.github import app as github_app
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from issues_env import PROJECT, write_issues_config
from mirror_github import REPO, FakeApp, MirrorGitHub
from scheduler_env import FakeTemporal, connect_runner

SECRET = "webhook-secret-for-tests"  # noqa: S105
URL = "/api/v1/github/webhook"
REPOSITORY = {"full_name": REPO}


class SignalTemporal(FakeTemporal):
    """Also records each signal sent: (workflow id, signal name, argument)."""

    def __init__(self) -> None:
        super().__init__()
        self.signals: list[tuple[str, str, object]] = []
        self.down = False  # True: each signal fails, as when Temporal is unreachable

    def get_workflow_handle(self, workflow_id: str) -> _Handle:
        return _Handle(self, workflow_id)


class _Handle:
    def __init__(self, temporal: SignalTemporal, workflow_id: str) -> None:
        self.temporal, self.workflow_id = temporal, workflow_id

    async def signal(self, name: str, arg: object) -> None:
        if self.temporal.down:
            msg = "Temporal is unreachable"
            raise RuntimeError(msg)
        self.temporal.signals.append((self.workflow_id, name, arg))


@pytest.fixture
def github() -> MirrorGitHub:
    return MirrorGitHub()


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, github: MirrorGitHub) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_issues_config(tmp_path)))
    monkeypatch.setenv("FACT_GITHUB_WEBHOOKS", "true")
    monkeypatch.setenv("FACT_GITHUB_WEBHOOK_SECRET", SECRET)
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: FakeApp(github))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
async def temporal(app: FastAPI) -> SignalTemporal:
    app.state.temporal = SignalTemporal()
    await connect_runner(app.state, f"{PROJECT}/local")
    return app.state.temporal


@pytest.fixture
async def github_client(app: FastAPI) -> Iterator[AsyncClient]:
    """GitHub, which sends no token: only the signature."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


def issue(n: int) -> dict[str, Any]:
    return {"number": n, "repository_url": f"https://api.github.test/repos/{REPO}"}


async def deliver(
    http: AsyncClient, event: str, delivery: str, payload: dict[str, Any], *, secret: str = SECRET
) -> Any:  # noqa: ANN401
    body = json.dumps({"repository": REPOSITORY, **payload}).encode()
    headers = {
        "X-GitHub-Event": event,
        "X-GitHub-Delivery": delivery,
        "X-Hub-Signature-256": signature(secret, body),
        "Content-Type": "application/json",
    }
    return await http.post(URL, content=body, headers=headers)

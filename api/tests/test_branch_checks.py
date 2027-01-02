"""
A red default branch is one stored `default_branch_red` problem per repository, resolved once green (`fact.api.branch_checks`).

Project `fact` registers `Kahncode/fact`; a fake GitHub answers its default branch's head and the checks on it.
"""

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fact.api.auth.webhook import signature
from fact.api.branch_checks import read_stale
from fact.api.project_problem_inbox import keep_soon
from fact.core.branch_check_models import BranchChecks
from fact.core.github import app as github_app
from fact.core.github import github_client
from fact.core.models import Notification
from fact.core.settings import Settings
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from project_homes import home_contents
from pydantic import SecretStr
from sqlalchemy import select

REPO = "Kahncode/fact"
PROBLEMS = "/api/v1/projects/fact/problems"
SECRET = "webhook-secret-for-tests"  # noqa: S105
RED, REDDER, GREEN = "a" * 40, "b" * 40, "c" * 40


def run(name: str, conclusion: str | None, status: str = "completed") -> dict[str, Any]:
    return {"name": name, "status": status, "conclusion": conclusion, "html_url": f"https://ci.test/{name}"}


@dataclass
class BranchGitHub:
    """`REPO`'s default branch `main` at `head`, with `runs` and `statuses` on it; `calls` counts its reads."""

    head: str = RED
    runs: list[dict[str, Any]] = field(default_factory=list)
    statuses: list[dict[str, Any]] = field(default_factory=list)
    committed: datetime = datetime(2026, 1, 1, tzinfo=UTC)
    calls: int = 0

    def handle(self, request: httpx.Request) -> httpx.Response:
        if (served := home_contents(request)) is not None:
            return served
        if not request.url.path.startswith(f"/repos/{REPO}"):  # another project's config, which `keep_soon` reads
            return httpx.Response(404, json={"message": "Not Found"})
        self.calls += 1
        path = request.url.path.removeprefix(f"/repos/{REPO}")
        answers: dict[str, Any] = {
            "": {"default_branch": "main"},
            "/git/ref/heads/main": {"object": {"sha": self.head}},
            f"/commits/{self.head}/check-runs": {"total_count": len(self.runs), "check_runs": self.runs},
            f"/commits/{self.head}/status": {"statuses": self.statuses},
            f"/git/commits/{self.head}": {"committer": {"date": self.committed.isoformat()}},
        }
        if path not in answers:
            return httpx.Response(404, json={"message": "Not Found"})
        return httpx.Response(200, json=answers[path])


@dataclass
class _Token:
    token: str


@dataclass
class FakeApp:
    github: BranchGitHub

    async def installation_token(self, full_name: str) -> _Token:
        return _Token(f"tok-{full_name}")

    def api_client(self, token: str | None) -> httpx.AsyncClient:
        return github_client(token, api_url="https://gh.test", transport=httpx.MockTransport(self.github.handle))


@pytest.fixture
def github() -> BranchGitHub:
    return BranchGitHub()


@pytest.fixture
def fake_app(github: BranchGitHub, monkeypatch: pytest.MonkeyPatch) -> FakeApp:
    fake = FakeApp(github)
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: fake)
    return fake


async def _pass(app: FastAPI, fake: FakeApp) -> None:
    """Do what a task sync pass does for it: read the stale repositories, then keep the project's problems."""
    async with app.state.sessions() as session:
        await read_stale(session, fake, "fact")
    await keep_soon(app.state.settings, app.state.sessions, ["fact"])


async def _red(client: AsyncClient) -> list[dict[str, Any]]:
    return [p for p in (await client.get(PROBLEMS)).json() if p["case"] == "default_branch_red"]


async def _items(app: FastAPI, *, resolved: bool = False) -> list[Notification]:
    """Return the branch's stored problem: what Home's row and the devices read."""
    red = Notification.notification_type == "default_branch_red"
    async with app.state.sessions() as session:
        items = await session.scalars(select(Notification).where(red))
        return [item for item in items if (item.resolved_at is not None) == resolved]


async def _age(app: FastAPI) -> None:
    """Make every record older than its read-again age, as a few minutes passing does."""
    async with app.state.sessions() as session:
        for row in await session.scalars(select(BranchChecks)):
            row.read_at -= timedelta(hours=1)
        await session.commit()


async def test_a_red_branch_is_one_item_updated_while_red_kept_while_running_and_resolved_once_green(
    app: FastAPI, client: AsyncClient, github: BranchGitHub, fake_app: FakeApp
) -> None:
    github.runs = [run("check", "failure"), run("web", "success"), run("deploy", "skipped")]
    github.statuses = [{"context": "ci/other", "state": "error", "target_url": "https://other.test/1"}]
    await _pass(app, fake_app)

    [problem] = await _red(client)
    assert (problem["severity"], problem["title"]) == ("warning", f"{REPO}: main is red")
    assert problem["dedupe_key"] == f"default_branch_red:fact:{REPO}"
    assert f"https://github.com/{REPO}/commit/{RED}" in problem["detail"]
    assert "- check: https://ci.test/check" in problem["detail"]
    assert "- ci/other: https://other.test/1" in problem["detail"]
    assert "web" not in problem["detail"]
    assert problem["headline"] == f"`main` is red in {REPO}"  # its line's parts, as data
    assert problem["commit"] == {"text": RED[:7], "url": f"https://github.com/{REPO}/commit/{RED}"}
    assert {"text": "check", "url": "https://ci.test/check"} in problem["checks"]
    [item] = await _items(app)
    assert item.body == problem["detail"]

    calls = github.calls
    await _pass(app, fake_app)  # a fresh record: not read again
    assert github.calls == calls

    github.head, github.runs, github.statuses = REDDER, [run("web", "timed_out")], []
    await _age(app)
    await _pass(app, fake_app)
    [again] = await _items(app)
    assert again.id == item.id
    assert "- web: https://ci.test/web" in again.body
    assert "- check" not in again.body

    github.head, github.runs = GREEN, [run("web", None, status="in_progress")]  # still running: as it was
    await _age(app)
    await _pass(app, fake_app)
    assert [n.body for n in await _items(app)] == [again.body]

    github.runs = [run("web", "success")]
    await _pass(app, fake_app)  # a head moved past its record is read again whatever its age
    assert await _red(client) == []
    assert await _items(app) == []
    assert [n.id for n in await _items(app, resolved=True)] == [item.id]


async def test_a_head_with_no_check_is_green_once_old_enough_to_list_them(
    app: FastAPI, github: BranchGitHub, fake_app: FakeApp
) -> None:
    github.runs = [run("check", "action_required")]
    await _pass(app, fake_app)
    assert len(await _items(app)) == 1

    github.head, github.runs, github.committed = GREEN, [], datetime.now(UTC)  # just pushed: none listed yet
    await _age(app)
    await _pass(app, fake_app)
    assert len(await _items(app)) == 1

    github.committed = datetime.now(UTC) - timedelta(hours=1)
    await _age(app)
    await _pass(app, fake_app)
    assert await _items(app) == []


@pytest.fixture
def settings(settings: Settings) -> Settings:
    """Override the default: webhooks on, signed with `SECRET`."""
    return settings.model_copy(update={"github_webhooks": True, "github_webhook_secret": SecretStr(SECRET)})


async def _deliver(app: FastAPI, delivery: str, event: str, payload: dict[str, Any]) -> None:
    body = json.dumps({"repository": {"full_name": REPO, "default_branch": "main"}, **payload}).encode()
    headers = {
        "X-GitHub-Event": event,
        "X-GitHub-Delivery": delivery,
        "X-Hub-Signature-256": signature(SECRET, body),
        "Content-Type": "application/json",
    }
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        (await http.post("/api/v1/github/webhook", content=body, headers=headers)).raise_for_status()


async def test_a_default_branchs_checks_completing_read_it_again_and_keep_the_problem_at_once(
    app: FastAPI,
    github: BranchGitHub,
    fake_app: FakeApp,  # noqa: ARG001 - the App the webhook reads with
) -> None:
    github.runs = [run("check", "startup_failure")]
    await _deliver(app, "d-1", "check_suite", {"action": "completed", "check_suite": {"head_branch": "fact/gh-1"}})
    await _deliver(
        app, "d-2", "check_run", {"action": "created", "check_run": {"check_suite": {"head_branch": "main"}}}
    )
    assert github.calls == 0  # another branch, or not completed: nothing read

    await _deliver(
        app, "d-3", "check_run", {"action": "completed", "check_run": {"check_suite": {"head_branch": "main"}}}
    )
    assert len(await _items(app)) == 1

    github.head, github.runs = GREEN, [run("check", "success")]
    await _deliver(app, "d-4", "status", {"sha": GREEN, "branches": [{"name": "main"}]})
    assert await _items(app) == []

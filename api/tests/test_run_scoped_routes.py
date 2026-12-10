"""
A project run's control activities on run-scoped credentials (`docs/spec/19-cloud.md`, Control and runners).

The run token the worker gets for one run reaches that run's routes and GitHub tokens for its project's repositories,
and nothing of another run or project.

Project `fact` of the test settings names `Kahncode/fact` as its one repository and its task repository.
"""

from datetime import UTC, datetime, timedelta
from http import HTTPStatus

import pytest
from fact.api.auth.run_tokens import ENDED_GRACE
from fact.core.github import app as github_app
from httpx import AsyncClient
from test_runner_github import REPO, FakeApp


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeApp:
    app = FakeApp()
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: app)
    return app


async def _run(client: AsyncClient, workflow_id: str) -> str:
    body = {"workflow_id": workflow_id, "project": "fact", "task_key": "gh:Kahncode/fact#3", "workflow_type": "task"}
    return (await client.post("/api/v1/run-records", json=body)).json()["id"]


async def _run_token(client: AsyncClient, run_id: str, workflow_id: str) -> dict[str, str]:
    body = {"project": "fact", "workflow_id": workflow_id}
    issued = await client.post(f"/api/v1/runner/runs/{run_id}/run-token", json=body)
    assert issued.status_code == HTTPStatus.OK, issued.text
    return {"Authorization": f"Bearer {issued.json()['token']}"}


def _token_url(run_id: str) -> str:
    return f"/api/v1/runner/runs/{run_id}/github-token"


async def test_the_worker_gets_a_run_token_only_for_its_projects_run_of_that_workflow(client: AsyncClient) -> None:
    run_id = await _run(client, "wf-a")
    url = f"/api/v1/runner/runs/{run_id}/run-token"

    other_project = await client.post(url, json={"project": "_factory", "workflow_id": "wf-a"})
    lying_workflow = await client.post(url, json={"project": "fact", "workflow_id": "wf-b"})
    token = await _run_token(client, run_id, "wf-a")
    from_a_run_token = await client.post(url, json={"project": "fact", "workflow_id": "wf-a"}, headers=token)

    assert (other_project.status_code, lying_workflow.status_code) == (HTTPStatus.FORBIDDEN,) * 2
    assert from_a_run_token.status_code == HTTPStatus.FORBIDDEN  # a run token mints no other


async def test_a_run_token_is_issued_within_the_grace_after_the_end_and_none_past_it(client: AsyncClient) -> None:
    run_id = await _run(client, "wf-a")
    ended = {"status": "finished", "outcome": "succeeded", "ended_at": datetime.now(UTC).isoformat()}
    await client.patch(f"/api/v1/runs/{run_id}", json=ended)

    token = await _run_token(client, run_id, "wf-a")  # a restarted worker's, for the bookkeeping after the end
    cost = await client.get(f"/api/v1/runner/runs/{run_id}", headers=token)
    long_ago = (datetime.now(UTC) - ENDED_GRACE - timedelta(minutes=1)).isoformat()
    await client.patch(f"/api/v1/runs/{run_id}", json={"ended_at": long_ago})
    late = await client.post(f"/api/v1/runner/runs/{run_id}/run-token", json={"project": "fact", "workflow_id": "wf-a"})

    assert cost.status_code == HTTPStatus.OK
    assert late.status_code == HTTPStatus.CONFLICT


async def test_a_control_token_reaches_only_the_projects_repositories(client: AsyncClient, fake: FakeApp) -> None:
    run_id = await _run(client, "wf-a")
    token = await _run_token(client, run_id, "wf-a")

    own = await client.post(_token_url(run_id), json={"access": "control", "repositories": [REPO]}, headers=token)
    outside = {"access": "control", "repositories": ["Kahncode/elsewhere"]}
    refused = await client.post(_token_url(run_id), json=outside, headers=token)
    merge = await client.post(_token_url(run_id), json={"access": "merge", "repositories": [REPO]}, headers=token)

    assert (own.status_code, merge.status_code) == (HTTPStatus.OK,) * 2, own.text
    assert refused.status_code == HTTPStatus.FORBIDDEN
    assert [permissions["contents"] for _, permissions in fake.minted] == ["read", "write"]
    assert fake.minted[0][1]["pull_requests"] == "write"


async def test_the_bookkeeping_after_the_end_gets_through_within_the_grace(client: AsyncClient, fake: FakeApp) -> None:
    run_id = await _run(client, "wf-a")
    token = await _run_token(client, run_id, "wf-a")
    control = {"access": "control", "repositories": [REPO]}
    ended = {"status": "finished", "outcome": "succeeded", "ended_at": datetime.now(UTC).isoformat()}
    assert (await client.patch(f"/api/v1/runs/{run_id}", json=ended, headers=token)).status_code == HTTPStatus.OK

    comment = await client.post(_token_url(run_id), json=control, headers=token)
    push = await client.post(_token_url(run_id), json={"access": "write", "repositories": [REPO]}, headers=token)
    cost = await client.get(f"/api/v1/runner/runs/{run_id}", headers=token)
    long_ago = (datetime.now(UTC) - ENDED_GRACE - timedelta(minutes=1)).isoformat()
    await client.patch(f"/api/v1/runs/{run_id}", json={"ended_at": long_ago})
    late = await client.post(_token_url(run_id), json=control, headers=token)

    assert (comment.status_code, cost.status_code) == (HTTPStatus.OK,) * 2
    assert push.status_code == HTTPStatus.CONFLICT  # never a push once it ended
    assert late.status_code == HTTPStatus.UNAUTHORIZED
    assert len(fake.minted) == 1


async def test_a_run_token_reaches_its_runs_routes_and_none_of_another_run(client: AsyncClient) -> None:
    run_id, other = await _run(client, "wf-a"), await _run(client, "wf-b")
    token = await _run_token(client, run_id, "wf-a")
    message = {"author_type": "agent", "author": "a", "body": "hi", "source": "session", "at": "2026-01-01T00:00:00Z"}

    def calls(run: str) -> list[tuple[str, str, dict[str, object]]]:
        notification = {"run_id": run, "notification_type": "gate_waiting", "title": "t", "body": "b"}
        return [
            ("PATCH", f"/api/v1/runs/{run}", {"status": "running"}),
            ("POST", f"/api/v1/runs/{run}/slot", {"ask": False}),
            ("PUT", f"/api/v1/runs/{run}/outputs/change_set", {"output_type": "change_set", "state": "open"}),
            ("PUT", f"/api/v1/runs/{run}/messages/m1", message),
            ("POST", "/api/v1/notifications", notification | {"dedupe_key": f"{run}:gate"}),
            ("GET", f"/api/v1/runner/runs/{run}", {}),
        ]

    async def statuses(run: str) -> list[int]:
        answers = [await client.request(m, url, json=body or None, headers=token) for m, url, body in calls(run)]
        return [answer.status_code for answer in answers]

    own = await statuses(run_id)
    others = await statuses(other)
    # a notification recorded for another run under a key is not read back through it
    same_key = calls(run_id)[4][2] | {"dedupe_key": f"{other}:gate", "run_id": run_id}
    await client.post("/api/v1/notifications", json=calls(other)[4][2] | {"dedupe_key": f"{other}:gate"})
    taken = await client.post("/api/v1/notifications", json=same_key, headers=token)

    assert all(code < HTTPStatus.BAD_REQUEST for code in own), own
    assert others == [HTTPStatus.FORBIDDEN] * len(others)
    assert taken.status_code == HTTPStatus.FORBIDDEN


async def test_a_run_token_writes_only_its_projects_tasks(client: AsyncClient) -> None:
    run_id = await _run(client, "wf-a")
    token = await _run_token(client, run_id, "wf-a")

    async def status(method: str, url: str, body: dict[str, object] | None = None) -> int:
        return (await client.request(method, url, json=body, headers=token)).status_code

    other_issue = await status("POST", "/api/v1/tasks/gh:Kahncode/elsewhere%231/hydrate")
    other_internal = await status("POST", "/api/v1/tasks/fact:_factory/x/labels", {"add": ["a"]})
    other_close = await status("POST", "/api/v1/tasks/fact:_factory/x/close", {})
    own_internal = await status("POST", "/api/v1/tasks/fact:fact/x/labels", {"add": ["a"]})
    other_open_tasks = await status("GET", "/api/v1/projects/_factory/open-tasks")
    own_open_tasks = await status("GET", "/api/v1/projects/fact/open-tasks")

    assert (other_issue, other_internal, other_close, other_open_tasks) == (HTTPStatus.FORBIDDEN,) * 4
    assert own_internal == HTTPStatus.NOT_FOUND  # past the check: the mirror has no such task
    assert own_open_tasks == HTTPStatus.OK

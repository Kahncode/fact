"""A scheduled start keeps a `route` call a worker answers too late, and the next pass reads it, never calling again."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fact.api.app import create_app
from fact.api.scheduler import start_next
from fact.api.sync.budget import Deadline
from fact.api.sync.run import sync_pass
from fact.core.github import app as github_app
from fact.core.hooks import HookOutput
from fact.core.pools import DEFAULT_POOL
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fastapi import FastAPI
from httpx import AsyncClient
from issues_env import PROJECT, write_issues_config
from mirror_github import FakeApp, MirrorGitHub
from mirror_rows import changed_since
from routing_env import BUILD_ID, route_raises
from scheduler_env import Closed, FakeTemporal, connect_runner
from temporalio.client import WorkflowExecutionStatus

KEY, RUN = "gh:acme/app#1", "run-gh-acme-app-1-1"
ERROR = "route raised ValueError: nowhere to go"
WAITING = "waiting for its route answer, since "
ANSWERED = Closed(
    WorkflowExecutionStatus.COMPLETED, None, result=HookOutput(result='"standard"', build_id="a" * 12 + "+answered")
)


@pytest.fixture
def github() -> MirrorGitHub:
    return MirrorGitHub()


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, github: MirrorGitHub) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_issues_config(tmp_path)))
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: FakeApp(github))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
async def temporal(app: FastAPI, github: MirrorGitHub) -> FakeTemporal:
    """One ready issue, whose `route` call a worker took and did not answer in time."""
    github.add(1, "fact:ready")
    await sync_pass(app.state.settings, app.state.sessions, FakeApp(github), Deadline(60))  # type: ignore[arg-type]
    fake = FakeTemporal()
    fake.route = lambda _task: TimeoutError()
    app.state.temporal = fake
    await connect_runner(app.state, f"{PROJECT}/{DEFAULT_POOL}")
    result = await start_next(app.state, PROJECT)
    assert WAITING in result.skipped[0].reason
    assert (len(fake.calls), fake.started) == (1, [])
    fake.route = lambda _task: "standard"  # a second call would answer at once
    return fake


async def test_the_next_pass_starts_the_task_with_the_late_answer_after_an_api_restart(
    settings: Settings, github: MirrorGitHub, temporal: FakeTemporal
) -> None:
    temporal.closed[temporal.calls[0]] = ANSWERED
    restarted = create_app(settings)
    async with restarted.router.lifespan_context(restarted):
        restarted.state.temporal = temporal
        await start_next(restarted.state, PROJECT)

    assert temporal.pins == {RUN: "a" * 12 + "+answered"}  # the version that answered
    assert len(temporal.calls) == 1
    assert github.comments == []  # nothing held


async def test_a_call_still_running_puts_the_task_off_again_and_the_preview_says_so(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    result = await start_next(app.state, PROJECT)

    assert WAITING in result.skipped[0].reason
    assert (len(temporal.calls), temporal.started) == (1, [])
    (planned,) = (await client.get("/api/v1/scheduler/preview")).json()["tasks"]
    assert (planned["hold"], planned["detail"].startswith(WAITING)) == (None, True)

    temporal.closed[temporal.calls[0]] = ANSWERED
    await start_next(app.state, PROJECT)
    assert temporal.started == [RUN]


async def test_a_call_that_failed_holds_the_task_and_is_not_read_again(
    app: FastAPI, github: MirrorGitHub, temporal: FakeTemporal
) -> None:
    temporal.closed[temporal.calls[0]] = Closed(WorkflowExecutionStatus.FAILED, None, failure=route_raises(ERROR))

    result = await start_next(app.state, PROJECT)

    assert result.skipped[0].reason == f"{KEY} is held: routing failed: {ERROR}"
    assert "fact:needs-human" in github.issues[1].labels
    assert temporal.started == []

    github.issues[1].labels.remove("fact:needs-human")  # a person releases it: the hook is called again
    await changed_since(app)
    await sync_pass(app.state.settings, app.state.sessions, FakeApp(github), Deadline(60))  # type: ignore[arg-type]
    await start_next(app.state, PROJECT)
    assert (len(temporal.calls), temporal.started) == (2, [RUN])


@pytest.mark.parametrize("dropped", ["another version is current", "its time ran out"])
async def test_a_dropped_call_has_the_hook_called_again(app: FastAPI, temporal: FakeTemporal, dropped: str) -> None:
    old, build_id = temporal.calls[0], BUILD_ID
    if dropped == "its time ran out":
        temporal.closed[old] = Closed(WorkflowExecutionStatus.TIMED_OUT, None)
    else:
        temporal.closed[old] = ANSWERED
        temporal.build_id = build_id = "b" * 12 + "+newer"

    await start_next(app.state, PROJECT)

    assert len(temporal.calls) == 2  # noqa: PLR2004 - the dropped call and the new one
    assert temporal.pins == {RUN: build_id}

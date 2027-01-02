"""The question of a run that failed: it stays the task's one item, and its answer goes to the task's next run."""

import asyncio
from collections.abc import Iterator
from http import HTTPStatus
from pathlib import Path

import httpx
import pytest
from fact.api.scheduler import start_next
from fact.api.sync.budget import Deadline
from fact.core.conversation_models import PendingInstruction
from fact.core.github import app as github_app
from fact.core.payload_text import UNTRUSTED_CLOSE, UNTRUSTED_OPEN
from fact.core.pools import DEFAULT_POOL
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.types import RunInput
from fastapi import FastAPI
from httpx import AsyncClient
from issues_env import PROJECT, write_issues_config
from mirror_github import FakeApp, MirrorGitHub
from mirror_rows import load, to_read
from pass_env import pass_projects, sync_pass
from run_start_env import start
from scheduler_env import FakeTemporal, add_run, connect_runner
from sqlalchemy import select

READY, NEEDS_HUMAN = "fact:ready", "fact:needs-human"
TASK, GATE = "gh:acme/app#1", "needs_human-1"
QUESTION = "Which login provider comes first? " + "Google covers most of the sign-ups we saw. " * 120  # over a note
OPTIONS = [{"label": "Google", "meaning": "Most sign-ups."}, {"label": "GitLab", "meaning": "Two teams asked."}]
ENDED = "2026-11-28T00:00:00Z"


@pytest.fixture
def github() -> MirrorGitHub:
    github = MirrorGitHub()
    github.add(1, READY)
    return github


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, github: MirrorGitHub) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_issues_config(tmp_path)))
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: FakeApp(github))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
async def temporal(app: FastAPI) -> FakeTemporal:
    app.state.temporal = FakeTemporal()
    await connect_runner(app.state, f"{PROJECT}/{DEFAULT_POOL}")
    return app.state.temporal


@pytest.fixture
async def asked(app: FastAPI, client: AsyncClient, github: MirrorGitHub, temporal: FakeTemporal) -> str:
    """Return the task's third run in a row to fail, the failure cap, which asked a question first."""
    for n in (1, 2):
        await add_run(
            client, n, TASK, "scheduler", project=PROJECT, status="finished", outcome="failed", ended_at=ENDED
        )
    await _sync(app, github)
    await start_next(app.state, PROJECT)
    (workflow_id,) = temporal.started
    spec = temporal.inputs[workflow_id][1]
    assert isinstance(spec, RunInput)
    step = {"stage_id": "needs_human", "executor": "gate", "attempt": 1, "started_at": "2026-11-27T00:00:00Z"}
    step_id = (await client.post(f"/api/v1/runs/{spec.run_id}/steps", json=step)).json()["id"]
    details = {"human_need": "instruction", "summary": QUESTION, "question": QUESTION, "options": OPTIONS}
    waiting = {"status": "waiting", "outputs": {"gate_id": GATE, "details": details}}
    await client.patch(f"/api/v1/steps/{step_id}", json=waiting)
    item = {"run_id": spec.run_id, "notification_type": "gate_waiting", "title": "asks", "body": QUESTION}
    await client.post("/api/v1/notifications", json=item | {"dedupe_key": f"{spec.run_id}:gate:{GATE}"})
    github.issues[1].labels.append(NEEDS_HUMAN)  # as the gate's report does
    ended = {"status": "finished", "outcome": "failed", "ended_at": ENDED}
    assert (await client.patch(f"/api/v1/runs/{spec.run_id}", json=ended)).status_code == HTTPStatus.OK
    return spec.run_id


async def _sync(app: FastAPI, github: MirrorGitHub) -> None:
    await sync_pass(app.state.settings, app.state.sessions, FakeApp(github), Deadline(60))


async def _inbox(client: AsyncClient) -> list[str]:
    return [n["notification_type"] for n in (await client.get("/api/v1/notifications")).json()["items"]]


async def _answer(client: AsyncClient, run_id: str, note: str = "2") -> httpx.Response:
    return await client.post(f"/api/v1/runs/{run_id}/gates/{GATE}", json={"decision": "approve", "note": note})


async def _instructions(app: FastAPI) -> list[str]:
    async with app.state.sessions() as session:
        return list(await session.scalars(select(PendingInstruction.body)))


async def test_the_question_is_the_tasks_one_item_and_nothing_starts_before_its_answer(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub, temporal: FakeTemporal, asked: str
) -> None:
    await pass_projects(app.state, FakeApp(github), Deadline(60))

    assert await _inbox(client) == ["gate_waiting"]
    assert len(temporal.started) == 1
    task = (await client.get(f"/api/v1/projects/{PROJECT}/tasks/gh:acme/app%231")).json()
    assert (task["needs"]["run_id"], task["needs"]["gate_id"]) == (asked, GATE)
    assert [each["label"] for each in task["needs"]["options"]] == ["Google", "GitLab"]


async def test_the_answer_releases_the_task_and_its_next_run_gets_it_with_the_question(
    client: AsyncClient, github: MirrorGitHub, temporal: FakeTemporal, asked: str
) -> None:
    note = "x" * 4000  # the longest one a gate takes

    answered = await _answer(client, asked, note)
    again = await _answer(client, asked, "GitLab")

    assert (answered.status_code, again.status_code) == (HTTPStatus.OK, HTTPStatus.CONFLICT), answered.text
    assert NEEDS_HUMAN not in github.issues[1].labels
    assert await _inbox(client) == []
    _, started = temporal.started  # past the failure cap: a person released the streak
    spec = temporal.inputs[started][1]
    assert isinstance(spec, RunInput)
    (instruction,) = spec.instructions
    # the failed run wrote the question, so it is data; only the answer speaks for the person
    question, answer = instruction.text.split(UNTRUSTED_CLOSE)
    assert QUESTION.strip() in question.split(UNTRUSTED_OPEN)[1]
    assert note in answer


async def test_two_answers_at_once_store_one(app: FastAPI, client: AsyncClient, asked: str) -> None:
    answers = await asyncio.gather(_answer(client, asked, "1"), _answer(client, asked, "2"))

    assert sorted(each.status_code for each in answers) == [HTTPStatus.OK, HTTPStatus.CONFLICT]
    (stored,) = await _instructions(app)
    picked = "Google: Most sign-ups." if answers[0].status_code == HTTPStatus.OK else "GitLab: Two teams asked."
    assert stored.endswith(picked)  # a number alone is written out, as a run going does


async def test_a_label_github_refuses_to_remove_leaves_the_question_open(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub, asked: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    handle = github.handle

    def refusing(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"message": "no"}) if request.method == "DELETE" else handle(request)

    monkeypatch.setattr(github, "handle", refusing)

    refused = await _answer(client, asked)

    assert refused.status_code == HTTPStatus.BAD_GATEWAY, refused.text
    assert await _inbox(client) == ["gate_waiting"]
    assert await _instructions(app) == []


@pytest.mark.parametrize("released_by", ["label", "closed", "later_run"])
async def test_what_releases_the_task_resolves_the_question(  # noqa: PLR0913, PLR0917 - fixtures
    app: FastAPI, client: AsyncClient, github: MirrorGitHub, temporal: FakeTemporal, asked: str, released_by: str
) -> None:
    await _sync(app, github)
    if released_by == "later_run":
        started = await start(client, project=PROJECT, task_key=TASK, restart_of=asked)
        assert started.status_code == HTTPStatus.CREATED, started.text
    else:
        if released_by == "label":
            github.issues[1].labels.remove(NEEDS_HUMAN)
        else:
            github.issues[1].state = "closed"
        hydrated = await client.post("/api/v1/tasks/gh:acme/app%231/hydrate")  # as the issue's webhook does
        assert hydrated.status_code == HTTPStatus.OK, hydrated.text

    assert await _inbox(client) == []
    assert (await _answer(client, asked)).status_code == HTTPStatus.CONFLICT
    assert await _instructions(app) == []
    assert len(temporal.started) <= 2  # noqa: PLR2004


async def test_the_answer_releases_the_row_though_the_read_after_it_failed(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub, asked: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _sync(app, github)  # the row shows the hold
    monkeypatch.setattr(github, "_graphql", lambda _request: httpx.Response(502, json={"message": "Bad Gateway"}))

    answered = await _answer(client, asked)

    assert answered.status_code == HTTPStatus.OK, answered.text
    async with app.state.sessions() as session:
        assert NEEDS_HUMAN not in (await load(session))[TASK].labels
    assert await to_read(app) == {TASK}

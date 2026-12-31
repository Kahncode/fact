"""
A chat's token (`docs/spec/chat-access.md`): who its runner gets it for, what it reads, and when it ends.

What it may do on every route is the route matrix's (`test_route_matrix`, the caller `token_chat`). Projects `fact` and
`remote` of the test settings are private here, with roles that count, on a factory with accounts.
"""

import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from http import HTTPStatus

import pytest
import temporal_server
from fact.api.auth import api_tokens, chat_tokens, pool_tokens, run_tokens
from fact.core.access_models import ProjectAccess, User
from fact.core.auth_models import ApiToken
from fact.core.enums import RunStatus, RunTrigger
from fact.core.gates import SEND_MESSAGE, SessionAck, SessionAction
from fact.core.models import Project, Run, Step
from fact.core.runner_models import GitHubDispatch
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from people import cookie_headers, person
from run_start_env import Connection
from sqlalchemy import delete, select, update
from structlog.testing import capture_logs
from temporalio import workflow
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

MACHINE = {"X-Fact-Machine-Id": "machine-1"}
POOL = "fact/local"
QUEUE = "wf-test"
RUN = "chat-run"
TASK = "fact:fact/plan-1"
LOG = "line\n" * 5000
TOKENS = "/api/v1/account/api-tokens"


@workflow.defn(name="senders", sandboxed=False)
class Senders:
    """Ends at its first message, with who the API says sent it."""

    def __init__(self) -> None:
        self._first: SessionAction | None = None

    @workflow.run
    async def run(self) -> int | None:
        await workflow.wait_condition(lambda: self._first is not None and workflow.all_handlers_finished())
        return self._first.user_id if self._first else None

    @workflow.update(name=SEND_MESSAGE)
    def send_message(self, action: SessionAction) -> SessionAck:
        self._first = action
        return SessionAck(queued=False)


@dataclass
class World:
    app: FastAPI
    http: AsyncClient  # with no credential of its own
    people: dict[str, int]
    cookies: dict[str, str]
    pools: dict[str, str]  # a pool -> a token of it

    async def ask(self, name: str = "ada", *, pool: str = POOL, run: str = RUN, **headers: str) -> Response:
        """Ask for the person's token as a runner of `pool` does."""
        headers = headers or {"Authorization": f"Bearer {self.pools[pool]}", **MACHINE}
        body = {"user_id": self.people[name]}
        return await self.http.post(f"/api/v1/runner/runs/{run}/chat-token", json=body, headers=headers)

    async def token(self, name: str = "ada") -> dict[str, str]:
        answer = await self.ask(name)
        assert answer.status_code == HTTPStatus.OK, answer.text
        return {"Authorization": f"Bearer {answer.json()['token']}"}

    async def status(self, url: str, headers: dict[str, str]) -> int:
        return (await self.http.get(url, headers=headers)).status_code


@pytest.fixture(scope="module")
async def env() -> AsyncIterator[WorkflowEnvironment]:
    async with await temporal_server.start_time_skipping(data_converter=pydantic_data_converter) as e:
        yield e


@pytest.fixture
async def world(app: FastAPI) -> AsyncIterator[World]:
    """Ada started an open chat of `fact`, Bob wrote in it since, Eve is a member who only reads it."""
    app.state.auth.supabase = object()  # the factory has accounts: no route here verifies a sign-in
    async with app.state.sessions() as session, session.begin():
        await session.execute(update(Project).values(internal=False))
    roles = {"fact": "admin", "remote": "member"}
    cookies = {name: await person(app, name, roles) for name in ("ada", "bob", "eve")}
    async with app.state.sessions() as session, session.begin():
        people = {user.supabase_id: user.id for user in await session.scalars(select(User))}
        project_id = await session.scalar(select(Project.id).where(Project.name == "fact"))
        chat = {"project_id": project_id, "task_key": TASK, "workflow_type": "chat", "pool": POOL}
        run = Run(id=RUN, workflow_id="wf-chat", trigger=RunTrigger.PLAN, status=RunStatus.RUNNING, **chat)
        run.started_by_user = people["ada"]
        session.add(run)
        await session.flush()
        ref = f"runs/{RUN}/steps/chat/1/log.txt"
        session.add(Step(run_id=RUN, stage_id="chat", executor="agent", log_ref=ref))
        session.add(MirroredTask(key=TASK, project="fact", title="A chat", state="open"))
    app.state.artifacts.put_bytes(ref, LOG.encode())
    await chat_tokens.note_writer(app.state.sessions, RUN, people["bob"])
    pools = {}
    for pool in (POOL, "fact/other", "remote/local"):
        async with app.state.sessions() as session:
            pools[pool] = (await pool_tokens.create(session, pool, "test")).token
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test", follow_redirects=True) as http:
        yield World(app, http, people, cookies, pools)


async def test_it_reads_the_chats_project_whole_and_another_only_once_its_person_allows_it(world: World) -> None:
    mine = await world.token()
    get = world.http.get
    assert (await get(f"/api/v1/runs/{RUN}", headers=mine)).json()["id"] == RUN
    assert (await get(f"/api/v1/artifacts/runs/{RUN}/steps/chat/1/log.txt", headers=mine)).text == LOG
    assert (await get("/api/v1/projects/fact/tasks", headers=mine)).status_code == HTTPStatus.OK
    assert [each["name"] for each in (await get("/api/v1/projects", headers=mine)).json()] == ["fact"]
    assert await world.status("/api/v1/projects/remote", mine) == HTTPStatus.PRECONDITION_REQUIRED
    assert await world.status("/api/v1/projects/remote", cookie_headers(world.cookies["ada"])) == HTTPStatus.OK


async def test_each_person_has_one_value_reused_unlisted_and_logged_nowhere(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    with capture_logs() as logs:
        first, again, bobs = await world.token(), await world.token(), await world.token("bob")
    assert first == again != bobs
    values = [headers["Authorization"].removeprefix("Bearer ") for headers in (first, bobs)]
    assert not [value for value in values if value in f"{logs} {caplog.text}"]
    async with world.app.state.sessions() as session:
        rows = {row.user_id: row for row in await session.scalars(select(ApiToken))}
    hashes = {rows[world.people[name]].token_hash for name in ("ada", "bob")}
    assert hashes == {api_tokens.token_hash(value) for value in values}
    assert len(rows) == len(values)

    me = cookie_headers(world.cookies["ada"], "http://test")
    assert (await world.http.get(TOKENS, headers=me)).json()["tokens"] == []
    revoked = await world.http.delete(f"{TOKENS}/{rows[world.people['ada']].id}", headers=me)
    assert revoked.status_code == HTTPStatus.NOT_FOUND


async def test_access_lost_is_lost_to_the_token_at_its_next_call(world: World) -> None:
    mine = await world.token()
    async with world.app.state.sessions() as session, session.begin():
        await session.execute(delete(ProjectAccess).where(ProjectAccess.user_id == world.people["ada"]))
    assert await world.status(f"/api/v1/runs/{RUN}", mine) == HTTPStatus.NOT_FOUND


@pytest.mark.parametrize("outcome", ["succeeded", "stopped", "failed"])
async def test_it_ends_with_the_run_however_it_ends(world: World, outcome: str) -> None:
    mine = await world.token()
    ended = {"status": "finished", "outcome": outcome, "ended_at": datetime.now(UTC).isoformat()}
    runner = {"Authorization": f"Bearer {world.pools[POOL]}", **MACHINE}
    assert (await world.http.patch(f"/api/v1/runs/{RUN}", json=ended, headers=runner)).is_success
    assert await world.status("/api/v1/projects/fact", mine) == HTTPStatus.UNAUTHORIZED
    assert (await world.ask()).status_code == HTTPStatus.CONFLICT


async def test_a_run_that_never_ends_leaves_none_alive_a_day_after_its_last_turn(world: World) -> None:
    sessions, now = world.app.state.sessions, datetime.now(UTC)
    later = now + timedelta(hours=20)
    async with sessions() as session:
        value, _ = await chat_tokens.issue(session, "secret", RUN, world.people["ada"], now)
        assert await chat_tokens.issue(session, "secret", RUN, world.people["ada"], later) == (
            value,
            later + timedelta(days=1),
        )
    assert await api_tokens.use(sessions, value, now=now + timedelta(hours=30)) is not None
    assert await api_tokens.use(sessions, value, now=later + timedelta(days=1)) is None


async def test_the_route_refuses_who_does_not_serve_the_run_and_who_did_not_write(world: World) -> None:
    refused = [
        await world.ask(pool="fact/other"),  # of the project, but not the run's pool
        await world.ask(pool="remote/local"),
        await world.ask("eve"),  # may write in the project, and wrote nothing here
        await world.ask(**cookie_headers(world.cookies["ada"], "http://test")),
        await world.ask(Authorization=f"Bearer {_service(world.app)}"),
    ]
    assert [answer.status_code for answer in refused] == [HTTPStatus.FORBIDDEN] * len(refused)


def _service(app: FastAPI) -> str:
    return next(iter(app.state.auth.tokens))


async def test_a_github_job_gets_its_own_runs_and_any_other_run_token_none(world: World) -> None:
    async with world.app.state.sessions() as session:
        token, _ = await run_tokens.create(session, RUN)
    bearer = f"Bearer {token}"
    assert (await world.ask(Authorization=bearer)).status_code == HTTPStatus.FORBIDDEN
    async with world.app.state.sessions() as session, session.begin():
        at = datetime.now(UTC)
        session.add(GitHubDispatch(run_id=RUN, repository="o/r", actions_run_id="1", dispatched_at=at))
    assert (await world.ask(Authorization=bearer)).status_code == HTTPStatus.OK


async def test_a_run_that_is_no_chat_and_a_factory_without_accounts_get_none(world: World) -> None:
    async with world.app.state.sessions() as session, session.begin():
        await session.execute(update(Run).values(trigger=RunTrigger.MANUAL))
    assert (await world.ask()).status_code == HTTPStatus.CONFLICT
    async with world.app.state.sessions() as session, session.begin():
        await session.execute(update(Run).values(trigger=RunTrigger.PLAN))
    world.app.state.auth.supabase = None
    assert (await world.ask()).status_code == HTTPStatus.CONFLICT


async def test_a_sent_message_makes_its_sender_a_writer_before_the_workflow_hears_whose_it_is(
    world: World,
    env: WorkflowEnvironment,
) -> None:
    world.app.state.temporal = Connection(env.client)
    eve = cookie_headers(world.cookies["eve"], "http://test")
    base = f"/api/v1/runs/{RUN}/session"
    async with Worker(env.client, task_queue=QUEUE, workflows=[Senders]):
        handle = await env.client.start_workflow(Senders.run, id="wf-chat", task_queue=QUEUE)
        sent = await world.http.post(f"{base}/messages", json={"text": "What failed?"}, headers=eve)
        assert sent.status_code == HTTPStatus.OK, sent.text
        assert await handle.result() == world.people["eve"]
    assert (await world.ask("eve")).status_code == HTTPStatus.OK

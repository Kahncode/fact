"""An open chat of `fact` and its agent, for the tests of what a chat's token does: Ada's, with Bob a member too."""

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from http import HTTPStatus
from typing import Any

from fact.api.auth import chat_tokens
from fact.core.access_models import User
from fact.core.enums import RunOutcome, RunStatus, RunTrigger
from fact.core.gates import SessionAck, SessionAction
from fact.core.model_columns import utcnow
from fact.core.models import Project, Run
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI
from httpx import AsyncClient, Response
from people import cookie_headers, person
from sqlalchemy import select, update

CHAT, TARGET = "chat-run", "targetrun"  # a gate chat's key takes letters and digits
CHAT_TASK, TASK = "fact:fact/plan-1", "gh:acme/app#228"
STOP = f"/api/v1/runs/{TARGET}/stop"
LABELS = f"/api/v1/projects/fact/tasks/{TASK.replace('#', '%23')}/labels"


class _Handle:
    def __init__(self, workflow_id: str, temporal: FakeTemporal) -> None:
        self._id, self._temporal = workflow_id, temporal

    async def cancel(self, **_kwargs: object) -> None:
        self._temporal.cancels.append(self._id)

    async def execute_update(self, name: str, arg: Any, **_kwargs: object) -> SessionAck:  # noqa: ANN401
        self._temporal.updates.append((self._id, name, arg))
        return SessionAck()

    async def query(self, *_args: object, **_kwargs: object) -> None:
        msg = "no worker in this test"
        raise RuntimeError(msg)


async def _none() -> AsyncIterator[object]:
    for each in ():
        yield each


@dataclass
class FakeTemporal:
    """A Temporal whose workflows take every cancel and update, and answer no query."""

    cancels: list[str] = field(default_factory=list)
    updates: list[tuple[str, str, Any]] = field(default_factory=list)

    async def client(self, namespace: str | None = None) -> FakeTemporal:  # noqa: ARG002 - every namespace alike
        return self

    async def list_schedules(self) -> AsyncIterator[object]:
        return _none()

    def get_workflow_handle(self, workflow_id: str) -> _Handle:
        return _Handle(workflow_id, self)

    def told(self) -> list[SessionAction]:
        return [arg for _, _, arg in self.updates if isinstance(arg, SessionAction)]


@dataclass
class Chat:
    app: FastAPI
    http: AsyncClient
    temporal: FakeTemporal
    people: dict[str, int]
    cookies: dict[str, str]
    tokens: dict[str, dict[str, str]]  # each person's agent's headers

    async def act(self, method: str, url: str, body: Any = None, *, who: str = "ada") -> Response:  # noqa: ANN401
        """Call as `who`'s agent."""
        return await self.http.request(method, url, json=body, headers=self.tokens[who])

    async def asks(self, method: str, url: str, body: Any = None, *, who: str = "ada") -> str:  # noqa: ANN401
        """Call as `who`'s agent, which must ask; return the request's id."""
        answer = await self.act(method, url, body, who=who)
        assert answer.status_code == HTTPStatus.PRECONDITION_REQUIRED, answer.text
        return answer.json()["detail"]["needs_person"]

    async def answer(self, request_id: str, *, allow: bool, who: str = "ada") -> Response:
        """Press Allow or Deny as the person."""
        headers = cookie_headers(self.cookies[who], "http://test")
        url = f"/api/v1/runs/{CHAT}/chat/requests/{request_id}"
        return await self.http.post(url, json={"allow": allow}, headers=headers)

    async def allow_all(self, *, on: bool = True) -> None:
        headers = cookie_headers(self.cookies["ada"], "http://test")
        answer = await self.http.put(f"/api/v1/runs/{CHAT}/chat/allow-all", json={"on": on}, headers=headers)
        assert answer.status_code == HTTPStatus.OK, answer.text

    async def shown(self, who: str = "ada") -> dict[str, Any]:
        headers = cookie_headers(self.cookies[who])
        return (await self.http.get(f"/api/v1/runs/{CHAT}/chat/requests", headers=headers)).json()

    async def ends(self, outcome: RunOutcome) -> None:
        """End the chat's run."""
        async with self.app.state.sessions() as session, session.begin():
            ended = {"status": RunStatus.FINISHED, "outcome": outcome, "ended_at": utcnow()}
            await session.execute(update(Run).where(Run.id == CHAT).values(**ended))


async def open_chat(app: FastAPI, http: AsyncClient) -> Chat:
    """Ada (admin of `fact`, member of `remote`) and Bob (member of `fact`) write in a chat; a run of #228 goes on."""
    app.state.auth.supabase = object()  # the factory has accounts
    app.state.temporal = temporal = FakeTemporal()
    async with app.state.sessions() as session, session.begin():
        await session.execute(update(Project).values(internal=False))
    cookies = {
        "ada": await person(app, "ada", {"fact": "admin", "remote": "member"}, login="ada"),
        "bob": await person(app, "bob", {"fact": "member"}, login="bob"),
    }
    async with app.state.sessions() as session, session.begin():
        people = {user.supabase_id: user.id for user in await session.scalars(select(User))}
        project_id = await session.scalar(select(Project.id).where(Project.name == "fact"))
        going = {"project_id": project_id, "status": RunStatus.RUNNING, "pool": "fact/local", "started_at": utcnow()}
        chat = {"task_key": CHAT_TASK, "workflow_type": "chat", "trigger": RunTrigger.PLAN}
        session.add(Run(id=CHAT, workflow_id="wf-chat", started_by_user=people["ada"], **chat, **going))
        target = {"task_key": TASK, "workflow_type": "standard", "trigger": RunTrigger.MANUAL}
        session.add(Run(id=TARGET, workflow_id="wf-target", **target, **going))
        session.add(MirroredTask(key=CHAT_TASK, project="fact", title="A chat", state="open"))
        session.add(MirroredTask(key=TASK, project="fact", title="A task", state="open"))
    tokens = {}
    for name in cookies:
        await chat_tokens.note_writer(app.state.sessions, CHAT, people[name])
        async with app.state.sessions() as session:
            value, _ = await chat_tokens.issue(session, "secret", CHAT, people[name])
        tokens[name] = {"Authorization": f"Bearer {value}"}
    return Chat(app, http, temporal, people, cookies, tokens)

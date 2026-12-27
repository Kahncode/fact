"""Shared by the results chat tests: open a subject's chat, and have its agent propose an ending."""

from http import HTTPStatus
from typing import Any

from fact.core.models import Project
from fact.core.run_output_keys import PROPOSAL_KEY
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from people import cookie_headers, person
from planning_env import add_output
from sqlalchemy import select
from task_repo import PROJECT

CHAT = f"/api/v1/projects/{PROJECT}/results-chat"
MESSAGE = "Help me decide what to do with these results."


async def say(client: AsyncClient, subject: str, name: str, message: str = MESSAGE) -> Response:
    return await client.post(CHAT, json={"subject": subject, "name": name, "message": message})


async def open_chat(client: AsyncClient, subject: str, name: str) -> dict[str, str]:
    started = await say(client, subject, name)
    assert started.status_code == HTTPStatus.CREATED, started.text
    return started.json()


async def read_chat(client: AsyncClient, key: str) -> dict[str, Any]:
    return (await client.get(CHAT, params={"key": key})).json()


async def propose(app: FastAPI, run_id: str, ending: str, **needs: object) -> None:
    """Record what the agent proposes, as its session stores it after a turn."""
    await add_output(app, run_id, PROPOSAL_KEY, {"ending": {"name": ending, "text": "Why.", **needs}})


async def take(client: AsyncClient, run_id: str, how: str, name: str, runs: int | None = None) -> Response:
    body = {"name": name} if runs is None else {"name": name, "runs": runs}
    return await client.post(f"/api/v1/runs/{run_id}/ending/{how}", json=body)


async def as_member(app: FastAPI) -> AsyncClient:
    """Return a client of a person who writes in the project and is none of its admins; the caller closes it."""
    async with app.state.sessions() as session, session.begin():
        project = await session.scalar(select(Project).where(Project.name == PROJECT))
        assert project is not None
        project.internal = False  # its roles count outside the factory's own organization
    cookie = await person(app, "ada", {PROJECT: "member"})
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    return AsyncClient(transport=transport, base_url="http://test", headers=cookie_headers(cookie, "http://test"))

"""What the tests of a project's problems share: its banner's list, what is stored of it, and its runners."""

from http import HTTPStatus

from fact.api.project_problem_inbox import keep_soon
from fact.core.models import Notification, Project
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select

POOL = "fact/docker"
PROBLEMS = "/api/v1/projects/fact/problems"
HEARTBEAT = "/api/v1/runner/heartbeat"


async def problems(client: AsyncClient) -> list[tuple[str, str]]:
    return [(p["case"], p["severity"]) for p in (await client.get(PROBLEMS)).json()]


async def stored(app: FastAPI) -> list[tuple[str, str]]:
    """Return the notification type and severity of each open stored problem of `fact`, which Home, the devices and `starved` read."""
    async with app.state.sessions() as session:
        query = select(Notification).join(Project, Project.id == Notification.project_id)
        rows = await session.scalars(query.where(Project.name == "fact", Notification.resolved_at.is_(None)))
        return sorted((item.notification_type, item.severity) for item in rows)


async def heartbeat(client: AsyncClient, machine: str, hold: str | None = None, **sign_ins: str) -> None:
    """Send a heartbeat of a runner of `POOL` on `machine`, with a token of its own, as a project's admin makes it; `sign_ins` by harness."""
    made = await client.post("/api/v1/pools/fact/docker/tokens", json={"name": machine})
    runner = {"Authorization": f"Bearer {made.json()['token']}", "X-Fact-Machine-Id": machine}
    pools = [{"pool": POOL, "slots": 2, "free": 2, "hold": hold, "harness_sign_ins": sign_ins}]
    response = await client.put(HEARTBEAT, json={"machine_id": machine, "pools": pools}, headers=runner)
    assert response.status_code == HTTPStatus.OK


async def keep(app: FastAPI) -> None:
    await keep_soon(app.state.settings, app.state.sessions, ["fact"])

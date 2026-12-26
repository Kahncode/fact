"""A project whose repository GitHub refuses fact (`fact.api.project_problems`, `access_refused`)."""

from http import HTTPStatus

from fact.core.capacity import not_running_hold
from httpx import AsyncClient

POOL = "fact/docker"
PROBLEMS = "/api/v1/projects/fact/problems"
HEARTBEAT = "/api/v1/runner/heartbeat"


async def _problems(client: AsyncClient) -> list[tuple[str, str]]:
    return [(p["case"], p["severity"]) for p in (await client.get(PROBLEMS)).json()]


async def _heartbeat(client: AsyncClient, machine: str, hold: str | None = None) -> None:
    """Send a heartbeat of a runner of `POOL` on `machine`, with a token of its own, as a project's admin makes it."""
    made = await client.post("/api/v1/pools/fact/docker/tokens", json={"name": machine})
    runner = {"Authorization": f"Bearer {made.json()['token']}", "X-Fact-Machine-Id": machine}
    pools = [{"pool": POOL, "slots": 2, "free": 2, "hold": hold}]
    response = await client.put(HEARTBEAT, json={"machine_id": machine, "pools": pools}, headers=runner)
    assert response.status_code == HTTPStatus.OK


async def test_a_refused_repository_stands_for_the_hold_of_the_runners_it_keeps_from_running_the_project(
    client: AsyncClient,
) -> None:
    await _heartbeat(client, "m1", not_running_hold("fact"))
    error = "project fact: cannot read its home Kahncode/fact"
    body = {
        "notification_type": "error",
        "project": "fact",
        "title": "Project fact: GitHub refuses the factory its home",
        "body": error,
        "dedupe_key": "version_refused:fact:access",
        "refusal": {"class": "access"},
    }
    made = await client.post("/api/v1/notifications", json=body)

    (problem,) = (await client.get(PROBLEMS)).json()
    assert (problem["case"], problem["severity"]) == ("access_refused", "error")
    assert (problem["detail"], problem["notification_id"]) == (error, made.json()["id"])

    await _heartbeat(client, "m2", "Docker is not available on this runner")  # another cause is still said
    assert await _problems(client) == [("access_refused", "error"), ("runner_problem", "error")]

    await _heartbeat(client, "m1")  # a version of it runs there
    assert await _problems(client) == [("access_refused", "warning"), ("runner_problem", "warning")]

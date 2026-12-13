"""
A project's problems (`fact.api.project_problems`): the banner's list, most severe first, and each one's Inbox item.

Project `fact` runs on its `docker` pool (`fact/docker`, its `.fact/project.yaml`).
"""

from http import HTTPStatus

from fact.api import pool_pauses
from fact.api.auth import pool_tokens
from fact.api.project_problem_inbox import keep_all
from fact.core import generations
from fact.core.generations import Generation
from fastapi import FastAPI
from httpx import AsyncClient

POOL = "fact/docker"
PROBLEMS = "/api/v1/projects/fact/problems"
HEARTBEAT = "/api/v1/runner/heartbeat"
REFUSAL = {"class": "project", "worker": "control", "home_sha": "a" * 40, "file": ".fact/project.yaml", "line": 3}
DOCKER = {"class": "machine", "worker": "runner", "machine_id": "studio-mac", "pool": POOL}


async def _problems(client: AsyncClient) -> list[tuple[str, str]]:
    return [(p["case"], p["severity"]) for p in (await client.get(PROBLEMS)).json()]


async def _inbox(client: AsyncClient) -> list[str]:
    items = (await client.get("/api/v1/projects/fact/notifications")).json()["items"]
    return sorted(n["notification_type"] for n in items)


async def _heartbeat(client: AsyncClient, machine: str, hold: str | None = None) -> None:
    """Send a heartbeat of a runner of `POOL` on `machine`, with a token of its own, as a project's admin makes it."""
    made = await client.post("/api/v1/pools/fact/docker/tokens", json={"name": machine})
    runner = {"Authorization": f"Bearer {made.json()['token']}", "X-Fact-Machine-Id": machine}
    pools = [{"pool": POOL, "slots": 2, "free": 2, "hold": hold}]
    response = await client.put(HEARTBEAT, json={"machine_id": machine, "pools": pools}, headers=runner)
    assert response.status_code == HTTPStatus.OK


async def _refuse(client: AsyncClient) -> None:
    body = {
        "notification_type": "error",
        "project": "fact",
        "title": "Project fact: the worker refused its version",
        "body": "fact-check failed: .fact/project.yaml line 3",
        "dedupe_key": f"version_refused:fact:{'a' * 40}:",
        "refusal": REFUSAL,
    }
    assert (await client.post("/api/v1/notifications", json=body)).status_code == HTTPStatus.CREATED


async def _keep(app: FastAPI) -> None:
    async with app.state.sessions() as session:
        await keep_all(app.state.settings, session)


async def test_a_refusal_is_an_error_while_no_version_runs_and_a_warning_once_one_does(
    app: FastAPI, client: AsyncClient
) -> None:
    await _heartbeat(client, "m1")
    await _refuse(client)
    assert await _problems(client) == [("config_refused", "warning")]  # the version before it runs

    directory = generations.generations_dir(app.state.settings.data_dir)
    generations.write(directory, Generation("1-aaaaaaaaaaaa", "a" * 40, incompatible={"fact": "refused"}))

    (problem,) = (await client.get(PROBLEMS)).json()
    assert (problem["case"], problem["severity"]) == ("config_refused", "error")
    assert (problem["detail"], problem["refusal"]["file"]) == (
        "fact-check failed: .fact/project.yaml line 3",
        REFUSAL["file"],
    )
    assert problem["notification_id"] is not None


async def test_no_runner_connected_is_an_error_and_an_inbox_item_until_one_connects(
    app: FastAPI, client: AsyncClient
) -> None:
    assert await _problems(client) == [("no_runner", "error")]
    await _keep(app)
    assert await _inbox(client) == ["no_runner"]

    await _heartbeat(client, "m1")

    assert (await _problems(client), await _inbox(client)) == ([], [])


async def test_one_runner_of_two_with_docker_down_is_a_warning_and_both_an_error(client: AsyncClient) -> None:
    down = "Docker is not available on this runner"
    await _heartbeat(client, "m1", down)
    await _heartbeat(client, "m2")
    (problem,) = (await client.get(PROBLEMS)).json()
    assert (problem["case"], problem["severity"], problem["machine_id"]) == ("runner_problem", "warning", "m1")

    await _heartbeat(client, "m2", down)

    assert await _problems(client) == [("runner_problem", "error"), ("runner_problem", "error")]


async def test_several_problems_list_the_most_severe_first_and_each_is_in_the_inbox(
    app: FastAPI, client: AsyncClient
) -> None:
    assert (await client.post("/api/v1/projects/fact/pause")).status_code == HTTPStatus.OK
    async with app.state.sessions() as session:
        await pool_pauses.set_pause(session, POOL, None, "Holding nightly runs", "person sam", only_later=False)
    await _keep(app)

    problems = (await client.get(PROBLEMS)).json()

    assert [(p["case"], p["severity"]) for p in problems] == [
        ("no_runner", "error"),
        ("project_paused", "info"),
        ("pool_paused", "info"),
    ]
    assert problems[2]["title"] == 'Runner pool `docker` paused by sam: "Holding nightly runs"'
    assert all(p["notification_id"] is not None for p in problems)
    assert await _inbox(client) == ["no_runner", "pool_paused", "project_paused"]


async def test_the_paused_banner_is_case_8_and_resuming_resolves_its_inbox_item(client: AsyncClient) -> None:
    await _heartbeat(client, "m1")
    assert (await client.post("/api/v1/projects/fact/pause")).status_code == HTTPStatus.OK

    (problem,) = (await client.get(PROBLEMS)).json()
    assert (problem["case"], problem["severity"]) == ("project_paused", "info")
    assert problem["title"] == "Paused. No new tasks start in fact; runs in progress continue."
    assert await _inbox(client) == ["project_paused"]

    assert (await client.post("/api/v1/projects/fact/resume")).status_code == HTTPStatus.OK

    assert (await _problems(client), await _inbox(client)) == ([], [])


async def test_a_project_runners_machine_refusal_is_the_projects_and_not_the_factorys(
    app: FastAPI, client: AsyncClient
) -> None:
    async with app.state.sessions() as session:
        token = (await pool_tokens.create(session, POOL, "studio-mac")).token
    runner = {"Authorization": f"Bearer {token}", "X-Fact-Machine-Id": "studio-mac"}
    key = "machine_refused:runner:studio-mac:docker"
    body = {"title": "Runner `studio-mac` (pool `fact/docker`): Docker", "dedupe_key": key, "refusal": DOCKER}
    await _heartbeat(client, "m1")

    response = await client.post("/api/v1/runner/notifications", json=body, headers=runner)

    assert response.status_code == HTTPStatus.NO_CONTENT
    (item,) = (await client.get("/api/v1/notifications")).json()["items"]
    assert (item["notification_type"], item["dedupe_key"]) == (
        "runner_problem",
        "machine_refused:fact:studio-mac:docker",
    )
    assert item["project_id"] is not None  # in the project's Inbox: Home's Factory section lists those of no project
    (problem,) = (await client.get(PROBLEMS)).json()
    assert (problem["case"], problem["severity"]) == ("runner_problem", "warning")  # m1 carries on
    assert problem["title"].startswith("Runner `studio-mac`: Docker is not running.")

    resolve = "/api/v1/runner/notifications/resolve"
    assert (await client.post(resolve, json={"dedupe_key": key}, headers=runner)).status_code == HTTPStatus.NO_CONTENT

    assert (await _problems(client), await _inbox(client)) == ([], [])

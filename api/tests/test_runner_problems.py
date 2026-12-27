"""A project's `runner_problem` cases (`fact.api.project_problem_runners`): how severe each is, and its worker's refusal."""

from http import HTTPStatus

import pytest
from fact.api.auth import pool_tokens
from fact.api.project_problem_model import ProblemState
from fact.api.project_problem_runners import runner_problems
from fact.core.capacity import RunnerSeen
from fact.core.model_columns import utcnow
from fact.core.models import Notification
from fact.core.scheduler import PoolLoad
from fastapi import FastAPI
from httpx import AsyncClient
from problems_env import POOL, PROBLEMS, heartbeat, problems, stored

DOCKER = {"class": "machine", "machine_id": "studio-mac", "pool": POOL}


async def test_one_runner_of_two_with_docker_down_is_a_warning_and_both_an_error(
    app: FastAPI, client: AsyncClient
) -> None:
    down = "Docker is not available on this runner"
    await heartbeat(client, "m1", down)
    await heartbeat(client, "m2")
    (problem,) = (await client.get(PROBLEMS)).json()
    assert (problem["case"], problem["severity"], problem["machine_id"]) == ("runner_problem", "warning", "m1")
    assert await stored(app) == [("runner_problem", "warning")]

    await heartbeat(client, "m2", down)

    assert await problems(client) == [("runner_problem", "error"), ("runner_problem", "error")]
    assert await stored(app) == [("runner_problem", "error"), ("runner_problem", "error")]


def test_a_runners_problem_is_an_error_while_no_runner_of_its_own_pool_works() -> None:
    down = RunnerSeen(machine_id="m1", slots=1, free=0, last_seen=utcnow(), hold="Docker is down")
    works = RunnerSeen(machine_id="m2", slots=1, free=1, last_seen=utcnow())

    def pool(name: str, *runners: RunnerSeen) -> PoolLoad:
        return PoolLoad(
            pool=f"fact/{name}", project="fact", pool_type="runner", max_concurrent_runs=1, runners=list(runners)
        )

    (alone,) = runner_problems(ProblemState("fact", pools=[pool("local", works), pool("docker", down)]))
    (beside,) = runner_problems(ProblemState("fact", pools=[pool("local"), pool("docker", down, works)]))

    assert (alone.severity, alone.pool) == ("error", "fact/docker")
    assert (beside.severity, beside.pool) == ("warning", "fact/docker")


def test_a_gone_machine_refused_for_no_named_pool_is_an_error_only_while_no_pool_of_the_project_works() -> None:
    works = RunnerSeen(machine_id="m2", slots=1, free=1, last_seen=utcnow())
    refusal = {"class": "machine", "machine_id": "m1", "pool": None}
    refused = Notification(dedupe_key="machine_refused:fact:m1:docker", title="Docker", body="", refusal=refusal)

    def severity(*runners: RunnerSeen) -> str:
        pools = [
            PoolLoad(pool="fact/a", project="fact", pool_type="github", max_concurrent_runs=1),
            PoolLoad(pool=POOL, project="fact", pool_type="runner", max_concurrent_runs=1, runners=list(runners)),
        ]
        (problem,) = runner_problems(ProblemState("fact", pools=pools, notifications=[refused]))
        return problem.severity

    assert (severity(), severity(works)) == ("error", "warning")


@pytest.mark.parametrize(
    ("named", "held", "others", "expected"),
    [
        ("fact/docker", True, True, ("warning", "fact/docker")),
        ("fact/docker", False, True, ("warning", "fact/docker")),  # its heartbeat does not say it yet
        (None, True, True, ("warning", "fact/docker")),
        ("fact/docker", True, False, ("error", "fact/docker")),
        (None, False, True, ("error", "fact/local")),  # nothing says which: every pool of the machine
    ],
)
def test_a_refused_machine_still_works_in_the_pools_its_refusal_does_not_name_and_it_does_not_hold(
    *, named: str | None, held: bool, others: bool, expected: tuple[str, str]
) -> None:
    def runner(machine: str, hold: str | None = None) -> RunnerSeen:
        return RunnerSeen(machine_id=machine, slots=1, free=1, last_seen=utcnow(), hold=hold)

    def pool(name: str, *runners: RunnerSeen) -> PoolLoad:
        return PoolLoad(pool=name, project="fact", pool_type="runner", max_concurrent_runs=1, runners=list(runners))

    refusal = {"class": "machine", "machine_id": "m1", "pool": named}
    refused = Notification(dedupe_key="machine_refused:fact:m1:docker", title="Docker", body="", refusal=refusal)
    docker = [runner("m1", "Docker is down" if held else None), *([runner("m2")] if others else [])]
    pools = [pool("fact/docker", *docker), pool("fact/local", runner("m1"))]

    (problem,) = runner_problems(ProblemState("fact", pools=pools, notifications=[refused]))

    assert (problem.severity, problem.pool) == expected


async def test_a_project_runners_machine_refusal_is_the_projects_and_not_the_factorys(
    app: FastAPI, client: AsyncClient
) -> None:
    async with app.state.sessions() as session:
        token = (await pool_tokens.create(session, POOL, "studio-mac")).token
    runner = {"Authorization": f"Bearer {token}", "X-Fact-Machine-Id": "studio-mac"}
    key = "machine_refused:runner:studio-mac:docker"
    body = {"title": "Runner `studio-mac` (pool `fact/docker`): Docker", "dedupe_key": key, "refusal": DOCKER}
    await heartbeat(client, "m1")

    response = await client.post("/api/v1/runner/notifications", json=body, headers=runner)

    assert response.status_code == HTTPStatus.NO_CONTENT
    assert (await client.get("/api/v1/notifications")).json()["items"] == []  # not in Home's Factory section
    (problem,) = (await client.get(PROBLEMS)).json()
    assert (problem["case"], problem["severity"]) == ("runner_problem", "warning")  # m1 carries on
    assert problem["dedupe_key"] == "machine_refused:fact:studio-mac:docker"
    assert await stored(app) == [("runner_problem", "warning")]
    assert problem["title"].startswith("Runner `studio-mac`: Docker is not running.")

    resolve = "/api/v1/runner/notifications/resolve"
    assert (await client.post(resolve, json={"dedupe_key": key}, headers=runner)).status_code == HTTPStatus.NO_CONTENT

    assert (await problems(client), await stored(app)) == ([], [])

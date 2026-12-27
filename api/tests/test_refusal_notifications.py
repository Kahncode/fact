"""
A refused version's notification carries its typed `refusal`.

A factory problem has no project and comes back when sent again after it was resolved; a runner names no project only
for its own machine, a problem of its pool's project. It resolves its projects' refusals, and nothing else.
"""

from http import HTTPStatus

from fact.core.models import Notification
from fastapi import FastAPI
from httpx import AsyncClient
from runner_github_env import runner_headers
from sqlalchemy import select

POOL, RESOLVE = "fact/docker", "/api/v1/runner/refusals/resolve"
MACHINE = {
    "class": "machine",
    "machine_id": "pc",
    "pool": "fact/docker",
    "home_sha": None,
    "sandbox": None,
    "file": None,
    "line": None,
    "project": None,
}
PROJECT = {**MACHINE, "class": "project", "machine_id": None, "home_sha": "a" * 40}
PROJECT |= {"file": ".fact/project.yaml", "line": 3}


async def test_a_refusal_is_listed_with_its_class_and_every_other_notification_with_none(client: AsyncClient) -> None:
    refusal = {**PROJECT, "class": "factory", "project": "fact"}  # a project's own is in its banner alone
    refused = {
        "notification_type": "error",
        "title": "refused",
        "dedupe_key": "factory_refused:harness:codex",
    }
    assert (
        await client.post("/api/v1/notifications", json={**refused, "refusal": refusal})
    ).status_code == HTTPStatus.CREATED
    other = {"notification_type": "error", "title": "something else", "dedupe_key": "other"}
    assert (await client.post("/api/v1/notifications", json=other)).status_code == HTTPStatus.CREATED

    listed = (await client.get("/api/v1/notifications")).json()["items"]

    assert {n["dedupe_key"]: n["refusal"] for n in listed} == {"factory_refused:harness:codex": refusal, "other": None}


async def test_a_factory_problem_sent_again_after_it_was_resolved_is_back_in_the_inbox(
    app: FastAPI, client: AsyncClient
) -> None:
    key = "factory_refused:fact_version:~9.0"
    refusal = {**MACHINE, "class": "factory", "project": "fact"}
    body = {"notification_type": "error", "title": "fact needs `~9.0`", "dedupe_key": key, "refusal": refusal}
    first = (await client.post("/api/v1/notifications", json=body)).json()
    assert first["project_id"] is None
    resolved = await client.post(RESOLVE, json={"dedupe_key": key}, headers=await runner_headers(app, POOL))
    assert resolved.status_code == HTTPStatus.NO_CONTENT

    again = await client.post("/api/v1/notifications", json={**body, "body": "it failed again"})

    assert (again.status_code, again.json()["id"], again.json()["resolved_at"]) == (HTTPStatus.OK, first["id"], None)
    assert again.json()["body"] == "it failed again"


async def test_a_factory_problem_is_in_no_projects_inbox(client: AsyncClient) -> None:
    body = {
        "notification_type": "error",
        "title": "A shared home",
        "dedupe_key": "factory_refused:shared_home:acme/home",
        "refusal": {**MACHINE, "class": "factory", "project": "fact"},
    }
    await client.post("/api/v1/notifications", json=body)

    every = (await client.get("/api/v1/notifications")).json()["items"]
    projects = (await client.get("/api/v1/notifications", params={"project": "fact"})).json()["items"]

    assert ([n["dedupe_key"] for n in every], projects) == (["factory_refused:shared_home:acme/home"], [])


async def test_a_runner_refuses_and_resolves_with_no_project_only_its_own_machine(
    app: FastAPI, client: AsyncClient
) -> None:
    own = await runner_headers(app, POOL, "pc")
    url = "/api/v1/runner/notifications"
    mine = {"title": "Runner `pc`: Docker", "dedupe_key": "machine_refused:runner:pc:docker", "refusal": MACHINE}

    assert (await client.post(url, json=mine, headers=own)).status_code == HTTPStatus.NO_CONTENT
    for forbidden in (
        {**mine, "dedupe_key": "machine_refused:runner:other:docker"},  # another machine's
        {**mine, "dedupe_key": "factory_refused:pool:gpu"},  # not its machine's to say
        {**mine, "refusal": {**MACHINE, "machine_id": "other"}},
    ):
        assert (await client.post(url, json=forbidden, headers=own)).status_code == HTTPStatus.FORBIDDEN
    resolve = f"{url}/resolve"
    other = {"dedupe_key": "machine_refused:runner:other:docker"}
    assert (await client.post(resolve, json=other, headers=own)).status_code == HTTPStatus.FORBIDDEN
    assert (
        await client.post(resolve, json={"dedupe_key": mine["dedupe_key"]}, headers=own)
    ).status_code == HTTPStatus.NO_CONTENT

    fact = (await client.get("/api/v1/projects/fact")).json()
    async with app.state.sessions() as session:
        refusals = Notification.dedupe_key.startswith("machine_refused:")
        stored = (await session.scalars(select(Notification).where(refusals))).one()
    assert (stored.dedupe_key, stored.project_id, stored.refusal) == (
        "machine_refused:fact:pc:docker",
        fact["id"],
        MACHINE,
    )
    assert stored.resolved_at is not None


async def test_a_runner_resolves_its_projects_refusals_and_only_refusals(app: FastAPI, client: AsyncClient) -> None:
    async def notify(notification_type: str, key: str, project: str | None = "fact") -> None:
        body = {"notification_type": notification_type, "project": project, "title": key, "dedupe_key": key}
        assert (await client.post("/api/v1/notifications", json=body)).status_code == HTTPStatus.CREATED

    await notify("error", "version_refused:fact:a:")
    await notify("error", "version_refused:fact:0123:", None)  # an older worker sent it without its project
    await notify("error", "version_refused:fact-two:b:")  # another project sharing the prefix
    await notify("gate_waiting", "gate:g-1")
    await notify("gate_waiting", "version_refused:fact:gate")  # not an `error`, whatever its key
    own = await runner_headers(app, POOL)

    assert (await client.post(RESOLVE, headers=own, json={"project": "fact"})).status_code == HTTPStatus.NO_CONTENT
    assert (
        await client.post(RESOLVE, headers=own, json={"dedupe_key": "gate:g-1"})
    ).status_code == HTTPStatus.BAD_REQUEST
    for neither_or_both in ({}, {"project": "fact", "dedupe_key": "version_refused:fact:a:"}):
        assert (
            await client.post(RESOLVE, json=neither_or_both, headers=own)
        ).status_code == HTTPStatus.UNPROCESSABLE_ENTITY

    inbox = (await client.get("/api/v1/notifications")).json()["items"]
    assert {n["dedupe_key"] for n in inbox} == {"version_refused:fact-two:b:", "gate:g-1", "version_refused:fact:gate"}

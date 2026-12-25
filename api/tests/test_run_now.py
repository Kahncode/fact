"""Run now's one rule (`fact.api.run_now_rule`): what `POST /runs` refuses, in the words each task's answer carries."""

# ruff: noqa: F811 - fixtures imported from run_start_env by name

from http import HTTPStatus
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from mirror_github import MirrorGitHub
from run_start_env import Connection, FailingClient, app, settings, start  # noqa: F401 - fixtures
from task_repo import PROJECT

TASK = "gh:acme/app#8"
TASK_URL = f"/api/v1/projects/{PROJECT}/tasks/{TASK.replace('#', '%23')}"


@pytest.mark.parametrize(
    ("labels", "body", "words"),
    [
        (("fact:ready", "fact:needs-human"), "", "needs you"),
        (("fact:idea",), "", "is an idea"),
        (("fact:planned",), "", "is not marked ready"),
        (("fact:ready",), "Depends on #6", "waits on gh:acme/app#6"),
    ],
    ids=["held", "idea", "planned", "blocked"],
)
async def test_run_now_is_refused_with_the_words_the_task_carries(  # noqa: PLR0913, PLR0917 - fixtures and the case
    app: FastAPI, client: AsyncClient, acme_github: MirrorGitHub, labels: tuple[str, ...], body: str, words: str
) -> None:
    app.state.temporal = Connection(FailingClient())  # type: ignore[arg-type]
    acme_github.add(8, *labels, body=body)

    response = await start(client, task_key=TASK)

    assert response.status_code == HTTPStatus.CONFLICT, response.text
    detail = response.json()["detail"]
    said = detail if isinstance(detail, str) else detail["message"]
    assert words in said
    assert acme_github.issues[8].labels == list(labels)  # a hold stays: its card answers it
    assert (await client.get("/api/v1/runs")).json() == []
    assert (await client.get(TASK_URL)).json()["run_now_refusal"] == said  # read from GitHub, then mirrored
    listed = (await client.get(f"/api/v1/projects/{PROJECT}/tasks")).json()["tasks"]
    assert [t["run_now_refusal"] for t in listed if t["key"] == TASK] == [said]


async def test_an_idea_and_a_held_task_still_start_their_planning(
    app: FastAPI, client: AsyncClient, acme_github: MirrorGitHub, checkout: Path
) -> None:
    config = checkout / ".fact" / "project.yaml"
    config.write_text(config.read_text(encoding="utf-8") + "workflows:\n  plan: plan\n", encoding="utf-8")
    app.state.temporal = Connection(fake := FailingClient())  # type: ignore[arg-type]
    acme_github.add(8, "fact:idea", "fact:needs-human")

    planned = await client.post(f"{TASK_URL}/plan", json={"message": "plan it"})

    assert planned.status_code == HTTPStatus.CREATED, planned.text
    assert len(fake.ids) == 1
    assert "fact:needs-human" in acme_github.issues[8].labels


async def test_a_task_that_may_start_carries_no_refusal(
    app: FastAPI, client: AsyncClient, acme_github: MirrorGitHub
) -> None:
    app.state.temporal = Connection(FailingClient())  # type: ignore[arg-type]
    acme_github.add(8, "fact:ready")

    assert (await client.get(TASK_URL)).json()["run_now_refusal"] is None
    assert (await start(client, task_key=TASK)).status_code == HTTPStatus.CREATED
    assert "already has an active run" in (await client.get(TASK_URL)).json()["run_now_refusal"]

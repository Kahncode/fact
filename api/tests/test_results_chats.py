"""
A chat on results (`fact.api.routers.results_chats`): how it starts, what it opens with, and how it ends.

The world is planning's (`planning_env`): `acme`, whose experiment `always` has one variant, `on`, and a fake Temporal.
"""

# ruff: noqa: F811 - the tests take the fixtures imported from results_chat_env by name

from http import HTTPStatus
from typing import Any

import pytest
from fact.api import results_chats
from fact.api.planning_sessions import chat_change_set_ended
from fact.core.conversation_models import TaskMessage
from fact.core.enums import ChangeSetState
from fact.core.model_columns import utcnow
from fact.core.models import Run
from fact.core.run_output_keys import CHANGE_SET_KEY
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import planning_branch
from fastapi import FastAPI
from httpx import AsyncClient
from planning_env import (
    FakeGitHub,
    FakeTemporal,
    add_output,
    discard,
    plan,
    task_row,
)
from results_chat_env import (  # noqa: F401 - fixtures
    CHAT,
    EXPERIMENT,
    MESSAGE,
    SESSIONS,
    add_comparison,
    app,
    as_role,
    github,
    open_chat,
    read_chat,
    say,
    settings,
    temporal,
)
from run_start_env import finish
from sqlalchemy.ext.asyncio import AsyncSession
from task_repo import PROJECT

PR = {"repo": "acme/home", "number": 12, "url": "https://github.test/acme/home/pull/12", "head_sha": "abc"}


async def test_a_subject_has_one_open_chat_which_knows_it_and_is_listed_as_improve(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    del app
    subject = {"subject": "experiment", "name": EXPERIMENT}
    empty = (await client.get(CHAT, params=subject)).json()
    assert (empty["key"], empty["state"], empty["title"], temporal.started) == (None, "none", EXPERIMENT, [])

    chat = await open_chat(client, "experiment", EXPERIMENT)

    workflow_type, spec = temporal.started[-1]
    assert (workflow_type, spec.built_in) == ("chat", False)
    assert spec.resume_message is not None
    assert spec.resume_message.text == MESSAGE
    assert f"# Experiment `{EXPERIMENT}`" in spec.opening_context
    assert "- `ship`:" in spec.opening_context
    assert [repo.full_name for repo in spec.repos] == ["acme/home"]  # its home alone
    again = (await client.get(CHAT, params=subject)).json()
    assert (again["key"], again["run_id"], again["state"], again["offer"]) == (
        chat["key"],
        chat["run_id"],
        "running",
        None,
    )
    assert (await say(client, "experiment", EXPERIMENT)).status_code == HTTPStatus.CONFLICT  # its session takes it
    listed = {c["key"]: c["workflow"] for c in (await client.get(f"/api/v1/projects/{PROJECT}/chats")).json()}
    assert listed == {chat["key"]: "improve"}


@pytest.mark.parametrize(
    ("setups", "reference", "title"),
    [
        ([("default", "local"), ("on", "local")], 0, "on against default"),
        (
            [(variant, "local") for variant in ("sonnet", "haiku", "opus", "fable")],
            1,
            "sonnet, opus and fable against haiku",
        ),
        ([("default", "studio"), ("default", "cloud")], 0, "default on cloud against default on studio"),
    ],
    ids=["the default", "no default", "pools alone"],
)
async def test_a_chat_on_a_comparison_is_titled_by_its_setups_against_the_reference(
    app: FastAPI, client: AsyncClient, setups: list[tuple[str, str]], reference: int, title: str
) -> None:
    name = await add_comparison(app, setups, reference)

    read = await client.get(CHAT, params={"subject": "comparison", "name": name})

    assert read.json()["title"] == title


async def test_two_first_messages_at_once_open_one_chat(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    create = results_chats.create_internal_task

    async def beaten(session: AsyncSession, project: str, name: str, **fields: Any) -> MirroredTask:  # noqa: ANN401
        monkeypatch.setattr(results_chats, "create_internal_task", create)
        async with app.state.sessions() as other:  # the other start commits the same task just before
            await create(other, project, name, **fields)
        return await create(session, project, name, **fields)

    monkeypatch.setattr(results_chats, "create_internal_task", beaten)

    chat = await open_chat(client, "experiment", EXPERIMENT)

    assert chat["key"].endswith(f"results-experiment.{EXPERIMENT}.1")


async def test_a_chat_ends_with_its_pr_and_the_next_one_is_new(
    app: FastAPI, client: AsyncClient, github: FakeGitHub
) -> None:
    del github
    chat = await open_chat(client, "experiment", EXPERIMENT)
    await finish(client, chat["run_id"])
    await add_output(app, chat["run_id"], CHANGE_SET_KEY, {"prs": [PR]})
    async with app.state.sessions() as session, session.begin():
        await chat_change_set_ended(session, chat["run_id"], ChangeSetState.MERGED)

    assert (await task_row(app, chat["key"]))[:2] == ("closed", "completed")
    ended = await read_chat(client, chat["key"])
    assert (ended["state"], ended["pr"]["number"]) == ("ended", PR["number"])
    following = await open_chat(client, "experiment", EXPERIMENT)
    assert (chat["key"][-2:], following["key"][-2:]) == (".1", ".2")  # a work branch of its own


async def test_discard_ends_a_chat_without_its_draft(app: FastAPI, client: AsyncClient, github: FakeGitHub) -> None:
    chat = await open_chat(client, "experiment", EXPERIMENT)

    discarded = await discard(client, chat["key"])

    assert discarded.status_code == HTTPStatus.OK, discarded.text
    assert (await task_row(app, chat["key"]))[:2] == ("closed", "dropped")
    assert f"/repos/acme/home/git/refs/heads/{planning_branch(chat['key'])}" in github.deleted


async def test_a_chat_on_nothing_the_project_has_is_not_found(app: FastAPI, client: AsyncClient) -> None:
    del app
    for subject, name in (("comparison", "7"), ("experiment", "gone"), ("benchmark", "bench-7")):
        assert (await say(client, subject, name)).status_code == HTTPStatus.NOT_FOUND


async def test_an_old_results_chat_still_opens_and_goes_on_in_the_projects_chat(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    chat = await open_chat(client, "experiment", EXPERIMENT)
    async with app.state.sessions() as session, session.begin():  # as fact ran it before, on a workflow of its own
        old = await session.get_one(Run, chat["run_id"])
        old.workflow_type, old.built_in = "results", True
        old_said = TaskMessage(project_id=old.project_id, task_key=chat["key"], run_id=old.id, key="m1", questions=[])
        old_said.author_type, old_said.author, old_said.source = "agent", "chat", "session"
        old_said.body, old_said.answers, old_said.at = "The variant won.", [], utcnow()
        session.add(old_said)

    await finish(client, chat["run_id"], "stopped")

    read = await read_chat(client, chat["key"])
    listed = (await client.get(f"/api/v1/projects/{PROJECT}/chats")).json()

    assert (read["run_id"], read["state"]) == (chat["run_id"], "draft")
    assert [(each["key"], each["workflow"]) for each in listed] == [(chat["key"], "improve")]
    assert (await plan(client, chat["key"], "Go on")).status_code == HTTPStatus.CREATED
    workflow_type, spec = temporal.started[-1]
    assert workflow_type == "chat"
    assert "The variant won." in spec.opening_context


async def test_a_member_opens_a_chat_for_a_new_experiment_and_a_new_scorer_and_a_viewer_does_not(
    app: FastAPI, temporal: FakeTemporal
) -> None:
    async with await as_role(app, "member") as member, await as_role(app, "viewer") as viewer:
        for message in ("Help me add an experiment.", "Help me add a scorer."):
            asked = {"message": message}
            assert (await viewer.post(SESSIONS, json=asked)).status_code == HTTPStatus.FORBIDDEN
            assert (await member.post(SESSIONS, json=asked)).status_code == HTTPStatus.CREATED
            assert temporal.started[-1][0] == "chat"
        on_results = {"message": "Look", "results": {"subject": "experiment", "name": EXPERIMENT}}
        assert (await viewer.post(SESSIONS, json=on_results)).status_code == HTTPStatus.FORBIDDEN

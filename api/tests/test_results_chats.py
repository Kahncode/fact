"""
A chat on results (`fact.api.routers.results_chats`), and its endings that change `.fact/` (`results_endings`).

The world is planning's (`planning_env`): `acme`, whose experiment `always` has one variant, `on`, and a fake Temporal.
"""

from collections.abc import AsyncIterator, Iterator
from http import HTTPStatus
from pathlib import Path
from typing import Any

import pytest
from fact.api import results_chats
from fact.api.planning_sessions import chat_change_set_ended
from fact.core.comparisons import Comparison
from fact.core.enums import ChangeSetState
from fact.core.gates import ALREADY_CHANGES, SessionAction, SessionActionType
from fact.core.models import Project
from fact.core.run_output_keys import CHANGE_SET_KEY
from fact.core.settings import Settings, reset_settings
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI
from httpx import AsyncClient
from planning_env import FakeGitHub, FakeTemporal, add_output, fake_github, planner_settings, planning_app, task_row
from results_chat_env import CHAT, MESSAGE, as_member, open_chat, propose, read_chat, say, take
from run_start_env import finish
from scheduler_env import connect_runner
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from task_repo import PROJECT
from temporalio.client import WorkflowUpdateFailedError, WorkflowUpdateRPCTimeoutOrCancelledError
from temporalio.exceptions import ApplicationError

NAME = "always"
PR = {"repo": "acme/home", "number": 12, "url": "https://github.test/acme/home/pull/12", "head_sha": "abc"}


@pytest.fixture
def settings(tmp_path: Path, checkout: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    yield planner_settings(tmp_path, checkout, monkeypatch)
    reset_settings()


@pytest.fixture
def temporal() -> FakeTemporal:
    return FakeTemporal()


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> FakeGitHub:
    return fake_github(monkeypatch)


@pytest.fixture
async def app(settings: Settings, temporal: FakeTemporal) -> AsyncIterator[FastAPI]:
    async with planning_app(settings, temporal) as application:
        await connect_runner(application.state, f"{PROJECT}/local")
        yield application


def refusal(why: str) -> WorkflowUpdateFailedError:
    return WorkflowUpdateFailedError(ApplicationError(why))


def answer_updates(monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    """Have each update of a session fail with `error`."""

    async def fail(*_: object, **_named: object) -> None:
        raise error

    monkeypatch.setattr(FakeTemporal.Handle, "execute_update", fail)


async def test_a_subject_has_one_open_chat_which_knows_it_and_is_listed_as_improve(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    del app
    subject = {"subject": "experiment", "name": NAME}
    empty = (await client.get(CHAT, params=subject)).json()
    assert (empty["key"], empty["state"], empty["title"], temporal.started) == (None, "none", NAME, [])

    chat = await open_chat(client, "experiment", NAME)

    workflow_type, spec = temporal.started[-1]
    assert (workflow_type, spec.built_in, spec.changes_files) == ("results", True, False)
    assert spec.resume_message is not None
    assert spec.resume_message.text == MESSAGE
    assert f"# Experiment `{NAME}`" in spec.opening_context
    assert "- `ship`:" in spec.opening_context
    assert [repo.full_name for repo in spec.repos] == ["acme/home"]  # its home alone
    again = (await client.get(CHAT, params=subject)).json()
    assert (again["key"], again["run_id"], again["state"], again["offer"]) == (
        chat["key"],
        chat["run_id"],
        "running",
        None,
    )
    assert (await say(client, "experiment", NAME)).status_code == HTTPStatus.CONFLICT  # its session takes it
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
    async with app.state.sessions() as session, session.begin():
        project = await session.scalar(select(Project).where(Project.name == PROJECT))
        assert project is not None
        row = Comparison(
            project_id=project.id,
            experiment="",
            variants=[variant for variant, _ in setups],
            pools=[f"{PROJECT}/{pool}" for _, pool in setups],
            reference=reference,
            runs_each=1,
            config_version="cfg-1",
            fact_version="1",
        )
        session.add(row)
        await session.flush()
        name = str(row.id)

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

    chat = await open_chat(client, "experiment", NAME)

    assert chat["key"].endswith(f"results-experiment.{NAME}.1")


async def test_an_ending_that_changes_files_goes_on_in_the_same_chat_which_is_then_its_admins(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    async with await as_member(app) as ada:
        chat = await open_chat(ada, "experiment", NAME)  # who writes in the project chats
        await propose(app, chat["run_id"], "ship")
        offer = (await read_chat(ada, chat["key"]))["offer"]
        assert (offer["label"], offer["changes"], offer["runs"], offer["refused"]) == ("Ship", True, None, None)
        messages = f"/api/v1/runs/{chat['run_id']}/session/messages"

        refused = await take(ada, chat["run_id"], "change", "ship")

        assert refused.status_code == HTTPStatus.FORBIDDEN  # also through a chat they opened
        assert temporal.updates == []
        assert (await ada.post(messages, json={"text": "Why?"})).status_code == HTTPStatus.OK

        taken = await take(client, chat["run_id"], "change", "ship")

        assert taken.status_code == HTTPStatus.OK, taken.text
        action = temporal.updates[-1][1]
        assert isinstance(action, SessionAction)
        assert (action.action, action.label) == (SessionActionType.CHANGE, "Ship")
        assert "keep its variant `on`" in action.text
        read = await read_chat(client, chat["key"])
        assert (read["taken"]["name"], read["taken"]["variants"], read["offer"]) == ("ship", ["on"], None)
        # it changes `.fact/` now: a member neither writes in it, resumes it nor discards it
        assert (await ada.post(messages, json={"text": "Wait"})).status_code == HTTPStatus.FORBIDDEN
        await finish(client, chat["run_id"], "stopped")
        assert (await say(ada, "experiment", NAME)).status_code == HTTPStatus.FORBIDDEN
        discarded = await ada.post(f"{CHAT}/discard", params={"key": chat["key"]})
        assert discarded.status_code == HTTPStatus.FORBIDDEN
        assert (await say(client, "experiment", NAME, "Go on")).status_code == HTTPStatus.CREATED
        assert temporal.started[-1][1].changes_files


async def test_a_session_that_refuses_an_ending_leaves_the_chat_a_discussion(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, monkeypatch: pytest.MonkeyPatch
) -> None:
    chat = await open_chat(client, "experiment", NAME)
    await propose(app, chat["run_id"], "drop")

    answer_updates(monkeypatch, refusal("the step is thinking: wait for it to finish"))
    assert (await take(client, chat["run_id"], "change", "drop")).status_code == HTTPStatus.CONFLICT

    read = await read_chat(client, chat["key"])
    assert (read["taken"], read["offer"]["name"], temporal.updates) == (None, "drop", [])


async def test_an_ending_the_session_did_not_answer_in_time_stays_the_admins_and_is_taken_again(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with await as_member(app) as ada:
        chat = await open_chat(ada, "experiment", NAME)
        await propose(app, chat["run_id"], "ship")
        messages = f"/api/v1/runs/{chat['run_id']}/session/messages"

        answer_updates(monkeypatch, WorkflowUpdateRPCTimeoutOrCancelledError())
        late = await take(client, chat["run_id"], "change", "ship")

        assert late.status_code == HTTPStatus.SERVICE_UNAVAILABLE
        read = await read_chat(client, chat["key"])  # the session may have it: only an admin goes on
        assert (read["taken"]["unconfirmed"], read["offer"]["name"]) == (True, "ship")
        assert (await ada.post(messages, json={"text": "Wait"})).status_code == HTTPStatus.FORBIDDEN

    answer_updates(monkeypatch, refusal("the step is thinking: wait for it to finish"))  # it took it and works
    assert (await take(client, chat["run_id"], "change", "ship")).status_code == HTTPStatus.CONFLICT
    assert (await read_chat(client, chat["key"]))["taken"]["unconfirmed"]

    answer_updates(monkeypatch, refusal(ALREADY_CHANGES))
    assert (await take(client, chat["run_id"], "change", "ship")).status_code == HTTPStatus.OK
    read = await read_chat(client, chat["key"])
    assert (read["taken"]["name"], read["taken"]["unconfirmed"], read["offer"]) == ("ship", False, None)


async def test_an_ending_is_refused_while_an_ai_edit_goes_or_when_the_agent_proposes_another(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    chat = await open_chat(client, "experiment", NAME)
    await propose(app, chat["run_id"], "ship", variants=["on"])
    assert (await take(client, chat["run_id"], "change", "drop")).status_code == HTTPStatus.CONFLICT
    edit = await client.post(f"/api/v1/projects/{PROJECT}/edit", json={"message": "Move the range"})
    assert edit.status_code == HTTPStatus.CREATED, edit.text

    offer = (await read_chat(client, chat["key"]))["offer"]

    assert "has an AI edit going" in offer["refused"]
    assert (await take(client, chat["run_id"], "change", "ship")).status_code == HTTPStatus.CONFLICT
    assert temporal.updates == []


async def test_a_chat_ends_with_its_pr_and_the_next_one_is_new(
    app: FastAPI, client: AsyncClient, github: FakeGitHub
) -> None:
    del github
    chat = await open_chat(client, "experiment", NAME)
    await finish(client, chat["run_id"])
    await add_output(app, chat["run_id"], CHANGE_SET_KEY, {"prs": [PR]})
    async with app.state.sessions() as session, session.begin():
        await chat_change_set_ended(session, chat["run_id"], ChangeSetState.MERGED)

    assert (await task_row(app, chat["key"]))[:2] == ("closed", "completed")
    ended = await read_chat(client, chat["key"])
    assert (ended["state"], ended["pr"]["number"]) == ("ended", PR["number"])
    following = await open_chat(client, "experiment", NAME)
    assert (chat["key"][-2:], following["key"][-2:]) == (".1", ".2")  # a work branch of its own


async def test_discard_ends_a_chat_without_its_draft(app: FastAPI, client: AsyncClient, github: FakeGitHub) -> None:
    chat = await open_chat(client, "experiment", NAME)

    discarded = await client.post(f"{CHAT}/discard", params={"key": chat["key"]})

    assert discarded.status_code == HTTPStatus.OK, discarded.text
    assert (await task_row(app, chat["key"]))[:2] == ("closed", "dropped")
    assert github.deleted == [f"/repos/acme/home/git/refs/heads/fact/fact-{PROJECT}-results-experiment.{NAME}.1"]


async def test_a_chat_on_nothing_the_project_has_is_not_found(app: FastAPI, client: AsyncClient) -> None:
    del app
    for subject, name in (("comparison", "7"), ("experiment", "gone"), ("benchmark", "bench-7")):
        assert (await say(client, subject, name)).status_code == HTTPStatus.NOT_FOUND

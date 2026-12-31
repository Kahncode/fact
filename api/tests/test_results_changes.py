"""
A results chat's endings that change `.fact/` (`fact.api.routers.results_endings`): Ship, Try on live runs and Drop.

Each is a message the session takes in the same chat, whose commit opens the PR as any chat's does. The world is
`results_chat_env`'s.
"""

# ruff: noqa: F811 - the tests take the fixtures imported from results_chat_env by name

from http import HTTPStatus

import pytest
from fact.core.enums import ChangeSetState
from fact.core.gates import SessionAction, SessionActionType
from fact.core.models import RunOutputRow
from fact.core.run_output_keys import CHANGE_SET_KEY
from fastapi import FastAPI
from httpx import AsyncClient
from planning_env import FakeTemporal, task_row
from results_chat_env import (  # noqa: F401 - fixtures
    EXPERIMENT,
    add_comparison,
    app,
    as_role,
    open_chat,
    propose,
    read_chat,
    settings,
    take,
    temporal,
)
from run_start_env import finish
from temporalio.client import WorkflowUpdateFailedError
from temporalio.exceptions import ApplicationError

NEEDS = {"try_live": {"variants": ["on"], "percent": 10}}  # what an ending names besides itself
PR = {"repo": "acme/home", "number": 12, "url": "https://github.test/acme/home/pull/12", "head_sha": "abc"}


def refusal(why: str) -> WorkflowUpdateFailedError:
    return WorkflowUpdateFailedError(ApplicationError(why))


def answer_updates(monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    """Have each update of a session fail with `error`."""

    async def fail(*_: object, **_named: object) -> None:
        raise error

    monkeypatch.setattr(FakeTemporal.Handle, "execute_update", fail)


@pytest.mark.parametrize(
    "case",
    [("experiment", "ship", "Ship"), ("comparison", "try_live", "Try on live runs"), ("experiment", "drop", "Drop")],
    ids=["ship", "try live", "drop"],
)
async def test_a_member_takes_an_ending_that_changes_files_and_the_same_chat_opens_its_pr(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, case: tuple[str, str, str]
) -> None:
    subject, ending, label = case
    name = EXPERIMENT if subject == "experiment" else await add_comparison(app, [("default", "local"), ("on", "local")])
    async with await as_role(app, "member") as member, await as_role(app, "viewer") as viewer:
        chat = await open_chat(member, subject, name)
        await propose(app, chat["run_id"], ending, **NEEDS.get(ending, {}))
        offer = (await read_chat(member, chat["key"]))["offer"]
        assert (offer["label"], offer["changes"], offer["runs"], offer["refused"]) == (label, True, None, None)

        assert (await take(viewer, chat["run_id"], "change", ending)).status_code == HTTPStatus.FORBIDDEN
        assert temporal.updates == []
        taken = await take(member, chat["run_id"], "change", ending)

        assert taken.status_code == HTTPStatus.OK, taken.text
        assert taken.json()["run_id"] == chat["run_id"]  # the session going on, no run of its own
        action = temporal.updates[-1][1]
        assert isinstance(action, SessionAction)
        assert (action.action, action.label) == (SessionActionType.SEND, label)  # a message like any other
        assert EXPERIMENT in action.text
        read = await read_chat(member, chat["key"])
        assert (read["taken"]["name"], read["offer"]) == (ending, None)
        twice = await take(member, chat["run_id"], "change", ending)
        assert twice.status_code == HTTPStatus.CONFLICT
    # its commit opens a PR from its branch, as any chat's: the chat stays open with it, in review
    async with app.state.sessions() as session, session.begin():
        opened = RunOutputRow(run_id=chat["run_id"], key=CHANGE_SET_KEY, output_type=CHANGE_SET_KEY, data={"prs": [PR]})
        opened.state = ChangeSetState.OPEN
        session.add(opened)
    await finish(client, chat["run_id"])
    read = await read_chat(client, chat["key"])
    assert (read["pr"]["number"], read["taken"]["name"]) == (PR["number"], ending)
    assert (await task_row(app, chat["key"]))[0] == "open"


async def test_an_ending_taken_on_a_draft_goes_on_in_a_new_run_of_the_same_chat(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    chat = await open_chat(client, "experiment", EXPERIMENT)
    await propose(app, chat["run_id"], "ship")
    await finish(client, chat["run_id"], "stopped")

    taken = await take(client, chat["run_id"], "change", "ship")

    assert taken.status_code == HTTPStatus.OK, taken.text
    workflow_type, spec = temporal.started[-1]
    assert (workflow_type, spec.run_id, spec.task.key) == ("chat", taken.json()["run_id"], chat["key"])
    assert spec.resume_message is not None
    assert "keep its variant `on`" in spec.resume_message.text
    assert (await read_chat(client, chat["key"]))["taken"]["name"] == "ship"


async def test_a_session_that_refuses_an_ending_leaves_the_chat_a_discussion(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, monkeypatch: pytest.MonkeyPatch
) -> None:
    chat = await open_chat(client, "experiment", EXPERIMENT)
    await propose(app, chat["run_id"], "drop")

    answer_updates(monkeypatch, refusal("the step is thinking: wait for it to finish"))
    assert (await take(client, chat["run_id"], "change", "drop")).status_code == HTTPStatus.CONFLICT

    read = await read_chat(client, chat["key"])
    assert (read["taken"], read["offer"]["name"], temporal.updates) == (None, "drop", [])

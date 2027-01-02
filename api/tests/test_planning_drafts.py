"""Discard: it cancels the open planning run and waits for its end, deletes the work branch, and refuses (`planning_env`)."""

import asyncio
from collections.abc import AsyncIterator, Iterator
from http import HTTPStatus
from pathlib import Path

import pytest
from fact.api import planning_drafts
from fact.core.settings import Settings, reset_settings
from fastapi import FastAPI
from httpx import AsyncClient
from planning_env import (
    ISSUE,
    PROPOSAL,
    FakeGitHub,
    FakeTemporal,
    add_output,
    discard,
    fake_github,
    new_task,
    plan,
    planner_settings,
    planning_app,
    task_row,
)
from run_start_env import finish, start
from task_repo import NEXT, PROJECT

REFS = "/repos/acme/home/git/refs/heads/"
BRANCH = f"{REFS}fact/plan/fact-{PROJECT}-plan-1"  # the session's own work branch
SPEC_BRANCH = BRANCH.replace("fact/plan/", "fact/plan-spec/")  # what a commit that did not finish may have left


@pytest.fixture
def settings(tmp_path: Path, acme_home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    yield planner_settings(tmp_path, acme_home, monkeypatch)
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
        yield application


async def test_discard_cancels_the_open_run_deletes_the_work_branch_and_plan_starts_afresh(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, github: FakeGitHub
) -> None:
    draft = await new_task(client)
    run_id = draft["run"]["run_id"]
    await add_output(app, run_id, "proposal", PROPOSAL)
    github.missing.add("acme/app")  # pushed only where a checkpoint wrote: elsewhere the branch is not there

    discarded = await discard(client, draft["key"])

    assert discarded.status_code == HTTPStatus.OK, discarded.text
    assert discarded.json()["cancelled"] is True
    assert temporal.cancelled == [(draft["run"]["workflow_id"], "discarded")]
    assert github.deleted == [BRANCH, SPEC_BRANCH]
    assert (await task_row(app, draft["key"]))[:2] == ("closed", "dropped")
    await finish(client, run_id, "stopped")  # the cancelled run records its end
    again = await discard(client, draft["key"])
    assert again.status_code == HTTPStatus.CONFLICT  # discarded already
    afresh = await plan(client, draft["key"])  # Plan on it: no proposal, no session, no handoff
    assert afresh.status_code == HTTPStatus.CREATED, afresh.text
    spec = temporal.started[-1][1]
    assert (spec.proposal, spec.resumed_session, spec.handoff_run_id) == (None, None, None)


async def test_discard_is_refused_without_a_draft_and_while_the_work_branch_has_an_open_pr(
    app: FastAPI, client: AsyncClient, github: FakeGitHub
) -> None:
    assert (await discard(client, ISSUE)).status_code == HTTPStatus.CONFLICT  # no run at all
    committed = await new_task(client)
    await finish(client, committed["run"]["run_id"], "succeeded")
    assert (await discard(client, committed["key"])).status_code == HTTPStatus.CONFLICT  # it committed
    stopped = await new_task(client)
    await finish(client, stopped["run"]["run_id"], "stopped")
    github.open_prs = [{"html_url": "https://github.com/acme/home/pull/3"}]

    refused = await discard(client, stopped["key"])

    assert refused.status_code == HTTPStatus.CONFLICT
    assert "pull/3" in refused.json()["detail"]
    assert github.deleted == []
    assert (await task_row(app, stopped["key"]))[:2] == ("open", None)


@pytest.mark.parametrize("method", ["GET", "DELETE"])  # reading the open PRs, deleting the work branch
async def test_discard_says_why_when_github_times_out(client: AsyncClient, github: FakeGitHub, method: str) -> None:
    draft = await new_task(client)
    github.timing_out = method

    refused = await discard(client, draft["key"])

    assert refused.status_code == HTTPStatus.BAD_GATEWAY, refused.text
    assert refused.json()["detail"] == "cannot clean up the work branch on GitHub: ReadTimeout"


async def test_discard_deletes_the_work_branch_only_once_the_cancelled_run_has_ended(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, github: FakeGitHub
) -> None:
    del app
    draft = await new_task(client)
    temporal.ending = asyncio.Event()  # its checkpoint push is under way: the run ends once it settles

    discarding = asyncio.create_task(discard(client, draft["key"]))
    await asyncio.wait_for(temporal.cancelling.wait(), 10)

    assert temporal.cancelled == [(draft["run"]["workflow_id"], "discarded")]
    assert not discarding.done()
    assert github.deleted == []  # the push could recreate it yet
    temporal.ending.set()
    discarded = await discarding
    assert discarded.status_code == HTTPStatus.OK, discarded.text
    assert github.deleted == [BRANCH, SPEC_BRANCH]


async def test_discard_deletes_nothing_while_the_cancelled_run_has_not_ended(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(planning_drafts, "STOP_WAIT", 0.05)
    draft = await new_task(client)
    temporal.ending = asyncio.Event()  # never set: the run does not end in time

    refused = await discard(client, draft["key"])

    assert refused.status_code == HTTPStatus.SERVICE_UNAVAILABLE
    assert "still stopping" in refused.json()["detail"]
    assert github.deleted == []
    assert (await task_row(app, draft["key"]))[:2] == ("open", None)


async def test_a_planning_run_on_a_worked_task_reads_its_branch_and_note_and_discard_leaves_that_branch(
    client: AsyncClient, temporal: FakeTemporal, monkeypatch: pytest.MonkeyPatch
) -> None:
    worked = await start(client, task_key=ISSUE)
    worked_id = worked.json()["run_id"]
    await finish(client, worked_id, "failed")
    await client.patch(f"/api/v1/runs/{worked_id}", json={"handoff_note": "## Handoff"})

    planned = await plan(client, ISSUE)

    assert planned.status_code == HTTPStatus.CREATED, planned.text
    spec = temporal.started[-1][1]
    assert {repo.branch for repo in spec.repos} == {f"fact/plan/gh-{NEXT}"}  # its own, never the task's
    assert (spec.task_branch, spec.handoff_run_id) == (f"fact/gh-{NEXT}", worked_id)
    await finish(client, planned.json()["run"]["run_id"], "stopped")
    github = fake_github(monkeypatch)  # the App's answers to Discard alone: the starts read the issue as usual
    discarded = await discard(client, ISSUE)
    assert discarded.status_code == HTTPStatus.OK, discarded.text
    assert github.deleted == [
        f"{REFS}fact/plan/gh-{NEXT}",
        f"{REFS}fact/plan-spec/gh-{NEXT}",
    ]  # the task's branch stays

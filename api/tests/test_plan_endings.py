"""What a committed plan does with its task beyond the tracker writes (`fact.api.routers.plan_endings`)."""

from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from http import HTTPStatus
from pathlib import Path

import httpx
import pytest
from chat_endings_env import (
    GATE,
    HELD,
    HOME,
    NEEDS_HUMAN,
    PR,
    TASK_PATH,
    add_run,
    chat,
    gate_chat,
    gated,
    hold,
    open_change_set,
    proposal_state,
)
from fact.core.conversation_models import PendingInstruction
from fact.core.gates import GateAnswer
from fact.core.models import Notification, Repository, RunOutputRow
from fact.core.plan_subjects import REPLACED_STOP, WAITS_STOP
from fact.core.settings import Settings, reset_settings
from fastapi import FastAPI
from httpx import AsyncClient
from mirror_github import MirrorGitHub
from mirror_rows import load, to_read
from planning_env import FakeTemporal, planner_settings, planning_app
from run_start_env import finish, start
from sqlalchemy import select
from task_repo import LATER, PROJECT

ENDING = f"{TASK_PATH}/plan-ending"


@pytest.fixture
def settings(tmp_path: Path, acme_home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    yield planner_settings(tmp_path, acme_home, monkeypatch)
    reset_settings()


@pytest.fixture
def temporal() -> FakeTemporal:
    return FakeTemporal()


@pytest.fixture
async def app(settings: Settings, temporal: FakeTemporal) -> AsyncIterator[FastAPI]:
    async with planning_app(settings, temporal) as application:
        yield application


async def test_replaced_stops_the_run_at_its_gate_closes_its_prs_and_keeps_its_branch(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, acme_github: MirrorGitHub
) -> None:
    hold(acme_github)
    plan = await add_run(client, "plan-1", "plan", "running")
    at_gate = await gated(app, client)
    acme_github.pulls[PR] = "open"

    ended = await client.post(ENDING, json={"run_id": plan["id"], "subject": "replaced"})

    assert ended.status_code == HTTPStatus.OK, ended.text
    assert temporal.cancelled == [(at_gate["workflow_id"], REPLACED_STOP)]  # never the committing run
    assert acme_github.pulls[PR] == "closed"
    assert ended.json()["closed_prs"] == [f"{HOME}#{PR}"]
    assert not [path for _, path, _ in acme_github.requests if "/git/" in path]  # its branch stays


async def test_replaced_closes_prs_in_every_repository_of_the_project_and_never_another_projects(
    app: FastAPI, client: AsyncClient, acme_github: MirrorGitHub
) -> None:
    hold(acme_github)
    plan = await add_run(client, "plan-1", "plan", "running")
    async with app.state.sessions() as session:
        session.add(Repository(project_id=plan["project_id"], full_name="acme/lib", confirmed_at=datetime.now(UTC)))
        await session.commit()
    own = await add_run(client, "impl-1", "manual", "running")
    await open_change_set(app, own["id"], (HOME, 21), ("Acme/Lib", 22), ("other/app", 23))
    same_key = await add_run(client, "impl-2", "manual", "running", project="remote")
    await open_change_set(app, same_key["id"], (HOME, 24))
    acme_github.pulls = dict.fromkeys([21, 22, 23, 24], "open")

    ended = await client.post(ENDING, json={"run_id": plan["id"], "subject": "replaced"})

    assert ended.status_code == HTTPStatus.OK, ended.text
    assert acme_github.pulls == {21: "closed", 22: "closed", 23: "open", 24: "open"}
    assert sorted(ended.json()["closed_prs"]) == ["Acme/Lib#22", f"{HOME}#21"]
    assert ended.json()["not_closed_prs"] == ["other/app#23"]  # the run of another project gives no PR at all


async def test_a_gates_chats_plan_that_replaces_the_task_stops_the_gated_run_and_closes_its_prs(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, acme_github: MirrorGitHub
) -> None:
    at_gate = await gated(app, client)
    chat = await gate_chat(app, client, at_gate)
    acme_github.pulls[PR] = "open"

    ended = await client.post(ENDING, json={"run_id": chat["id"], "subject": "replaced"})

    assert ended.status_code == HTTPStatus.OK, ended.text
    assert temporal.cancelled == [(at_gate["workflow_id"], REPLACED_STOP)]  # never the committing chat
    assert acme_github.pulls[PR] == "closed"
    assert not [path for _, path, _ in acme_github.requests if "/git/" in path]  # its branch stays


async def test_a_gates_chats_plan_that_goes_on_answers_its_gate_and_leaves_one_already_closed(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, acme_github: MirrorGitHub
) -> None:
    hold(acme_github)
    at_gate = await gated(app, client)
    chat = await gate_chat(app, client, at_gate)
    answer = {"decision": "approve", "instructions": "Keep the old names."}
    body = {"run_id": chat["id"], "subject": "goes_on", "gate_answer": answer}

    ended = await client.post(ENDING, json=body)
    await finish(client, at_gate["id"], "succeeded")
    again = await client.post(ENDING, json=body)  # the activity's retry

    assert (ended.status_code, again.status_code) == (HTTPStatus.OK, HTTPStatus.OK), ended.text + again.text
    sent = GateAnswer(gate_id=GATE, decision="approve", note="Keep the old names.")
    assert temporal.updates == [(at_gate["workflow_id"], sent)]
    assert NEEDS_HUMAN in acme_github.issues[LATER].labels  # the gate is answered, nothing of the task's card


async def test_a_gates_chats_plan_that_goes_on_answers_a_failed_runs_question_for_the_next_run(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, acme_github: MirrorGitHub
) -> None:
    hold(acme_github)
    at_gate = await gated(app, client)
    chat = await gate_chat(app, client, at_gate)
    question = {"run_id": at_gate["id"], "notification_type": "gate_waiting", "title": "asks"}
    await client.post("/api/v1/notifications", json=question | {"dedupe_key": f"{at_gate['id']}:gate:{GATE}"})
    await finish(client, at_gate["id"], "failed")
    answer = {"decision": "approve", "instructions": "Keep the old names."}
    body = {"run_id": chat["id"], "subject": "goes_on", "gate_answer": answer}

    ended, again = await client.post(ENDING, json=body), await client.post(ENDING, json=body)

    assert (ended.status_code, again.status_code) == (HTTPStatus.OK, HTTPStatus.OK), ended.text + again.text
    assert temporal.updates == []
    assert NEEDS_HUMAN not in acme_github.issues[LATER].labels
    async with app.state.sessions() as session:
        (stored,) = await session.scalars(select(PendingInstruction.body))
    assert stored.endswith("Keep the old names.")


async def test_waits_releases_the_hold_ends_the_gated_run_and_the_next_run_gets_the_instructions(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, acme_github: MirrorGitHub
) -> None:
    hold(acme_github)
    plan = await add_run(client, "plan-1", "plan", "running")
    at_gate = await gated(app, client)
    answer = {"action": "reschedule", "instructions": "Build on the new export API."}

    ended = await client.post(ENDING, json={"run_id": plan["id"], "subject": "waits", "answer": answer})

    assert ended.status_code == HTTPStatus.OK, ended.text
    assert temporal.cancelled == [(at_gate["workflow_id"], WAITS_STOP)]
    assert NEEDS_HUMAN not in acme_github.issues[LATER].labels
    assert acme_github.pulls == {}  # nothing closed: its PRs are the next run's
    await finish(client, plan["id"], "succeeded")
    await finish(client, at_gate["id"], "stopped")
    started = await start(client, task_key=HELD)
    assert started.status_code == HTTPStatus.CREATED, started.text
    assert [i.text for i in temporal.started[-1][1].instructions] == ["Build on the new export API."]


async def test_goes_on_gives_the_answer_and_only_the_committing_run_may_ask(
    client: AsyncClient, acme_github: MirrorGitHub
) -> None:
    hold(acme_github)
    plan = await add_run(client, "plan-1", "plan", "running")
    work = await add_run(client, "impl-1", "manual", "running")
    drop = {"run_id": plan["id"], "subject": "goes_on", "answer": {"action": "drop"}}

    refused = await client.post(ENDING, json={**drop, "run_id": work["id"]})  # no planning run
    await finish(client, work["id"], "failed")  # a task with a run going is never dropped
    dropped = await client.post(ENDING, json=drop)
    again = await client.post(ENDING, json=drop)  # the activity's retry

    assert refused.status_code == HTTPStatus.CONFLICT
    assert dropped.status_code == HTTPStatus.OK, dropped.text
    assert again.status_code == HTTPStatus.OK, again.text
    issue = acme_github.issues[LATER]
    assert (issue.state, issue.reason) == ("closed", "not_planned")
    assert len([n for n, _ in acme_github.comments if n == LATER]) == 1  # dropped once


async def test_a_human_task_that_waits_keeps_the_label_that_brings_it_to_the_inbox(
    client: AsyncClient, acme_github: MirrorGitHub
) -> None:
    hold(acme_github)
    acme_github.issues[LATER].labels.append("type:human")
    plan = await add_run(client, "plan-1", "plan", "running")

    ended = await client.post(ENDING, json={"run_id": plan["id"], "subject": "waits"})
    answer = {"action": "reschedule"}
    refused = await client.post(ENDING, json={"run_id": plan["id"], "subject": "goes_on", "answer": answer})

    assert ended.status_code == HTTPStatus.OK, ended.text
    assert refused.status_code == HTTPStatus.CONFLICT  # no run would follow
    assert NEEDS_HUMAN in acme_github.issues[LATER].labels
    assert acme_github.issues[LATER].state == "open"


async def test_drop_with_a_plan_is_refused_while_the_change_set_is_open(
    app: FastAPI, client: AsyncClient, acme_github: MirrorGitHub
) -> None:
    hold(acme_github)
    plan = await add_run(client, "plan-1", "plan", "running")
    ended = await gated(app, client)
    await finish(client, ended["id"], "failed")

    drop = {"run_id": plan["id"], "subject": "goes_on", "answer": {"action": "drop"}}
    refused = await client.post(ENDING, json=drop)

    assert refused.status_code == HTTPStatus.CONFLICT
    assert "change set is open" in refused.text
    assert acme_github.issues[LATER].state == "open"


async def test_a_task_the_plan_closes_has_its_chat_settled_and_leaves_the_inbox(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    open_chat = await chat(app, client, {"create": [{"ref": "a", "title": "A"}]})
    session_key = f"fact:{PROJECT}/plan-1"
    plan, other = [await add_run(client, w, "plan", "running", session_key) for w in ("plan-1", "plan-2")]
    closes = [{"key": HELD.upper().replace("GH:", "gh:"), "action": "drop", "reason": "Repeats another."}]
    async with app.state.sessions() as session:
        session.add(RunOutputRow(run_id=plan["id"], key="proposal", output_type="proposal", data={"close": closes}))
        session.add(
            Notification(
                project_id=plan["project_id"],
                notification_type="task_filed",
                title="Filed",
                dedupe_key="f",
                task_key=HELD,
            )
        )
        await session.commit()

    refused = await client.post(ENDING, json={"run_id": other["id"], "closes": True})  # its proposal closes nothing
    assert refused.status_code == HTTPStatus.CONFLICT
    assert temporal.cancelled == []
    closed = await client.post(ENDING, json={"run_id": plan["id"], "closes": True})
    again = await client.post(ENDING, json={"run_id": plan["id"], "closes": True})  # the activity's retry

    assert (closed.status_code, again.status_code) == (HTTPStatus.OK, HTTPStatus.OK), closed.text + again.text
    assert temporal.cancelled == [(open_chat["workflow_id"], "answered")]
    assert await proposal_state(app, open_chat["id"]) == "answered"
    async with app.state.sessions() as session:
        assert (await session.scalars(select(Notification.resolved_at))).one() is not None


async def test_goes_on_closes_the_row_though_the_read_after_it_failed(
    app: FastAPI, client: AsyncClient, acme_github: MirrorGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    hold(acme_github)
    assert (await client.post(f"/api/v1/tasks/{HELD.replace('#', '%23')}/hydrate")).status_code == HTTPStatus.OK
    plan = await add_run(client, "plan-1", "plan", "running")
    monkeypatch.setattr(acme_github, "_graphql", lambda _request: httpx.Response(502, json={"message": "Bad Gateway"}))

    drop = {"run_id": plan["id"], "subject": "goes_on", "answer": {"action": "drop"}}
    ended = await client.post(ENDING, json=drop)

    assert ended.status_code == HTTPStatus.OK, ended.text
    async with app.state.sessions() as session:
        row = (await load(session))[HELD]
    assert (row.state, row.close_reason) == ("closed", "not_planned")
    assert await to_read(app) == {HELD}

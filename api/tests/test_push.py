"""The one notification a person's devices hold (`docs/spec/notifications.md`, On a device): what is sent, when, to whom."""

# ruff: noqa: F811 - fixtures imported from push_env by name

from http import HTTPStatus

from fact.api.foreman.service import Service, look_once
from fact.api.project_problem_items import PROBLEM_TYPES
from fact.api.push.delivery import deliver
from fact.core.enums import NotificationType
from fact.core.models import Notification
from fact.core.push_models import PushCheck, PushDevice
from fact.core.settings import Settings
from fastapi import FastAPI
from httpx import AsyncClient
from planning_env import FakeTemporal, new_task, planning_app
from push_env import (  # noqa: F401 - fixtures
    VIEW,
    PushService,
    ada,
    after_a_minute,
    app,
    fake_service,
    notify,
    resolve,
    roles_count,
    service,
    settings,
    signed_in,
    turn_on,
)
from run_start_env import finish
from sqlalchemy import func, select
from task_repo import PROJECT

IN = {"gate_waiting", "prs_ready", "deployment_approval", "task_held", "error"}
# a project's problems and what each is stored as: those with a row on Home first, then those without
TO_FIX = {"no_runner:acme": "error", "pool_paused:acme:acme/docker:pool_misconfigured": "error"}
TO_FIX |= {"sign_ins_differ:acme:acme/docker": "warning", "default_branch_red:acme:acme/app": "warning"}
TO_FIX |= {"runner_problem:acme:m1": "error"}
PAUSES = {"pool_paused:acme:acme/docker:pool_reserve": "warning", "pool_paused:acme:acme/docker:pool_paused": "info"}
PAUSES |= {"budget_reached:acme": "warning", "project_paused:acme": "info"}


async def _say(client: AsyncClient, run_id: str, key: str, author_type: str, author: str) -> None:
    body = {"author_type": author_type, "author": author, "source": "session", "body": key}
    said = await client.put(f"/api/v1/runs/{run_id}/messages/{key}", json={**body, "at": "2026-12-01T09:00:00Z"})
    assert said.status_code == HTTPStatus.OK, said.text


async def _chat(client: AsyncClient) -> tuple[str, str]:
    """Start a chat Ada wrote in; return its run and task key."""
    started = await new_task(client, "Export runs")
    await _say(client, started["run"]["run_id"], "m1", "person", "ada")
    return started["run"]["run_id"], started["key"]


async def test_two_things_waiting_are_one_notification_brought_back_to_one_then_closed_without_an_alert(
    app: FastAPI, client: AsyncClient, ada: AsyncClient, service: PushService
) -> None:
    await turn_on(service, ada, "laptop")
    gate = await notify(client, "gate_waiting", "Pick a name", body="implement asks:\nWhich name?")
    await deliver(app.state)
    assert service.take() == []  # it has not waited a minute
    await after_a_minute(app)
    asks = f"{PROJECT}: implement asks: Which name?"
    alone = {"count": 1, "title": "Pick a name", "body": asks, "url": f"/projects/{PROJECT}/inbox?item={gate}"}
    assert service.take() == [("laptop", {**alone, "alert": True})]

    held = await notify(client, "task_held", "Task held")
    await after_a_minute(app)
    both = {"count": 2, "title": "fact: 2 need you", "body": "Task held\nPick a name", "url": "/", "alert": True}
    assert service.take() == [("laptop", both)]

    await resolve(app, held)
    assert service.take() == [("laptop", {**alone, "alert": False})]
    await resolve(app, gate)
    ((_, closed),) = service.take()
    assert (closed["count"], closed["alert"]) == (0, False)


async def test_only_what_waits_on_a_person_is_sent(
    app: FastAPI, client: AsyncClient, ada: AsyncClient, service: PushService
) -> None:
    await turn_on(service, ada, "laptop")
    for each in set(NotificationType) - PROBLEM_TYPES:
        await notify(client, each, each)
    await notify(client, "step_notice", "a workflow's error", severity="error")  # it only informs, whatever it says
    for key, severity in {**PAUSES, "runner_problem:acme:m2": "warning"}.items():  # another runner carries on
        await notify(client, key.split(":")[0], key, severity=severity)
    await after_a_minute(app)
    ((_, sent),) = service.take()
    assert sent["count"] == len(IN)  # no pause, whoever or whatever set it, nor what informs
    async with app.state.sessions() as session:
        device = await session.scalar(select(PushDevice))
        rows = await session.execute(select(Notification.id, Notification.notification_type))
    assert device is not None
    types = {f"item:{item_id}": notification_type for item_id, notification_type in rows}
    assert {types[key] for key in device.known} == IN


async def test_a_projects_problems_are_one_thing_that_opens_it_and_alerts_for_each_new_one(
    app: FastAPI, client: AsyncClient, ada: AsyncClient, service: PushService
) -> None:
    await turn_on(service, ada, "laptop")
    _, *others = [
        await notify(client, key.split(":")[0], key, severity=severity) for key, severity in reversed(TO_FIX.items())
    ]
    await after_a_minute(app)
    ((_, sent),) = service.take()
    assert (sent["count"], sent["title"], sent["body"], sent["url"]) == (
        1,
        "no_runner:acme",  # the most severe
        PROJECT,
        f"/projects/{PROJECT}",
    )

    await resolve(app, *others)  # what is left was known already
    ((_, left),) = service.take()
    assert (left["count"], left["alert"]) == (1, False)

    await notify(client, "error", "config_unreadable:acme")
    await after_a_minute(app)
    ((_, again),) = service.take()
    assert (again["count"], again["title"], again["alert"]) == (1, "config_unreadable:acme", True)


async def test_an_item_handled_within_the_minute_or_met_while_the_person_uses_fact_is_not_sent(
    app: FastAPI, client: AsyncClient, ada: AsyncClient, service: PushService
) -> None:
    await turn_on(service, ada, "phone")
    handled = await notify(client, "gate_waiting", "Handled at once")
    await resolve(app, handled)
    await after_a_minute(app)
    assert service.take() == []

    await ada.put(VIEW, json={"in_use": True})  # on another device
    await notify(client, "gate_waiting", "Seen at the desk")
    await after_a_minute(app)
    assert service.take() == []

    await ada.delete(VIEW)
    await notify(client, "gate_waiting", "Away")
    await after_a_minute(app)
    ((_, sent),) = service.take()
    assert (sent["count"], sent["alert"]) == (2, True)  # what they saw still waits


async def test_a_chats_reply_is_sent_at_once_unless_the_chat_is_in_view(
    app: FastAPI, client: AsyncClient, ada: AsyncClient, service: PushService
) -> None:
    await turn_on(service, ada, "phone")
    async with await signed_in(app, "grace", {PROJECT: "member"}) as grace:  # she wrote in no chat
        await turn_on(service, grace, "tablet")
    run_id, key = await _chat(client)

    await ada.put(VIEW, json={"in_use": True, "chat_run_id": "another"})  # she uses fact, on another page
    await _say(client, run_id, "m2", "agent", "Plan")
    ((browser, sent),) = service.take()
    assert (browser, sent["count"], sent["alert"]) == ("phone", 1, True)
    assert sent["url"] == f"/projects/{PROJECT}/chats/{key.replace(':', '%3A').replace('/', '%2F').replace('#', '%23')}"

    await _say(client, run_id, "m3", "person", "ada")
    ((_, closed),) = service.take()
    assert closed["count"] == 0  # answered: it waits no more

    await ada.put(VIEW, json={"in_use": False, "chat_run_id": run_id})
    await _say(client, run_id, "m4", "agent", "Plan")
    assert service.take() == []

    await ada.delete(VIEW)
    await _say(client, run_id, "m5", "agent", "Plan")
    assert len(service.take()) == 1
    await finish(client, run_id)
    await deliver(app.state)
    assert [sent["count"] for _, sent in service.take()] == [0]  # the chat is settled


async def test_what_is_due_when_the_api_restarts_is_sent_once(
    app: FastAPI, client: AsyncClient, ada: AsyncClient, service: PushService, settings: Settings
) -> None:
    await turn_on(service, ada, "laptop")
    await notify(client, "gate_waiting", "Pick a name")
    app.state.push.transport = None
    async with planning_app(settings, FakeTemporal()) as restarted:  # on the same database
        await roles_count(restarted, [PROJECT])
        after = fake_service(restarted)
        after.browsers = service.browsers
        await after_a_minute(restarted)
        await deliver(restarted.state)
        assert [sent["title"] for _, sent in after.take()] == ["Pick a name"]


async def test_the_foreman_has_the_api_do_the_checks_due(
    app: FastAPI, client: AsyncClient, ada: AsyncClient, service: PushService
) -> None:
    await turn_on(service, ada, "laptop")
    foreman = Service(app.state, None, 3600, 60, api=client)
    done = await notify(client, "gate_waiting", "Pick a name")
    await after_a_minute(app)
    service.take()
    async with app.state.sessions() as session, session.begin():
        (await session.get_one(Notification, done)).resolved_at = (await session.get_one(Notification, done)).created_at
    await look_once(foreman)
    assert foreman.sending is not None
    await foreman.sending
    assert [sent["count"] for _, sent in service.take()] == [0]


async def test_a_send_that_fails_is_tried_again_and_a_browser_gone_is_forgotten(
    app: FastAPI, client: AsyncClient, ada: AsyncClient, service: PushService
) -> None:
    await turn_on(service, ada, "laptop")
    service.status = HTTPStatus.SERVICE_UNAVAILABLE
    await notify(client, "gate_waiting", "Pick a name")
    await after_a_minute(app)
    service.status = HTTPStatus.CREATED
    await deliver(app.state)
    assert service.take() == []  # not at once
    await after_a_minute(app)
    assert [sent["alert"] for _, sent in service.take()] == [True]

    service.status = HTTPStatus.GONE
    await notify(client, "gate_waiting", "Pick another")
    await after_a_minute(app)
    async with app.state.sessions() as session:
        assert await session.scalar(select(func.count(PushDevice.id))) == 0
        assert await session.scalar(select(func.count(PushCheck.id))) == 0


async def test_a_person_hears_only_of_the_projects_they_may_act_in(
    app: FastAPI, client: AsyncClient, service: PushService
) -> None:
    async with await signed_in(app, "viewer", {PROJECT: "viewer"}) as viewer:
        await turn_on(service, viewer, "viewer")
    async with await signed_in(app, "stranger", {}) as stranger:
        await turn_on(service, stranger, "stranger")
    async with await signed_in(app, "member", {PROJECT: "member"}) as member:
        await turn_on(service, member, "member")
    await notify(client, "gate_waiting", "Pick a name")
    await after_a_minute(app)
    assert [browser for browser, _ in service.take()] == ["member"]

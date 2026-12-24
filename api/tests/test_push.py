"""The one notification a person's devices hold (`docs/spec/notifications.md`, On a device): what is sent, when, to whom."""

from collections.abc import AsyncIterator, Iterator
from http import HTTPStatus
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fact.api.push.delivery import deliver
from fact.api.push.web_push import WebPush, encrypt, private_key_of, unb64url
from fact.api.sync.service import Service, deliver_due
from fact.core.enums import NotificationType
from fact.core.local_auth import ensure_local_token
from fact.core.models import Notification
from fact.core.push_models import PushCheck, PushDevice
from fact.core.settings import Settings, reset_settings
from fastapi import FastAPI
from httpx import AsyncClient
from planning_env import FakeTemporal, new_task, planner_settings, planning_app
from push_env import DEVICES, Browser, PushService, after_a_minute, fake_service, notify, signed_in, turn_on
from run_start_env import finish
from sqlalchemy import func, select
from task_repo import PROJECT

IN = {"gate_waiting", "prs_ready", "task_held", "error", "no_runner", "runner_problem", "budget_reached"}
VIEW = "/api/v1/account/views/tab-00000001"


@pytest.fixture
def settings(tmp_path: Path, checkout: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    yield planner_settings(tmp_path, checkout, monkeypatch)
    reset_settings()


@pytest.fixture
async def app(settings: Settings) -> AsyncIterator[FastAPI]:
    async with planning_app(settings, FakeTemporal()) as application:
        yield application


@pytest.fixture
def service(app: FastAPI) -> PushService:
    return fake_service(app)


@pytest.fixture
async def ada(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with await signed_in(app, "ada", {PROJECT: "member"}) as person:
        yield person


async def _resolve(app: FastAPI, *ids: int) -> None:
    async with app.state.sessions() as session, session.begin():
        for item in await session.scalars(select(Notification).where(Notification.id.in_(ids))):
            item.resolved_at = item.created_at
    await deliver(app.state)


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
    gate = await notify(client, "gate_waiting", "Pick a name")
    await deliver(app.state)
    assert service.take() == []  # it has not waited a minute
    await after_a_minute(app)
    alone = {"count": 1, "title": "Pick a name", "body": PROJECT, "url": f"/projects/{PROJECT}/inbox?item={gate}"}
    assert service.take() == [("laptop", {**alone, "alert": True})]

    held = await notify(client, "task_held", "Task held")
    await after_a_minute(app)
    both = {"count": 2, "title": "fact: 2 need you", "body": "Task held\nPick a name", "url": "/", "alert": True}
    assert service.take() == [("laptop", both)]

    await _resolve(app, held)
    assert service.take() == [("laptop", {**alone, "alert": False})]
    await _resolve(app, gate)
    ((_, closed),) = service.take()
    assert (closed["count"], closed["alert"]) == (0, False)


async def test_only_what_waits_on_a_person_is_sent(
    app: FastAPI, client: AsyncClient, ada: AsyncClient, service: PushService
) -> None:
    await turn_on(service, ada, "laptop")
    for each in NotificationType:
        more = {"severity": "warning"} if each is NotificationType.DEFAULT_BRANCH_RED else {}  # it has no default
        await notify(client, each, each, **more)
    await after_a_minute(app)
    ((_, sent),) = service.take()
    assert sent["count"] == len(IN)  # a person's own pause of a pool informs, and so does the rest
    async with app.state.sessions() as session:
        device = await session.scalar(select(PushDevice))
        rows = await session.execute(select(Notification.id, Notification.notification_type))
    assert device is not None
    types = {f"item:{item_id}": notification_type for item_id, notification_type in rows}
    assert {types[key] for key in device.known} == IN


async def test_an_item_handled_within_the_minute_or_met_while_the_person_uses_fact_is_not_sent(
    app: FastAPI, client: AsyncClient, ada: AsyncClient, service: PushService
) -> None:
    await turn_on(service, ada, "phone")
    handled = await notify(client, "gate_waiting", "Handled at once")
    await _resolve(app, handled)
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
        after = fake_service(restarted)
        after.browsers = service.browsers
        await after_a_minute(restarted)
        await deliver(restarted.state)
        assert [sent["title"] for _, sent in after.take()] == ["Pick a name"]


async def test_the_task_sync_has_the_api_do_the_checks_due(
    app: FastAPI, client: AsyncClient, ada: AsyncClient, service: PushService
) -> None:
    await turn_on(service, ada, "laptop")
    sync = Service(app.state, None, 3600, 60, api=client)
    done = await notify(client, "gate_waiting", "Pick a name")
    await after_a_minute(app)
    service.take()
    async with app.state.sessions() as session, session.begin():
        (await session.get_one(Notification, done)).resolved_at = (await session.get_one(Notification, done)).created_at
    await deliver_due(sync)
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


async def test_a_device_is_its_persons_alone_until_turned_off(
    app: FastAPI, client: AsyncClient, ada: AsyncClient, service: PushService
) -> None:
    device = await turn_on(service, ada, "laptop")
    async with await signed_in(app, "grace", {PROJECT: "member"}) as grace:
        assert (await grace.delete(f"{DEVICES}/{device}")).status_code == HTTPStatus.NOT_FOUND
        taken = await grace.put(f"{DEVICES}/{device}", json=Browser("hers").body)
        assert taken.status_code == HTTPStatus.NOT_FOUND
        guessed = {"credentials": {**Browser("x").body["credentials"], "endpoint": _endpoint(service, "laptop")}}
        assert (await grace.post(DEVICES, json=guessed)).status_code == HTTPStatus.CONFLICT

        renewed = service.browsers["renewed"] = Browser("renewed")
        assert (await ada.put(f"{DEVICES}/{device}", json=renewed.body)).status_code == HTTPStatus.OK
        gate = await notify(client, "gate_waiting", "Pick a name")
        await after_a_minute(app)
        assert [browser for browser, _ in service.take()] == ["renewed"]
        await _resolve(app, gate)
        service.take()

        # she signs in on the same browser: it is hers, and no longer Ada's
        assert (await grace.post(DEVICES, json=renewed.body)).status_code == HTTPStatus.CREATED
    assert (await ada.delete(f"{DEVICES}/{device}")).status_code == HTTPStatus.NOT_FOUND

    device = await turn_on(service, ada, "laptop")
    assert (await ada.delete(f"{DEVICES}/{device}")).status_code == HTTPStatus.NO_CONTENT
    await notify(client, "gate_waiting", "Pick another")
    await after_a_minute(app)
    assert [browser for browser, _ in service.take()] == ["renewed"]


def _endpoint(service: PushService, name: str) -> str:
    return service.browsers[name].body["credentials"]["endpoint"]


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://fcm.googleapis.com/send/1",
        "https://localhost/send/1",
        "https://evilgoogleapis.com/1",
        "https://fcm.googleapis.com:8443/1",
        "https://fcm.googleapis.com@10.0.0.1/1",
    ],
)
async def test_the_api_sends_to_no_address_but_a_browsers_push_service(ada: AsyncClient, endpoint: str) -> None:
    body = {"credentials": {**Browser("x").body["credentials"], "endpoint": endpoint}}
    assert (await ada.post(DEVICES, json=body)).status_code == HTTPStatus.UNPROCESSABLE_ENTITY


async def test_the_key_pair_is_the_secrets_own_and_only_its_public_half_is_given(
    app: FastAPI, ada: AsyncClient, settings: Settings
) -> None:
    secret = ensure_local_token(settings)
    given = await ada.get("/api/v1/account/push-key")
    again, other = WebPush.of_secret(secret), WebPush.of_secret("another secret")
    assert again is not None
    assert other is not None
    assert given.json() == {"public_key": again.public_key}
    assert other.public_key != again.public_key
    private = private_key_of(secret).private_numbers().private_value
    assert str(private) not in repr(app.state.push)


def test_a_message_is_encrypted_as_rfc_8291_writes_it() -> None:
    sender = ec.derive_private_key(
        int.from_bytes(unb64url("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw")), ec.SECP256R1()
    )
    sealed = encrypt(
        b"When I grow up, I want to be a watermelon",
        "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
        "BTBZMqHH6r4Tts7J_aSIgg",
        salt=unb64url("DGv6ra1nlYgDCS1FRnbzlw"),
        sender=sender,
    )
    assert sealed == unb64url(
        "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl"
        "7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN"
    )

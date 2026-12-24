"""A person's devices and what their tabs have in view (`fact.api.routers.push`): whose they are, where the API may send."""

# ruff: noqa: F811 - fixtures imported from push_env by name

import asyncio
from http import HTTPStatus

import pytest
from fact.api.push.web_push import WebPush, private_key_of
from fact.core.local_auth import ensure_local_token
from fact.core.settings import Settings
from fastapi import FastAPI
from httpx import AsyncClient
from push_env import (  # noqa: F401 - fixtures
    DEVICES,
    VIEW,
    Browser,
    PushService,
    ada,
    after_a_minute,
    app,
    notify,
    resolve,
    service,
    settings,
    signed_in,
    turn_on,
)
from task_repo import PROJECT


async def test_two_first_words_of_a_tab_at_once_are_both_taken(service: PushService, ada: AsyncClient) -> None:
    await turn_on(service, ada, "laptop")
    words = [{"chat_run_id": None, "in_use": True}, {"chat_run_id": "r1", "in_use": True}]
    answers = await asyncio.gather(*(ada.put(VIEW, json=word) for word in words))
    assert [answer.status_code for answer in answers] == [HTTPStatus.NO_CONTENT] * 2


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
        await resolve(app, gate)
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

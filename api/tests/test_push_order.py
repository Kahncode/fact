"""Which of a person's devices is notified first (`docs/spec/notifications.md`, On a device): the one they last used."""

# ruff: noqa: F811 - fixtures imported from push_env by name

from datetime import UTC, datetime, timedelta

from fact.api.push.decision import OTHERS_WAIT, InView, decide
from fact.api.push.waiting import Waiting
from fact.core.push_models import PushCheck
from fact.core.settings import Settings
from fastapi import FastAPI
from httpx import AsyncClient
from planning_env import FakeTemporal, planning_app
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
    say,
    service,
    settings,
    signed_in,
    start_chat,
    turn_on,
    use,
)
from sqlalchemy import select
from task_repo import PROJECT

NOON = datetime(2026, 12, 1, 12, tzinfo=UTC)
GATE = Waiting("item:1", "Pick a name", PROJECT, "/inbox?item=1", since=NOON)
CHAT = Waiting("chat:1", "Export runs", PROJECT, "/chats", since=NOON, chat_run_id="r1", state="your turn")


async def _left(ada: AsyncClient, browser: str) -> None:
    """Have her use fact in `browser`, then leave it."""
    await use(ada, browser)
    await ada.delete(VIEW)


async def test_the_device_last_used_is_first_and_another_five_minutes_later_for_what_still_waits(
    app: FastAPI, client: AsyncClient, ada: AsyncClient, service: PushService
) -> None:
    await turn_on(service, ada, "phone")
    await turn_on(service, ada, "laptop")
    await _left(ada, "phone")
    await _left(ada, "laptop")
    await use(ada, "phone", used_s_ago=60)  # an older use, said later: the laptop is still the last
    await ada.delete(VIEW)
    run_id, _ = await start_chat(client)
    await say(client, run_id, "m2")
    gate = await notify(client, "gate_waiting", "Dealt with")
    await notify(client, "gate_waiting", "Still waits")
    await after_a_minute(app)
    assert [(browser, sent["title"]) for browser, sent in service.take()] == [
        ("laptop", "Export runs: your turn"),
        ("laptop", "2 tasks need you"),
    ]
    await resolve(app, gate)
    assert [(browser, sent["alert"]) for browser, sent in service.take()] == [("laptop", False)]

    await after_a_minute(app, 4)  # five since the reply, four since the items' minute
    assert [(browser, sent["title"]) for browser, sent in service.take()] == [("phone", "Export runs: your turn")]
    await after_a_minute(app)
    assert [(browser, sent["title"], sent["alert"]) for browser, sent in service.take()] == [
        ("phone", "Still waits", True)
    ]


async def test_every_device_is_notified_at_once_when_the_last_used_is_none_of_them(
    app: FastAPI, client: AsyncClient, ada: AsyncClient, service: PushService
) -> None:
    await turn_on(service, ada, "phone")
    await turn_on(service, ada, "laptop")
    await _left(ada, "phone")
    await _left(ada, "library")
    await notify(client, "gate_waiting", "Pick a name")
    await after_a_minute(app)
    assert {browser for browser, _ in service.take()} == {"phone", "laptop"}


async def test_the_other_devices_wait_outlives_the_api(
    app: FastAPI, client: AsyncClient, ada: AsyncClient, service: PushService, settings: Settings
) -> None:
    await turn_on(service, ada, "phone")
    await turn_on(service, ada, "laptop")
    await _left(ada, "laptop")
    await notify(client, "gate_waiting", "Pick a name")
    await after_a_minute(app)
    assert [browser for browser, _ in service.take()] == ["laptop"]
    async with app.state.sessions() as session:
        assert len(list(await session.scalars(select(PushCheck)))) == 1
    async with planning_app(settings, FakeTemporal()) as restarted:  # on the same database
        await roles_count(restarted, [PROJECT])
        after = fake_service(restarted)
        after.browsers = service.browsers
        await after_a_minute(restarted, 5)
        assert [browser for browser, _ in after.take()] == ["phone"]


def test_another_device_waits_five_minutes_from_when_the_first_was_due() -> None:
    minute = timedelta(minutes=1)
    for thing, first in ((GATE, NOON + minute), (CHAT, NOON)):
        early = decide([thing], [], [], InView(), first, others_wait=OTHERS_WAIT)
        assert (early.known, early.messages, early.look_at) == ([], (), first + 5 * minute)
        late = decide([thing], [], [], InView(), first + 5 * minute, others_wait=OTHERS_WAIT)
        assert [message.alert for message in late.messages] == [True]
        used = decide([thing], [], [], InView(in_use=True), first, others_wait=OTHERS_WAIT)
        assert (used.known, used.messages, used.look_at) == ([thing.key], (), None)  # they had it before them

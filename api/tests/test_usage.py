"""Usage windows: a report upserts by account and window, the list returns them; one caller claims each read."""

import asyncio
from datetime import UTC, datetime, timedelta
from http import HTTPStatus

import pytest
from httpx import AsyncClient

FIVE = {"name": "five_hour", "utilization": 1.0, "resets_at": "2026-11-26T15:00:00+00:00", "rejected": True}
WEEK = {"name": "seven_day", "utilization": 0.4, "resets_at": "2026-11-30T00:00:00+00:00"}


def _view(rows: list[dict]) -> list[tuple]:
    return [(r["account"], r["window"], r["utilization"], r["resets_at"][:19]) for r in rows]


async def test_report_then_list(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/usage")).json() == []
    put = await client.put("/api/v1/usage/claude", json={"windows": [FIVE, WEEK]})
    assert put.status_code == HTTPStatus.OK, put.text
    expected = [
        ("claude", "five_hour", 1.0, "2026-11-26T15:00:00"),
        ("claude", "seven_day", 0.4, "2026-11-30T00:00:00"),
    ]
    assert _view(put.json()) == expected
    listed = (await client.get("/api/v1/usage")).json()
    assert _view(listed) == expected
    assert all(r["updated_at"].endswith(("+00:00", "Z")) for r in listed)


async def test_newer_report_wins_and_unmentioned_windows_stay(client: AsyncClient) -> None:
    await client.put("/api/v1/usage/claude", json={"windows": [FIVE, WEEK]})
    reset = {**FIVE, "utilization": 0.05, "resets_at": "2026-11-26T20:00:00Z"}
    await client.put("/api/v1/usage/claude", json={"windows": [reset]})
    await client.put("/api/v1/usage/other", json={"windows": [WEEK]})
    assert _view((await client.get("/api/v1/usage")).json()) == [
        ("claude", "five_hour", 0.05, "2026-11-26T20:00:00"),
        ("claude", "seven_day", 0.4, "2026-11-30T00:00:00"),
        ("other", "seven_day", 0.4, "2026-11-30T00:00:00"),
    ]


ACCOUNT = "claude-0b7c3e2a-1111-4222-8333-944455556666"
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    fake = Clock()
    monkeypatch.setattr("fact.api.routers.usage.utcnow", fake)
    return fake


async def _claim(client: AsyncClient, account: str = ACCOUNT) -> bool:
    response = await client.post(f"/api/v1/runner/usage/{account}/claim")
    assert response.status_code == HTTPStatus.OK, response.text
    return response.json()["granted"]


async def test_one_caller_of_many_racing_wins_the_accounts_read(client: AsyncClient, clock: Clock) -> None:
    granted = await asyncio.gather(*(_claim(client) for _ in range(5)))
    assert sorted(granted) == [False, False, False, False, True]
    assert await _claim(client, "claude-other-account")  # another account is read apart

    clock.now += timedelta(minutes=5)  # the next interval
    assert await _claim(client)
    assert not await _claim(client)


async def test_a_refused_read_backs_off_doubling_up_to_an_hour(client: AsyncClient, clock: Clock) -> None:
    waits = []
    for _ in range(5):
        assert await _claim(client)
        refused = {"result": "refused", "status": 403, "error": "usage endpoint answered 403 Forbidden"}
        await client.put(f"/api/v1/usage/{ACCOUNT}", json={"windows": [], "read": refused})
        state = (await client.get(f"/api/v1/runner/usage/{ACCOUNT}")).json()
        waits.append(datetime.fromisoformat(state["next_read_at"]) - clock.now)
        clock.now = datetime.fromisoformat(state["next_read_at"])
    assert [w // timedelta(minutes=1) for w in waits] == [10, 20, 40, 60, 60]
    assert state["last_error"] == "usage endpoint answered 403 Forbidden"

    await _claim(client)
    await client.put(f"/api/v1/usage/{ACCOUNT}", json={"windows": [FIVE], "read": {"result": "ok"}})
    state = (await client.get(f"/api/v1/runner/usage/{ACCOUNT}")).json()
    assert (state["read_at"][:19], state["last_error"]) == (clock.now.isoformat()[:19], None)
    assert datetime.fromisoformat(state["next_read_at"]) == clock.now + timedelta(minutes=5)
    assert state["windows"][0]["rejected"] is True

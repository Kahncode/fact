"""The task sync service: each project passed when it is due, a few at once, a new one at once; cut ones run again."""

# ruff: noqa: F811 - fixtures imported from sync_service_env by name

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fact.api.sync.catch_up import catch_up
from fact.api.sync.due import due_projects
from fact.api.sync.hold import Hold
from fact.api.sync.renewal import TTL
from fact.api.sync.run import SyncReport
from fact.api.sync.service import look_once, pass_all, serve
from fact.api.sync.temporal_monitor import check_temporal
from fastapi import FastAPI
from sentry_stub import reporting
from sqlalchemy import event
from sync_service_env import (  # noqa: F401 - fixtures
    SOON,
    START,
    Clock,
    Passes,
    add_projects,
    alone,
    change,
    drain,
    passes,
    project_of,
    service_of,
)


async def test_projects_due_together_are_passed_a_few_at_once_and_are_not_due_together_again(
    app: FastAPI, passes: Passes
) -> None:
    names = [f"p{n}" for n in range(5)]
    await add_projects(app, *names)
    passes.block(*names)
    spread = iter([-1.0, -0.5, 0.0, 0.5, 1.0])
    svc = service_of(app, Clock(), spread=lambda: next(spread))
    at_once = app.state.settings.task_sync.passes_at_once

    await look_once(svc)
    await look_once(svc)  # no place left: it starts nothing more
    assert len(svc.passes) == at_once
    for name in names:
        passes.blocked[name].set()
    await drain(svc)
    await look_once(svc)
    await drain(svc)

    assert (sorted(passes.started), passes.most) == (names, at_once)
    due = [(await project_of(app, name)).sync_due_at for name in names]
    assert len(set(due)) == len(names)
    assert all(abs(at - START - timedelta(hours=1)) <= timedelta(minutes=5) for at in due)


async def test_a_slow_or_failing_project_does_not_delay_the_others(app: FastAPI, passes: Passes) -> None:
    await add_projects(app, "slow", "fails", "fine")
    passes.block("slow")
    passes.reports["fails"] = RuntimeError("down")
    clock = Clock()
    svc = service_of(app, clock, spread=lambda: 0.0)

    for _ in range(2):
        await look_once(svc)
        await drain(svc, {"fails", "fine"})
        clock.now += timedelta(hours=1)
        await Hold(app.state.sessions, "slow", clock)._write(sync_expires_at=clock.now + TTL)  # noqa: SLF001 - it renews

    assert (passes.started.count("slow"), passes.started.count("fails"), passes.started.count("fine")) == (1, 2, 2)
    passes.blocked["slow"].set()
    await drain(svc)


async def test_a_new_projects_first_pass_starts_while_every_place_is_taken(app: FastAPI, passes: Passes) -> None:
    names = [f"p{n}" for n in range(app.state.settings.task_sync.passes_at_once + 1)]
    await add_projects(app, *names)
    passes.block(*names)
    svc = service_of(app, Clock())
    await look_once(svc)

    await add_projects(app, "new", sync_due_at=START, sync_started_at=None)
    await look_once(svc)
    await passes.until_started("new")

    assert len(passes.started) == len(names)  # the last of `names` still waits for a place
    for name in names:
        passes.blocked[name].set()
    await drain(svc)


async def test_the_projects_due_the_longest_go_first_after_those_going_live(app: FastAPI) -> None:
    await add_projects(app, "late")
    await add_projects(app, "later", sync_due_at=START - timedelta(hours=3))
    await add_projects(app, "live", first_sync_requested_at=START, sync_due_at=START)
    await add_projects(app, "waiting", first_sync_requested_at=START, sync_due_at=START + timedelta(minutes=1))

    async with app.state.sessions() as session:
        found = await due_projects(session, START, 10)

    assert [project.name for project in found] == ["live", "later", "late"]


async def test_an_idle_look_is_one_query_and_writes_nothing(app: FastAPI, passes: Passes) -> None:
    await add_projects(app, "p", sync_due_at=START + timedelta(minutes=1))
    svc = service_of(app, Clock())
    statements: list[str] = []
    engine = app.state.engine.sync_engine
    event.listen(engine, "before_cursor_execute", lambda *args: statements.append(str(args[2])))

    await look_once(svc)

    assert [statement.split()[0] for statement in statements] == ["SELECT"]
    assert "FOR UPDATE" not in statements[0]
    assert passes.started == []


@pytest.mark.parametrize("how", ["stopped", "cancelled", "time box"])
async def test_a_pass_that_was_cut_runs_again_at_once(app: FastAPI, passes: Passes, how: str) -> None:
    await add_projects(app, "p")
    clock = Clock()
    svc = service_of(app, clock)
    if how == "time box":
        passes.reports["p"] = SyncReport(finished=False)
    else:
        passes.block("p")
    await look_once(svc)
    (task,) = svc.passes
    if how == "stopped":
        svc.stop.set()
        passes.blocked["p"].set()
    if how == "cancelled":
        await passes.until_started("p")
        task.cancel()
    await asyncio.wait({task}, timeout=SOON)

    restarted = service_of(app, clock)
    passes.blocked.clear()
    await look_once(restarted)
    await drain(restarted)

    assert passes.started == ["p", "p"]


async def test_a_failed_first_sync_is_due_after_its_wait_and_a_failed_pass_on_the_interval(
    app: FastAPI, passes: Passes
) -> None:
    await add_projects(app, "live", first_sync_requested_at=START)
    await add_projects(app, "raises", first_sync_requested_at=START)
    await add_projects(app, "p")
    passes.reports |= {"live": SyncReport(retry_at=START + timedelta(minutes=2))}
    passes.reports |= {"raises": RuntimeError("down"), "p": RuntimeError("down")}
    svc = service_of(app, Clock(), spread=lambda: 0.0)

    await look_once(svc)
    await drain(svc)

    due = {name: (await project_of(app, name)).sync_due_at - START for name in ("live", "raises", "p")}
    first = timedelta(seconds=app.state.settings.task_sync.first_sync_retry_seconds)
    assert due == {"live": timedelta(minutes=2), "raises": first, "p": timedelta(hours=1)}


async def test_a_quiet_project_gets_no_pass_until_it_wakes_a_catch_up_in_between_or_not(
    app: FastAPI, passes: Passes, monkeypatch: pytest.MonkeyPatch
) -> None:
    await add_projects(app, "p", paused=True)
    svc = service_of(app, Clock())
    await look_once(svc)
    assert await pass_all(svc)
    assert passes.started == []

    holders = []

    async def read(*_args: Any, project: str, **_kw: Any) -> SyncReport:  # noqa: ANN401
        holders.append((await project_of(app, project)).sync_holder)
        return SyncReport()

    monkeypatch.setattr("fact.api.sync.catch_up.sync_pass", read)
    monkeypatch.setattr("fact.api.sync.catch_up.github_app.shared_app", lambda _settings: None)
    await catch_up(app.state, "p", 1)
    assert [holder is not None for holder in holders] == [True]  # it holds the project, like any pass
    other = Hold(app.state.sessions, "p")
    assert await other.take()
    await catch_up(app.state, "p", 1)
    assert len(holders) == 1  # a pass is reading it
    await other.release()

    await change(app, "p", paused=False)
    svc.clock = lambda: datetime.now(UTC)
    await look_once(svc)
    await drain(svc)
    assert passes.started == ["p"]


async def test_once_passes_every_project_due_or_not_and_says_when_one_was_held(app: FastAPI, passes: Passes) -> None:
    await add_projects(app, "a", "b", sync_due_at=START + timedelta(hours=1))
    svc = service_of(app, Clock())

    assert await pass_all(svc)
    assert await Hold(app.state.sessions, "a", svc.clock).take()
    assert not await pass_all(svc)

    assert sorted(passes.started) == ["a", "b", "b"]


async def test_the_service_passes_what_is_due_and_ends_once_stopped(app: FastAPI, passes: Passes) -> None:
    app.state.temporal = Temporal(health=True)
    await add_projects(app, "p")
    svc = service_of(app, Clock())
    serving = asyncio.create_task(serve(svc, grace=1))
    await passes.until_started("p")

    svc.stop.set()
    await asyncio.wait_for(serving, timeout=SOON)

    assert (await project_of(app, "p")).sync_holder is None


class Temporal:
    """`state.temporal` whose health check answers `health`: a bool, or the exception it raises."""

    def __init__(self, health: bool | Exception) -> None:  # noqa: FBT001 - its one answer
        self.health = health
        self.service_client = self

    async def client(self) -> Temporal:
        return self

    async def check_health(self) -> bool:
        if isinstance(self.health, Exception):
            raise self.health
        return self.health


@pytest.mark.parametrize(
    ("health", "checked_in"), [(True, ["ok"]), (False, []), (RuntimeError("Temporal is unavailable"), [])]
)
async def test_the_service_checks_in_to_the_temporal_monitor_only_once_temporal_answered(
    health: bool | Exception,  # noqa: FBT001 - parametrized
    checked_in: list[str],
) -> None:
    with reporting() as sent:
        await check_temporal(Temporal(health))

    assert [(c["monitor_slug"], c["status"]) for c in sent.check_ins] == [("temporal", status) for status in checked_in]

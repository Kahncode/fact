"""
Each start and each slot goes to a pool with the harnesses the run needs, as its version's were reported.

Acme declares `codex` (priority 10) and `claude` (0), each with a machine signed in to the one it is named after. Its
`standard` needs what a test reports; Temporal is a fake recording each start and each grant.
"""

from collections.abc import Iterator
from datetime import timedelta
from http import HTTPStatus
from pathlib import Path
from urllib.parse import quote

import pytest
from fact.api import version_needs
from fact.api.mirror import store
from fact.api.scheduler import start_next
from fact.api.scorer_tasks import keep_scorers
from fact.api.sync.budget import Deadline
from fact.core.capacity import SignIn
from fact.core.harness_needs import HarnessOption, SessionNeed, WorkflowNeeds
from fact.core.models import Project, Run
from fact.core.scorers import ScorerSpec
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.version_models import VersionNeeds
from fastapi import FastAPI
from httpx import AsyncClient
from mirror_github import FakeApp
from pass_env import sync_pass
from routing_env import BUILD_ID
from runner_github_env import runner_headers
from scheduler_env import FakeTemporal, connect_runner, declare_pools, write_config
from scoring_env import FIRST, SCORER, VERSION, ended_runs
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from task_repo import PROJECT

CODEX_POOL, CLAUDE_POOL = f"{PROJECT}/codex", f"{PROJECT}/claude"
CLAUDE, CODEX = HarnessOption(name="claude-code", label="Claude Code"), HarnessOption(name="codex", label="Codex")
MISSING = "No runner pool has Claude Code"


@pytest.fixture
def settings(tmp_path: Path, acme_home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    declare_pools(acme_home, "{name: claude}", "{name: codex, priority: 10}")
    monkeypatch.setenv(CONFIG_VAR, str(write_config(tmp_path, acme_home)))
    reset_settings()
    yield Settings()
    reset_settings()


async def _claude(app: FastAPI, way: SignIn) -> None:
    await connect_runner(app.state, CLAUDE_POOL, machine="m-claude", signs_in={"claude-code": way})


@pytest.fixture
async def temporal(app: FastAPI, acme_app: FakeApp) -> FakeTemporal:
    await sync_pass(app.state.settings, app.state.sessions, acme_app, Deadline(60))
    app.state.temporal = FakeTemporal()
    await connect_runner(app.state, CODEX_POOL, machine="m-codex", signs_in={"codex": "subscription"})
    await _claude(app, "subscription")
    return app.state.temporal


async def _report(
    app: FastAPI, client: AsyncClient, *session: HarnessOption, workflow: str = "standard", version: str = BUILD_ID
) -> None:
    """Report, as a runner that loaded `version`, that a session of `workflow` runs on one of `session`."""
    sessions: tuple[SessionNeed, ...] = (session,) if session else ()
    needs = [WorkflowNeeds(workflow=workflow, sessions=sessions).model_dump(mode="json")]
    body = {"version": version, "needs": needs}
    headers = await runner_headers(app, CLAUDE_POOL)
    answer = await client.put(f"/api/v1/runner/projects/{PROJECT}/version-needs", json=body, headers=headers)
    assert answer.status_code == HTTPStatus.NO_CONTENT, answer.text


async def _run_now(client: AsyncClient, number: int = 6) -> dict:
    answer = await client.post("/api/v1/runs", json={"task_key": f"gh:acme/app#{number}"})
    assert answer.status_code == HTTPStatus.CREATED, answer.text
    return answer.json()


@pytest.mark.parametrize(
    ("session", "pool"), [((CLAUDE,), CLAUDE_POOL), ((CLAUDE, CODEX), CODEX_POOL), ((), CODEX_POOL)]
)
@pytest.mark.usefixtures("temporal")
async def test_a_scheduled_start_and_a_persons_go_to_the_highest_pool_with_the_harness(
    app: FastAPI, client: AsyncClient, session: SessionNeed, pool: str
) -> None:
    await _report(app, client, *session)

    (scheduled,) = (await start_next(app.state, PROJECT)).started

    assert (scheduled.pool, (await _run_now(client))["pool"]) == (pool, pool)


@pytest.mark.usefixtures("temporal")
async def test_a_version_two_machines_report_at_the_same_moment_is_kept_once(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    find, raced = version_needs._row, []  # noqa: SLF001 - the read the race slips behind

    async def find_then_beaten(session: AsyncSession, project_id: int, version: str) -> VersionNeeds | None:
        row = await find(session, project_id, version)
        if not raced:  # the other machine's report commits between this one's read and its insert
            raced.append(True)
            await _report(app, client, CODEX)
        return row

    monkeypatch.setattr(version_needs, "_row", find_then_beaten)
    await _report(app, client, CLAUDE)

    async with app.state.sessions() as session:
        (row,) = (await session.scalars(select(VersionNeeds))).all()
    assert WorkflowNeeds.model_validate(row.needs[0]).sessions == ((CLAUDE,),)


async def test_a_slot_asked_back_goes_to_a_pool_with_the_harnesses_of_the_runs_own_version(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await _report(app, client, CLAUDE)
    (run,) = (await start_next(app.state, PROJECT)).started
    await client.post("/api/v1/scheduler/off")  # no new task takes a slot
    await client.patch(f"/api/v1/runs/{run.run_id}", json={"worker_version": BUILD_ID})
    await _report(app, client, CODEX, version="newer")  # the run stays on its own

    for body in ({"ask": False}, {"ask": True}):
        await client.post(f"/api/v1/runs/{run.run_id}/slot", json=body)
    await client.post(f"/api/v1/runs/{run.run_id}/slot", json={"ask": False})
    past_cap = await client.post(f"/api/v1/runs/{run.run_id}/slot", json={"ask": True, "past_cap": True})

    assert temporal.granted == [(run.workflow_id, CLAUDE_POOL)]
    assert past_cap.json()["granted"]["pool"] == CLAUDE_POOL


async def test_with_no_pool_that_has_it_the_task_waits_naming_the_harness_until_a_machine_signs_in(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await _report(app, client, CLAUDE)
    await _claude(app, "missing")

    refused = await start_next(app.state, PROJECT)
    preview = (await client.get("/api/v1/scheduler/preview")).json()
    task = (await client.get(f"/api/v1/projects/{PROJECT}/tasks/{quote(refused.skipped[0].task_key)}")).json()
    routed = len(temporal.routed)
    await start_next(app.state, PROJECT)

    assert (refused.started, {s.reason for s in refused.skipped}) == ([], {MISSING})
    waiting = [(t["hold"], t["detail"]) for t in preview["tasks"] if t.get("hold") == "harness"]
    assert waiting == [("harness", MISSING)] * len(refused.skipped)
    assert (task["hold"], task["hold_detail"]) == ("harness", MISSING)
    assert len(temporal.routed) == routed  # known now: not routed again for nothing
    assert all(p["pause"] is None for p in preview["pools"])
    await _claude(app, "api key")
    assert [r.pool for r in (await start_next(app.state, PROJECT)).started] == [CLAUDE_POOL]


async def test_a_persons_start_no_pool_has_the_harness_for_waits_for_its_slot(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await client.post("/api/v1/scheduler/off")
    await _report(app, client, CLAUDE)
    await _claude(app, "missing")

    started = await _run_now(client)
    await start_next(app.state, PROJECT)

    spec = temporal.inputs[started["workflow_id"]][1]
    assert (started["pool"], getattr(spec, "starts_without_slot", None), temporal.granted) == (None, True, [])
    (request,) = (await client.get("/api/v1/scheduler/preview")).json()["requests"]
    assert (request["hold"], request["detail"]) == ("harness", MISSING)
    await _claude(app, "subscription")
    await start_next(app.state, PROJECT)
    assert temporal.granted == [(started["workflow_id"], CLAUDE_POOL)]


@pytest.mark.usefixtures("temporal")
async def test_a_scorers_run_goes_to_a_pool_with_its_harness(app: FastAPI, client: AsyncClient) -> None:
    await _report(app, client, CLAUDE, workflow=f"scorer-{SCORER}")
    await ended_runs(app, 1)
    async with app.state.sessions() as session:
        for n in (4, 5, 6, 7):  # no ready task goes first
            row = await store.find(session, f"gh:acme/app#{n}")
            assert row is not None
            row.labels = [*row.labels, "fact:needs-human"]
        project = await session.scalar(select(Project).where(Project.name == PROJECT))
        assert project is not None
        await keep_scorers(session, project, [ScorerSpec(name=SCORER, sample=0.0, batch=1)], VERSION)
        await session.commit()
    window = {"start": (FIRST - timedelta(hours=1)).isoformat(), "end": (FIRST + timedelta(hours=1)).isoformat()}
    asked = await client.post(f"/api/v1/projects/{PROJECT}/scorers/{SCORER}/score", json=window)
    assert asked.is_success, asked.text

    async with app.state.sessions() as session:
        scoring = await session.scalar(select(Run).where(Run.trigger == "score"))

    assert scoring is not None
    assert scoring.pool == CLAUDE_POOL

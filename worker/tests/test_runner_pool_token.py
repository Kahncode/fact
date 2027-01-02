"""
A runner joins with its pool token alone: no service token and no GitHub App key in its settings.

Every call it makes goes to the real API with `Authorization: Bearer <pool token>` and `X-Fact-Machine-Id`: its
Temporal JWT, the App's identity, its pool's projects and active runs, its heartbeat, and a run's workspace activities (prepare, a
check, teardown) with their step reports. Project `fact` runs on its pool `docker` (`fact/docker`), the token's pool.
"""

import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import jwt
import pytest
from change_set_github import private_key
from fact.api.auth import pool_tokens
from fact.api.temporal_jwt import TemporalJwtSigner
from fact.core.claude_usage import ClaudeUsage, ClaudeWindow
from fact.core.github import app as github_app
from fact.core.runner_auth import MACHINE_HEADER, POOL_TOKENS_HEADER, runner_headers
from fact.core.runner_models import PoolPause, RunnerHeartbeat
from fact.core.runner_settings import RunnerPool, RunnerSettings
from fact.core.settings import Settings
from fact.core.subscription_usage import SubscriptionUsage
from fact.core.types import RepoCheckout, WorkspaceSpec
from fact.worker.activities.shell import ShellActivities, ShellStepInput
from fact.worker.activities.workspace import WorkspaceActivities
from fact.worker.capacity import Advertiser
from fact.worker.keep_awake import api_active_runs
from fact.worker.machine_slots import MachineSlots
from fact.worker.registry import ApiRegistry
from fact.worker.reporting import StepReporter
from fact.worker.run_github import api_github
from fact.worker.runners import LocalRunner
from fact.worker.slots import Slots
from fact.worker.temporal_jwt import TemporalJwts
from fact.worker.usage_watch import UsageWatch
from fastapi import FastAPI
from home_app import HomeApp
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import select
from temporalio.testing import ActivityEnvironment

API = "http://test"
MACHINE = "pc"
POOL = "fact/docker"  # fact's own pool, in its `.fact/project.yaml`
REPO = "acme/widget"
FIVE_HOUR = ClaudeWindow(name="five_hour", utilization=0.95, resets_at=datetime.now(UTC) + timedelta(hours=1))
FULL = SubscriptionUsage(claude=ClaudeUsage(windows=(FIVE_HOUR,)))


def _git(*args: str, cwd: Path) -> None:
    subprocess.run(["git", *args], cwd=cwd, capture_output=True, check=True)  # noqa: S603, S607


def _remote(tmp_path: Path) -> Path:
    bare, seed = tmp_path / "remote.git", tmp_path / "seed"
    _git("init", "--bare", "-b", "main", str(bare), cwd=tmp_path)
    _git("clone", str(bare), str(seed), cwd=tmp_path)
    (seed / ".fact").mkdir()
    (seed / ".fact" / "repo.yaml").write_text("lint:\n  - ['git', '--version']\n", encoding="utf-8")
    _git("add", ".", cwd=seed)
    _git("-c", "user.name=seed", "-c", "user.email=seed@example.com", "commit", "-m", "init", cwd=seed)
    _git("push", "origin", "HEAD:main", cwd=seed)
    return bare


async def _runner_settings(app: FastAPI, settings: Settings, *pools: str) -> Settings:
    """Return `settings` with a fresh token of each of `pools` in `runner.pools`, and no service token."""
    async with app.state.sessions() as session:
        entries = [
            RunnerPool(pool=pool, token=SecretStr((await pool_tokens.create(session, pool, MACHINE)).token))
            for pool in pools
        ]
    return settings.model_copy(update={"runner": RunnerSettings(pools=entries), "service_token": None})


def _token(settings: Settings, n: int) -> str:
    token = settings.runner.pools[n].token
    assert token is not None
    return token.get_secret_value()


async def test_a_runner_of_two_pools_sends_one_token_as_bearer_and_the_other_beside_it(
    app: FastAPI, settings: Settings
) -> None:
    runner = await _runner_settings(app, settings, POOL, "fact/spare")
    assert runner_headers(runner, MACHINE) == {
        "Authorization": f"Bearer {_token(runner, 0)}",
        POOL_TOKENS_HEADER: _token(runner, 1),
        MACHINE_HEADER: MACHINE,
    }


async def test_a_runner_with_only_its_pool_token_heartbeats_and_runs_a_runs_workspace_activities(
    app: FastAPI,
    client: AsyncClient,
    run_id: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runner = await _runner_settings(app, app.state.settings, POOL)
    assert runner.github_app_private_key is None
    assert runner.github_app_private_key_path is None
    headers = runner_headers(runner, MACHINE)
    assert headers == {"Authorization": f"Bearer {_token(runner, 0)}", MACHINE_HEADER: MACHINE}
    app.state.temporal_jwt = signer = TemporalJwtSigner(private_key(), timedelta(minutes=10))
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url=API, headers=headers) as http:
        issued = await TemporalJwts(http, API).issue()
        claims = jwt.decode(issued.token, options={"verify_signature": False})
        assert (claims["sub"], jwt.get_unverified_header(issued.token)["kid"]) == (f"pool:{POOL}", signer.kid)
        assert await api_github(http, API) is None  # the API has no App here: the runner runs without tokens
        # its pool's project alone, never the factory's: a built-in's run is its project's own, on its pool
        assert [r.name for r in await ApiRegistry(http, API).projects()] == ["fact"]
        assert await api_active_runs(API, http)() == 1  # its keep-awake

        # the project's pools, read from its home
        monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: HomeApp())
        slots = Slots(POOL, MachineSlots(1), tmp_path / "slots.json")
        watch = UsageWatch(http, API, MACHINE, [POOL], lambda: runner)
        await Advertiser(http, API, MACHINE, {POOL: slots}, watch).after_step(FULL)  # pauses its pool, then beats
        async with app.state.sessions() as session:
            (beat,) = await session.scalars(select(RunnerHeartbeat))
            (pause,) = await session.scalars(select(PoolPause))
        assert (beat.pool, beat.machine_id, beat.free) == (POOL, MACHINE, 1)
        assert (pause.pool, pause.set_by) == (POOL, f"runner {MACHINE}")

        remote = _remote(tmp_path)
        local = LocalRunner(runner, remote_url=lambda _name: remote.as_uri())
        reporter = StepReporter(API, http, log_dir=tmp_path / "logs")
        workspace = WorkspaceActivities(local, reporter, None, slots)
        spec = WorkspaceSpec(
            run_id=run_id,
            task_key="gh:acme/widget#1",
            repos=[RepoCheckout(full_name=REPO, default_branch="main", branch="fact/t")],
        )
        handle = await ActivityEnvironment().run(workspace.prepare_workspace, spec)
        assert list(slots.held) == [run_id]
        check = ShellStepInput(run_id=run_id, stage_id="lint", attempt=1, handle=handle, repo=REPO, check="lint")
        result = await ActivityEnvironment().run(ShellActivities(local, reporter).shell_step, check)
        await ActivityEnvironment().run(workspace.teardown_workspace, handle)

    assert result.outcome == "passed"
    assert slots.held == {}
    steps = (await client.get(f"/api/v1/runs/{run_id}")).json()["steps"]
    assert [(s["stage_id"], s["outcome"]) for s in steps] == [("prepare", "passed"), ("lint", "passed")]

"""Shared fixtures for the worker tests: the real API app on a temporary data dir."""

import shutil
import sys
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest
from fact.api.app import create_app
from fact.core.local_auth import auth_headers
from fact.core.models import Project
from fact.core.runner_settings import RunnerPool, RunnerSettings
from fact.core.settings import CONFIG_VAR, ENV_VAR, REPO_ROOT, AppEnv, Settings, reset_settings
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from starlette.datastructures import State

# Test modules import shared harnesses (such as `standard_harness`) by name; `--import-mode=importlib` adds no path.
if str(Path(__file__).parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent))

import temporal_env
from fact.worker import reporting
from fact.worker.runners import sandbox_harness


@pytest.fixture(autouse=True)
def _no_failed_harness_fills() -> Iterator[None]:
    """Each test starts with no harness fill remembered as failed (`sandbox_harness._FAILED`, per worker process)."""
    sandbox_harness._FAILED.clear()  # noqa: SLF001 - the worker's process-local memory, reset between tests
    yield
    sandbox_harness._FAILED.clear()  # noqa: SLF001


@pytest.fixture(autouse=True)
def _own_step_logs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Give each test its own step logs folder: a `StepReporter` given none writes to one shared by the whole machine.

    Tests using the same run id would share a log there, and Windows refuses to remove one another test holds open.
    """
    monkeypatch.setattr(reporting, "DEFAULT_LOG_DIR", tmp_path / "fact-steps")


@pytest.fixture(scope="module", autouse=True)
async def _shared_temporal_server() -> AsyncIterator[None]:
    """
    Shut down the time-skipping server `temporal_env` started, at the end of each module.

    One server per module, not per run: a test that cancels a run abandons its activity, and the test server then
    keeps its clock from skipping for every later workflow on it.
    """
    yield
    await temporal_env.shutdown()


@pytest.fixture(autouse=True)
async def _no_abandoned_workers() -> AsyncIterator[None]:
    """
    Unwind a test that pytest-timeout failed inside its workers' `async with`, so the next test can start its own.

    Its run may hold the shared server's clock, so the server goes too: the next test starts a fresh one.
    """
    yield
    if await temporal_env.unwind_abandoned():
        await temporal_env.shutdown()


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    config = tmp_path / "fact.yaml"
    config.write_text(f"data_dir: {(tmp_path / 'data').as_posix()}\n", encoding="utf-8")
    monkeypatch.setenv(CONFIG_VAR, str(config))
    monkeypatch.setenv(ENV_VAR, AppEnv.TEST.value)  # its logging: tracebacks cheap enough for a workflow
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture(scope="session")
def migrated_db(sqlite_at_head: Path) -> Path:
    """Return the schema at head, migrated once per run (the root `sqlite_at_head`); each test copies it."""
    return sqlite_at_head


class NoTemporal:
    """The API's `app.state.temporal`: never the developer's `localhost:7233`, which Windows takes 2 s to refuse."""

    address = "no-temporal-in-tests"

    async def client(self, namespace: str | None = None) -> None:  # noqa: ARG002 - every namespace alike
        msg = "no Temporal in tests"
        raise RuntimeError(msg)


async def _registers_none(_state: State) -> None:
    """Stand in for the API start's registration of every active project's namespace."""


@pytest.fixture
async def app(settings: Settings, migrated_db: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[FastAPI]:
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(migrated_db, settings.db_path)
    monkeypatch.setattr("fact.api.app.register_active", _registers_none)
    application = create_app(settings)
    async with application.router.lifespan_context(application):
        application.state.temporal = NoTemporal()
        async with application.state.sessions() as session, session.begin():  # the registry: project `fact`
            session.add(Project(name="fact", home_repo="Kahncode/fact", path=REPO_ROOT.as_posix()))
        yield application


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    """Call with the worker's credential (`fact.worker.client.api_http` sends the same)."""
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    headers = auth_headers(app.state.settings)
    async with AsyncClient(transport=transport, base_url="http://test", headers=headers) as c:
        yield c


@pytest.fixture
async def run_id(client: AsyncClient) -> str:
    body = {"workflow_id": "wf-1", "project": "fact", "task_key": "gh:acme/widget#105", "workflow_type": "standard"}
    return (await client.post("/api/v1/run-records", json=body)).json()["id"]


@pytest.fixture
def harness_token(monkeypatch: pytest.MonkeyPatch) -> str:
    """Put the secret `claude_code()` references in the runner's environment: a runner loads versions using it."""
    token = "claude-code-oauth-token-for-tests"  # noqa: S105 - a test value
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", token)
    return token


@pytest.fixture
def runs_local(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run every pool `local` on this machine, as a `runner.pools` entry would say: a version loads without Docker."""
    monkeypatch.setattr(RunnerSettings, "entry", lambda _self, pool: RunnerPool(pool=pool, type="local"))

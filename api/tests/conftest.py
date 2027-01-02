"""Shared fixtures for the API tests."""

import shutil
import sys
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest
from fact.api.app import create_app
from fact.api.pools import forget_configs
from fact.api.routers.project_settings import forget_workflows
from fact.core.db import database_url
from fact.core.github.permissions import MAINTAINERS
from fact.core.local_auth import auth_headers
from fact.core.settings import CONFIG_VAR, ENV_VAR, REPO_ROOT, AppEnv, Settings, reset_settings
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from starlette.datastructures import State

# Test modules import shared helpers (such as `task_repo`) by name; `--import-mode=importlib` adds no path.
if str(Path(__file__).parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent))

from acme_github import acme_issues
from analytics_stub import StubPostHog
from fact.api import analytics
from fact.core.github import app as github_app
from mirror_github import FakeApp, MirrorGitHub
from project_homes import HomesApp, declare_home, forget_homes, register_homes
from task_repo import copy_checkout, make_checkout

DATABASE_VAR = "FACT_DATABASE_URL"  # `Settings.database_url`


@pytest.fixture(autouse=True)
def _forget_configs() -> Iterator[None]:
    """Each test reads its projects' configs and workflows afresh, and who maintains a repository: none cached before."""
    forget_configs()
    forget_workflows()
    MAINTAINERS.clear()
    yield
    forget_configs()
    forget_workflows()
    MAINTAINERS.clear()


@pytest.fixture(autouse=True)
def _homes(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Start from no declared project, GitHub serving the homes the test declares (`project_homes`)."""
    forget_homes()
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: HomesApp())
    yield
    forget_homes()


@pytest.fixture(scope="session")
def checkout_template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Built once: git subprocesses cost about a second per test on Windows."""
    return make_checkout(tmp_path_factory.mktemp("checkout"))


@pytest.fixture
def acme_github(monkeypatch: pytest.MonkeyPatch) -> MirrorGitHub:
    """Acme's issues (`task_repo`), served to every GitHub App the process makes."""
    github = acme_issues()
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: FakeApp(github))
    return github


@pytest.fixture
def acme_app(acme_github: MirrorGitHub) -> FakeApp:
    """Return the GitHub App a sync pass reads acme's issues with."""
    return FakeApp(acme_github)


@pytest.fixture
def checkout(tmp_path: Path, checkout_template: Path, acme_github: MirrorGitHub) -> Path:  # noqa: ARG001
    """Copy acme's checkout privately; its issues (`acme_github`) are served from then on."""
    return copy_checkout(checkout_template, tmp_path)


@pytest.fixture(autouse=True)
def _database(migrated_postgres: str | None, monkeypatch: pytest.MonkeyPatch) -> None:
    """With `FACT_TEST_DATABASE_URL` set, every test's factory DB is a fresh Postgres database (root conftest)."""
    if migrated_postgres is not None:
        monkeypatch.setenv(DATABASE_VAR, migrated_postgres)


@pytest.fixture
def settings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    migrated_postgres: str | None,
    sqlite_template: Path,
) -> Iterator[Settings]:
    config = tmp_path / "fact.yaml"
    config.write_text(f"data_dir: {(tmp_path / 'data').as_posix()}\n", encoding="utf-8")
    declare_home("fact", "Kahncode/fact", REPO_ROOT)
    declare_home("remote", "Kahncode/remote")
    monkeypatch.setenv(CONFIG_VAR, str(config))
    monkeypatch.setenv(ENV_VAR, AppEnv.TEST.value)  # its logging: tracebacks cheap enough for a workflow
    reset_settings()
    settings = Settings()
    if migrated_postgres is None:  # SQLite: start from a copy of the template, so the app's upgrade is a no-op
        settings.db_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(sqlite_template, settings.db_path)
    yield settings
    reset_settings()


class NoTemporal:
    """`app.state.temporal` unless a test sets its own: never the developer's `localhost:7233`, as in CI."""

    address = "no-temporal-in-tests"

    async def client(self, namespace: str | None = None) -> None:  # noqa: ARG002 - every namespace alike
        msg = "no Temporal in tests"
        raise RuntimeError(msg)


async def _registers_none(_state: State) -> None:
    """Stand in for the start's registration of every active project's namespace (`test_project_namespaces`)."""


@pytest.fixture(scope="session")
def sqlite_template(sqlite_at_head: Path) -> Path:
    """Return a SQLite database at head for `app` to copy, migrated once per run (the root `sqlite_at_head`)."""
    return sqlite_at_head


@pytest.fixture
async def app(settings: Settings, sqlite_template: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[FastAPI]:
    if database_url(settings).get_backend_name() == "sqlite" and not settings.db_path.exists():
        settings.db_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(sqlite_template, settings.db_path)  # at head: the start's migration finds nothing to do
    monkeypatch.setattr("fact.api.app.register_active", _registers_none)  # nor at its start
    # No built UI, as in CI: a checkout's own `web/dist` would answer `index.html` where a test expects a 404.
    application = create_app(settings, ui_dist=settings.data_dir / "no-ui")
    async with application.router.lifespan_context(application):
        await register_homes(settings, application.state.sessions)
        # A run ending starts the next task in the background: it must not reach a real Temporal.
        application.state.temporal = NoTemporal()
        yield application


@pytest.fixture
async def client(app: FastAPI, settings: Settings) -> AsyncIterator[AsyncClient]:
    """Call as the workers and the CLI do, with the local provider's token, as the workers and the CLI call (`fact.core.local_auth`)."""
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test", headers=auth_headers(settings)) as c:
        yield c


@pytest.fixture
def posthog(app: FastAPI) -> Iterator[StubPostHog]:  # noqa: ARG001 - after the app started: it sets the client
    """Send the product events through a stub PostHog client (`fact.api.analytics`), as with `posthog.api_key` set."""
    stub = StubPostHog()
    analytics.use(stub)
    yield stub
    analytics.use(None)

"""
Root test setup: shared by every package's tests.

With `FACT_TEST_DATABASE_URL` set (a Postgres server URL whose user may create databases), `migrated_postgres` and
`empty_postgres` give each test a fresh database of its own, dropped after it; the core and API tests put it in
`FACT_DATABASE_URL` (their conftests), so they run on Postgres. Unset, both are None and the tests run on SQLite.
`local_s3` is an S3 server on localhost (moto) with an empty bucket, for the S3 artifact store.
"""

import asyncio
import logging
import os
import shutil
import sqlite3
import sys
import tempfile
import uuid
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import asyncpg
import boto3
import pytest
import structlog
from fact.core import betterleaks, migrate, secrets
from fact.core.db import render
from fact.core.logging import QUIET_LIBRARIES
from fact.core.migrate import upgrade
from fact.core.release_download import tools_dir
from fact.core.settings_sections import S3Settings
from filelock import FileLock
from moto.server import ThreadedMotoServer
from pydantic import SecretStr
from sqlalchemy import URL, Engine, event, make_url
from sqlalchemy.dialects.sqlite.aiosqlite import AsyncAdapt_aiosqlite_connection

# Tests read this checkout's fact.yaml, never one a developer's shell points `FACT_CONFIG` at: an outside file
# (the main checkout seen from a worktree, say) can carry keys this branch has removed or renamed.
os.environ.pop("FACT_CONFIG", None)

# Every test's temporary folder (`tmp_path`) lives under a folder whose name has a space and a non-ASCII character, so a
# path written into text by hand (quoted, escaped, joined) fails on Linux as it would on Windows (the testing guide, Paths).
# pytest's own temp root keeps its numbered, per-user folders and its cleanup; xdist's workers inherit it.
TEMP_ROOT_NAME = "fact tmp é"
_temp_root = Path(os.environ.get("PYTEST_DEBUG_TEMPROOT") or tempfile.gettempdir())
if _temp_root.name != TEMP_ROOT_NAME:
    _temp_root /= TEMP_ROOT_NAME
    _temp_root.mkdir(parents=True, exist_ok=True)
    os.environ["PYTEST_DEBUG_TEMPROOT"] = str(_temp_root)

# Test modules of every package import the helpers in testing/ (such as `temporal_server`) by name;
# `--import-mode=importlib` adds no path.
TESTING = str(Path(__file__).parent / "testing")
if TESTING not in sys.path:
    sys.path.insert(0, TESTING)

# On Windows pytest-timeout ends the whole test process, and no teardown runs: the system then kills what it started (a
# Temporal server), as they share a job that closes with it. A process that asks to leave the job still may, as the ones
# `fact dev` starts do. Elsewhere a timeout fails the test alone, and its teardown stops what it started.
if sys.platform == "win32":
    from fact.cli.job_object import KillOnClose

    _job = KillOnClose(os.getpid(), breakaway=True)

# `--shard K/N` runs one part of the suite, as CI's test jobs do; `--store-durations` refreshes the table it splits by
pytest_plugins = ["shard", "stuck_tests"]

TEST_DATABASE_VAR = "FACT_TEST_DATABASE_URL"


@event.listens_for(Engine, "connect")
def _never_wait_for_the_disk(dbapi_connection: Any, _record: object) -> None:  # noqa: ANN401
    """
    Commit to a test's SQLite file without waiting for the disk to have it, which only a power cut would tell.

    A commit otherwise waits for a disk sync, and CI's Windows disk stalls for seconds at times: a request then passed
    a test's own 5 s limit, and the migrations (a sync each) took most of a test's 60 s.
    """
    if isinstance(dbapi_connection, (sqlite3.Connection, AsyncAdapt_aiosqlite_connection)):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA synchronous=OFF")
        cursor.close()


def postgres_server() -> URL | None:
    """Return the Postgres server the tests make their databases on, or None to run on SQLite."""
    value = os.environ.get(TEST_DATABASE_VAR)
    return make_url(value).set(drivername="postgresql+asyncpg") if value else None


async def _admin(server: URL, statement: str) -> None:
    connection = await asyncpg.connect(render(server.set(drivername="postgresql")))
    try:
        await connection.execute(statement)
    finally:
        await connection.close()


async def _new_database(server: URL, template: str | None = None) -> URL:
    name = f"fact_test_{uuid.uuid4().hex[:16]}"
    await _admin(server, f'CREATE DATABASE "{name}"' + (f' TEMPLATE "{template}"' if template else ""))
    return server.set(database=name)


async def _drop(server: URL, url: URL) -> None:
    await _admin(server, f'DROP DATABASE IF EXISTS "{url.database}" WITH (FORCE)')  # FORCE: engines a test left open


@pytest.fixture(scope="session")
async def _postgres_template() -> AsyncIterator[str | None]:
    """Migrate a database to head once per session, for `migrated_postgres` to copy (a copy beats a migration)."""
    server = postgres_server()
    if server is None:
        yield None
        return
    template = await _new_database(server)
    await asyncio.to_thread(upgrade, template)
    yield template.database
    await _drop(server, template)


def _sqlite_at_head(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.getbasetemp()
    if os.environ.get("PYTEST_XDIST_WORKER"):
        root = root.parent  # the run's folder, which holds each worker's own
    path = root / "sqlite-at-head" / "fact.db"
    with FileLock(root / "sqlite-at-head.lock"):
        if not path.is_file():
            path.parent.mkdir(exist_ok=True)
            partial = path.with_name("partial.db")
            partial.unlink(missing_ok=True)  # a worker killed while migrating
            upgrade(f"sqlite+aiosqlite:///{partial.as_posix()}")
            partial.replace(path)
    return path


@pytest.fixture(scope="session")
def sqlite_at_head(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """
    Return a SQLite database migrated to head, for a test's app to copy: built once per run, not once per process.

    Under xdist every worker shares it: the first migrates while the others wait on its lock. Each worker migrating
    its own at the same time (about 80 migrations, each a disk sync) took 30 to 60 s on CI's 2-CPU Windows runner,
    inside its first test's 60 s timeout, which then killed the worker.
    """
    return _sqlite_at_head(tmp_path_factory)


@pytest.fixture(autouse=True)
def _new_sqlite_starts_at_head(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Start a new SQLite factory DB that `migrate.upgrade` takes to head (the API's start) from `sqlite_at_head`'s copy.

    The upgrade still runs, and finds nothing to do. From an empty file, the migrations took over a minute on CI's
    Windows runner: past the test's 60 s timeout, whose end then hung the shard until the job's limit.
    """
    migrate_to = migrate.upgrade

    def upgrade_from_copy(url: URL | str, revision: str = "head") -> None:
        parsed = make_url(url)
        if (
            revision == "head"
            and parsed.get_backend_name() == "sqlite"
            and parsed.database not in (None, "", ":memory:")
        ):
            path = Path(parsed.database)
            if not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(_sqlite_at_head(tmp_path_factory), path)
        migrate_to(url, revision)

    monkeypatch.setattr(migrate, "upgrade", upgrade_from_copy)


@pytest.fixture
async def migrated_postgres(_postgres_template: str | None) -> AsyncIterator[str | None]:
    """Give a fresh Postgres database at head, as a URL with its password; None on SQLite."""
    server = postgres_server()
    if server is None:
        yield None
        return
    url = await _new_database(server, _postgres_template)
    yield render(url)
    await _drop(server, url)


@pytest.fixture
async def empty_postgres() -> AsyncIterator[str | None]:
    """Give a fresh, empty Postgres database, as a URL with its password; None on SQLite."""
    server = postgres_server()
    if server is None:
        yield None
        return
    url = await _new_database(server)
    yield render(url)
    await _drop(server, url)


@pytest.fixture
def sqlite_only() -> None:
    """Skip a test of SQLite's own mechanics (its lease row, its pragmas, data migrations) on Postgres."""
    if postgres_server() is not None:
        pytest.skip("SQLite only")


@pytest.fixture
def postgres_only() -> None:
    """Skip a test of Postgres's own mechanics (the advisory lock) on SQLite."""
    if postgres_server() is None:
        pytest.skip(f"Postgres only: set {TEST_DATABASE_VAR}")


@pytest.fixture(scope="module")
def _s3_server() -> Iterator[str]:
    server = ThreadedMotoServer(ip_address="127.0.0.1", port=0, verbose=False)
    server.start()
    host, port = server.get_host_and_port()
    yield f"http://{host}:{port}"
    server.stop()


@pytest.fixture
def local_s3(_s3_server: str) -> S3Settings:
    """Give the settings of an S3 store on localhost, with a fresh empty bucket of its own."""
    s3 = S3Settings(
        endpoint_url=_s3_server,
        bucket=f"artifacts-{uuid.uuid4().hex[:12]}",
        access_key_id="test-key",
        secret_access_key=SecretStr("test-secret"),
    )
    credentials = {"aws_access_key_id": s3.access_key_id, "aws_secret_access_key": "test-secret"}
    boto3.client("s3", endpoint_url=s3.endpoint_url, region_name=s3.region, **credentials).create_bucket(
        Bucket=s3.bucket
    )
    return s3


# Where the tests find betterleaks when no image installed it: CI installs it here before the tests
# (`python -I scripts/install_tools.py`), and so can a developer, once.
TEST_TOOLS = tools_dir()


def _preinstalled_betterleaks() -> Path:
    platform = betterleaks.host_platform()
    executable = "betterleaks.exe" if platform.startswith("windows") else "betterleaks"
    for root in (betterleaks.PREINSTALLED, TEST_TOOLS):
        path = betterleaks.install_dir(root, platform) / executable
        if path.is_file():
            return path
    msg = (
        f"betterleaks {betterleaks.VERSION} is not installed for the tests, which never download it:"
        " run `uv run --no-project python -I scripts/install_tools.py` once"
    )
    raise betterleaks.BetterleaksError(msg)


@pytest.fixture(autouse=True)
def _restore_logging() -> Iterator[None]:
    """
    Give each test the logging it found: the root logger's handlers and level, the quiet libraries' levels, structlog.

    The app (`create_app`) and the worker roles call `configure_logging`, which puts a DEBUG console handler on the
    root logger. Left there, a later test in the same process renders every log line with it, and one a Temporal
    workflow writes (a failure, with its traceback) can take longer than the workflow's 2 s deadlock limit, so the
    workflow retries until the test times out.
    """
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    quiet = {name: logging.getLogger(name).level for name in QUIET_LIBRARIES}
    config = structlog.get_config()
    yield
    root.handlers[:], root.level = handlers, level
    for name, quiet_level in quiet.items():
        logging.getLogger(name).setLevel(quiet_level)
    structlog.configure(**config)
    structlog.contextvars.clear_contextvars()


@pytest.fixture(autouse=True, scope="session")
def _preinstalled_betterleaks_only() -> Iterator[None]:
    """
    Scan with the betterleaks an image installed (`/opt/fact/tools`, fact's sandbox) or CI did (`~/.fact/tools`), never a download.

    Network is localhost fakes only (the testing guide): a scan without either fails, saying how to install it.
    """
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(secrets, "_binary", _preinstalled_betterleaks)
        yield

"""
Root test setup: shared by every package's tests.

With `FACT_TEST_DATABASE_URL` set (a Postgres server URL whose user may create databases), `migrated_postgres` and
`empty_postgres` give each test a fresh database of its own, dropped after it; the core and API tests put it in
`FACT_DATABASE_URL` (their conftests), so they run on Postgres. Unset, both are None and the tests run on SQLite.
"""

import asyncio
import os
import uuid
from collections.abc import AsyncIterator

import asyncpg
import pytest
from fact.core.db import render
from fact.core.migrate import upgrade
from sqlalchemy import URL, make_url

# Tests read this checkout's fact.yaml, never one a developer's shell points `FACT_CONFIG` at: an outside file
# (the main checkout seen from a worktree, say) can carry keys this branch has removed or renamed.
os.environ.pop("FACT_CONFIG", None)

TEST_DATABASE_VAR = "FACT_TEST_DATABASE_URL"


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

"""
Async SQLAlchemy 2 setup: SQLite (aiosqlite) locally, Postgres (asyncpg) once hosted. Plain ORM: no repositories.

`Settings.database_url` set picks Postgres; unset, the database is the SQLite file `Settings.db_path`. URLs are
`URL` objects built with `URL.create`, never strings put together, so a path holding `?`, `#` or `%` stays a path.
"""

from pathlib import Path
from typing import Any

from fact.core.settings import Settings
from sqlalchemy import URL, CursorResult, MetaData, String, UpdateBase, event
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import DeclarativeBase, Session
from sqlalchemy.sql.compiler import SQLCompiler
from sqlalchemy.sql.functions import FunctionElement

# Explicit constraint names keep migrations predictable on both databases.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

POSTGRES_DRIVER = "postgresql+asyncpg"


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class byte_order(FunctionElement[str]):  # noqa: N801 (a SQL expression, named as SQLAlchemy names its own)
    """
    A text column to order by its bytes, the same on both databases: names starting with `_` (the system's) first.

    SQLite compares text by its bytes already; Postgres orders by the database's collation, which in a locale such
    as `en_US.UTF-8` skips punctuation, so `_acme` would sort as `acme`. `COLLATE "C"` orders by bytes there.
    """

    type = String()
    inherit_cache = True


@compiles(byte_order)
def _byte_order(element: byte_order, compiler: SQLCompiler, **kw: Any) -> str:  # noqa: ANN401
    return compiler.process(element.clauses, **kw)


@compiles(byte_order, "postgresql")
def _byte_order_postgres(element: byte_order, compiler: SQLCompiler, **kw: Any) -> str:  # noqa: ANN401
    return f'{compiler.process(element.clauses, **kw)} COLLATE "C"'


async def changed_rows(session: AsyncSession, statement: UpdateBase) -> int:
    """Run an UPDATE or a DELETE and return how many rows it changed; the caller commits."""
    result = await session.execute(statement)
    if not isinstance(result, CursorResult):  # `AsyncSession.execute` promises only a `Result`, which counts nothing
        msg = f"no row count from {statement}"
        raise TypeError(msg)
    return result.rowcount


async def roll_back(session: AsyncSession, *keep: Base) -> None:
    """Roll back, then read `keep` again: a rollback expires every row, and reading an expired one raises."""
    await session.rollback()
    for row in keep:
        await session.refresh(row)


def database_url(settings: Settings) -> URL:
    """Return the factory DB's URL: `settings.database_url` on Postgres (always with asyncpg), else the SQLite file."""
    if settings.database_url is None:
        return URL.create("sqlite+aiosqlite", database=settings.db_path.as_posix())
    url = make_url(settings.database_url.get_secret_value())
    if url.get_backend_name() != "postgresql":
        msg = f"database_url must be a Postgres URL, not {url.get_backend_name()}"
        raise ValueError(msg)
    return url.set(drivername=POSTGRES_DRIVER)


def render(url: URL | str) -> str:
    """`url` as a string with its password, escaped so that `make_url` reads it back the same (Alembic needs one)."""
    return url if isinstance(url, str) else url.render_as_string(hide_password=False)


def is_postgres(url: URL | str) -> bool:
    return make_url(url).get_backend_name() == "postgresql"


def _set_sqlite_pragmas(dbapi_connection: Any, _record: object) -> None:  # noqa: ANN401
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
    finally:
        cursor.close()


def ensure_db_dir(url: URL | str) -> None:
    """Create the folder of a SQLite file URL; SQLite won't, and a fresh checkout has no data dir."""
    parsed = make_url(url)
    if parsed.get_backend_name() != "sqlite":
        return
    database = parsed.database
    if database and database != ":memory:":
        Path(database).parent.mkdir(parents=True, exist_ok=True)


# The pooler gives the factory 15 connections in all (`docs/as-built/database.md`, Engine): the API's engine stays at 10,
# which leaves some for the foreman and a migration.
POSTGRES_POOL_SIZE, POSTGRES_MAX_OVERFLOW = 5, 5


def create_engine(url: URL | str) -> AsyncEngine:
    if is_postgres(url):
        # the pooler closes idle connections: check one before use rather than fail the request it serves
        return create_async_engine(
            url, pool_pre_ping=True, pool_size=POSTGRES_POOL_SIZE, max_overflow=POSTGRES_MAX_OVERFLOW
        )
    ensure_db_dir(url)
    engine = create_async_engine(url)
    event.listen(engine.sync_engine, "connect", _set_sqlite_pragmas)
    return engine


def session_factory(engine: AsyncEngine, sync_class: type[Session] = Session) -> async_sessionmaker[AsyncSession]:
    """Sessions on `engine`; `sync_class` is the `Session` subclass their events are listened on (the API's broker)."""
    return async_sessionmaker(engine, expire_on_commit=False, sync_session_class=sync_class)

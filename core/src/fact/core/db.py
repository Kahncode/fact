"""
Async SQLAlchemy 2 setup: SQLite (aiosqlite) locally, Postgres (asyncpg) once hosted. Plain ORM: no repositories.

`Settings.database_url` set picks Postgres; unset, the database is the SQLite file `Settings.db_path`. URLs are
`URL` objects built with `URL.create`, never strings put together, so a path holding `?`, `#` or `%` stays a path.
"""

from pathlib import Path
from typing import Any

from fact.core.settings import Settings
from sqlalchemy import URL, MetaData, event
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Session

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


def create_engine(url: URL | str) -> AsyncEngine:
    if is_postgres(url):
        # the pooler closes idle connections: check one before use rather than fail the request it serves
        return create_async_engine(url, pool_pre_ping=True)
    ensure_db_dir(url)
    engine = create_async_engine(url)
    event.listen(engine.sync_engine, "connect", _set_sqlite_pragmas)
    return engine


def session_factory(engine: AsyncEngine, sync_class: type[Session] = Session) -> async_sessionmaker[AsyncSession]:
    """Sessions on `engine`; `sync_class` is the `Session` subclass their events are listened on (the API's broker)."""
    return async_sessionmaker(engine, expire_on_commit=False, sync_session_class=sync_class)

import asyncio
import sys
from pathlib import Path

import pytest
from fact.core.db import create_engine, database_url, render, roll_back, session_factory
from fact.core.migrate import upgrade
from fact.core.settings import Settings
from fact.core.task_mirror_models import SyncLease
from sqlalchemy import URL, make_url, text


def _url(tmp_path: Path) -> URL:
    return database_url(Settings(data_dir=tmp_path, database_url=None))


def test_database_url_uses_db_path(tmp_path: Path) -> None:
    url = make_url(render(_url(tmp_path)))  # SQLAlchemy may escape the `:` of a Windows drive

    assert url.drivername == "sqlite+aiosqlite"
    assert url.database == (tmp_path / "fact.db").as_posix()


def test_a_data_dir_with_url_characters_gives_a_valid_sqlite_url(tmp_path: Path) -> None:
    data_dir = tmp_path / "a?b#c%d"

    url = make_url(render(_url(data_dir)))  # as Alembic reads it back

    assert url.database == (data_dir / "fact.db").as_posix()
    assert not url.query
    if sys.platform != "win32":  # Windows allows no `?` in a file name
        upgrade(_url(data_dir))
        assert (data_dir / "fact.db").exists()


def test_a_postgres_database_url_runs_on_asyncpg() -> None:
    secret = "p@ss/word"  # noqa: S105
    given = URL.create("postgresql", "fact", secret, "pooler.example.com", 5432, "postgres")
    settings = Settings(database_url=render(given))

    url = database_url(settings)

    assert url.drivername == "postgresql+asyncpg"
    assert (url.username, url.password, url.host, url.database) == ("fact", secret, "pooler.example.com", "postgres")


def test_database_url_refuses_another_database() -> None:
    with pytest.raises(ValueError, match="Postgres"):
        database_url(Settings(database_url="mysql://fact@localhost/fact"))


def test_upgrade_with_zero_migrations_creates_missing_data_dir(tmp_path: Path) -> None:
    data_dir = tmp_path / "not" / "yet"
    url = _url(data_dir)
    upgrade(url)
    upgrade(url)  # idempotent
    assert (data_dir / "fact.db").exists()


async def test_session_sets_pragmas(tmp_path: Path) -> None:
    engine = create_engine(_url(tmp_path))
    try:
        async with session_factory(engine)() as session:
            assert (await session.execute(text("PRAGMA foreign_keys"))).scalar_one() == 1
            assert (await session.execute(text("PRAGMA journal_mode"))).scalar_one() == "wal"
    finally:
        await engine.dispose()


async def test_roll_back_reads_the_kept_rows_again(tmp_path: Path) -> None:
    url = _url(tmp_path)
    await asyncio.to_thread(upgrade, url)
    engine = create_engine(url)
    try:
        async with session_factory(engine)() as session:
            row = SyncLease(name="daily", holder="kept")
            session.add(row)
            await session.commit()
            row.holder = "undone"
            await session.flush()

            await roll_back(session, row)

            assert (row.name, row.holder) == ("daily", "kept")
    finally:
        await engine.dispose()

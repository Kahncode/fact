"""The `no_factory_project` migration deletes `_factory` with its history, and moves its organization's projects."""

from datetime import UTC, datetime
from pathlib import Path

import sqlalchemy as sa
from fact.core.db import database_url, render
from fact.core.migrate import upgrade
from fact.core.settings import Settings

BEFORE = "e6a8c0d2f4b7"
NO_FACTORY = "c5e7a9b1d3f4"
NOW = datetime(2026, 12, 23, tzinfo=UTC)
OF_RUNS = ("run_outputs", "notifications", "upgrade_restarts", "lost_runs")


def _insert(conn: sa.Connection, table: str, **values: object) -> None:
    """Insert a row as the schema of `BEFORE` has it, the columns it requires filled in."""
    reflected = sa.Table(table, sa.MetaData(), autoload_with=conn)
    fill = {sa.DateTime: NOW, sa.String: "x", sa.Boolean: False}
    for column in reflected.columns:
        if column.nullable or column.primary_key or column.server_default is not None or column.name in values:
            continue
        values[column.name] = next((v for t, v in fill.items() if isinstance(column.type, t)), 0)
    if "dedupe_key" in reflected.columns:  # unique
        values["dedupe_key"] = f"{table}-{values['run_id']}"
    conn.execute(reflected.insert().values(**values))


def _seed(conn: sa.Connection) -> None:
    for id_, name in ((1, "_factory"), (2, "default")):
        _insert(conn, "organizations", id=id_, name=name)
    for id_, name, organization in ((1, "_factory", 1), (2, "local", 1), (3, "acme", 2)):
        _insert(conn, "projects", id=id_, name=name, home_repo=f"o/{name}", organization_id=organization)
        _insert(conn, "tasks", id=id_, key=f"fact:{name}/t", project=name)
        _insert(conn, "runs", id=f"r{id_}", workflow_id=f"w{id_}", project_id=id_, task_id=id_)
        _insert(conn, "steps", id=f"s{id_}", run_id=f"r{id_}")
        for table in OF_RUNS:
            _insert(conn, table, run_id=f"r{id_}")
        _insert(conn, "pool_audit_log", run_id=f"r{id_}", project_id=id_)
        _insert(conn, "repositories", project_id=id_, full_name=f"o/{name}")


def test_the_factory_project_goes_with_its_runs_and_every_other_project_keeps_its_own(tmp_path: Path) -> None:
    url = database_url(Settings(data_dir=tmp_path))
    upgrade(url, BEFORE)
    engine = sa.create_engine(render(url.set(drivername="sqlite")))
    sa.event.listen(engine, "connect", lambda dbapi, _: dbapi.execute("PRAGMA foreign_keys=ON"))
    try:
        with engine.begin() as conn:
            _seed(conn)

        upgrade(url, NO_FACTORY)

        with engine.connect() as conn:
            projects = conn.execute(
                sa.text(
                    "SELECT p.name, o.name, p.internal FROM projects p "
                    "JOIN organizations o ON o.id = p.organization_id ORDER BY p.id"
                )
            ).all()
            assert [tuple(row) for row in projects] == [("local", "default", 1), ("acme", "default", 0)]
            assert conn.execute(sa.text("SELECT name FROM organizations")).all() == [("default",)]
            for table in ("steps", "pool_audit_log", *OF_RUNS):
                left = conn.execute(sa.text(f"SELECT run_id FROM {table} ORDER BY run_id")).all()  # noqa: S608
                assert left == [("r2",), ("r3",)], table
            assert conn.execute(sa.text("PRAGMA foreign_key_check")).all() == []
    finally:
        engine.dispose()

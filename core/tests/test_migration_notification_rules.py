"""The `notification_rules` migration: existing runs started by a person, notifications get a severity and project."""

from pathlib import Path

import sqlalchemy as sa
from alembic import command
from fact.core.db import database_url, render
from fact.core.migrate import alembic_config, upgrade
from fact.core.settings import Settings
from renamed_columns import NOTIFICATION_TYPE

BEFORE = "a4781e504925"  # pragma: allowlist secret
RULES = "e8b3c5d27f19"  # pragma: allowlist secret

PROJECT = {"id": 1, "name": "fact", "home_repo": "Kahncode/fact", "created_at": "2026-11-28"}
RUN = {
    "id": "r1",
    "workflow_id": "run-1",
    "project_id": 1,
    "task_key": "t",
    "workflow_type": "w",
    "status": "finished",
    "trigger": "scheduler",
    "created_at": "2026-11-28",
    "machine_seconds": 0,
    "human_wait_seconds": 0,
    "tokens_in": 0,
    "tokens_out": 0,
    "cost_usd": 0,
    "human_touches": 0,
}


def _notification(key: str, notification_type: str, run_id: str | None = "r1") -> dict[str, object]:
    return {
        "run_id": run_id,
        NOTIFICATION_TYPE: notification_type,
        "title": key,
        "body": "",
        "created_at": "2026-11-28",
        "dedupe_key": key,
    }


NOTIFICATIONS = [
    _notification("a", "gate_waiting"),
    _notification("b", "run_failed"),
    _notification("c", "run_finished"),
    _notification("d", "error", run_id=None),
]


def _table(name: str, row: dict[str, object]) -> sa.TableClause:
    return sa.table(name, *(sa.column(key) for key in row))


def _run_sql(sync_url: str, sql: str) -> list[tuple[object, ...]]:
    engine = sa.create_engine(sync_url)
    try:
        with engine.connect() as conn:
            return [tuple(row) for row in conn.execute(sa.text(sql))]
    finally:
        engine.dispose()


def _seed(sync_url: str) -> None:
    engine = sa.create_engine(sync_url)
    try:
        with engine.begin() as conn:
            conn.execute(_table("projects", PROJECT).insert().values(PROJECT))
            conn.execute(_table("runs", RUN).insert().values(RUN))
            conn.execute(_table("notifications", NOTIFICATIONS[0]).insert(), NOTIFICATIONS)
    finally:
        engine.dispose()


def test_notification_rules_upgrade_and_downgrade(tmp_path: Path) -> None:
    url = database_url(Settings(data_dir=tmp_path))
    sync_url = render(url.set(drivername="sqlite"))
    upgrade(url, BEFORE)
    _seed(sync_url)

    upgrade(url, RULES)
    assert _run_sql(sync_url, "SELECT started_by FROM runs") == [("person",)]  # the default, whatever its trigger
    notifications = _run_sql(sync_url, "SELECT dedupe_key, severity, project_id FROM notifications ORDER BY 1")
    assert notifications == [("a", "warning", 1), ("b", "error", 1), ("c", "info", 1), ("d", "error", None)]

    command.downgrade(alembic_config(url), BEFORE)
    assert _run_sql(sync_url, "SELECT count(*) FROM notifications") == [(4,)]

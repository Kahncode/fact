"""The `run_slots` migration gives a slot to each run still going at the upgrade, and none to a finished one."""

from datetime import UTC, datetime
from pathlib import Path

import sqlalchemy as sa
from fact.core.db import database_url, render
from fact.core.migrate import upgrade
from fact.core.settings import Settings

BEFORE = "b9d1f3a5c7e9"  # pragma: allowlist secret
RUN_SLOTS = "c0e2f4a6b8d1"  # pragma: allowlist secret

# Plain tables with only the columns this test touches: the ORM models follow the newest schema, not this revision's.
RUNS = sa.table(
    "runs",
    sa.column("id", sa.String),
    sa.column("workflow_id", sa.String),
    sa.column("project_id", sa.Integer),
    sa.column("task_key", sa.String),
    sa.column("workflow_type", sa.String),
    sa.column("status", sa.String),
    sa.column("created_at", sa.DateTime),
    sa.column("machine_seconds", sa.Float),
    sa.column("human_wait_seconds", sa.Float),
    sa.column("tokens_in", sa.Integer),
    sa.column("tokens_out", sa.Integer),
    sa.column("cost_usd", sa.Numeric),
    sa.column("human_touches", sa.Integer),
)
PROJECTS = sa.table(
    "projects",
    sa.column("id", sa.Integer),
    sa.column("name", sa.String),
    sa.column("home_repo", sa.String),
    sa.column("created_at", sa.DateTime),
)
STATUSES = ["queued", "running", "waiting", "finished"]


def _run(status: str) -> dict[str, object]:
    return {
        "id": status,
        "workflow_id": f"run-{status}",
        "project_id": 1,
        "task_key": status,
        "workflow_type": "w",
        "status": status,
        "created_at": datetime.now(UTC),
        "machine_seconds": 0,
        "human_wait_seconds": 0,
        "tokens_in": 0,
        "tokens_out": 0,
        "cost_usd": 0,
        "human_touches": 0,
    }


def test_runs_going_at_the_upgrade_hold_their_slot(tmp_path: Path) -> None:
    url = database_url(Settings(data_dir=tmp_path))
    sync_url = render(url.set(drivername="sqlite"))
    upgrade(url, BEFORE)
    engine = sa.create_engine(sync_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                PROJECTS.insert().values(id=1, name="fact", home_repo="Kahncode/fact", created_at=datetime.now(UTC))
            )
            conn.execute(RUNS.insert(), [_run(status) for status in STATUSES])

        upgrade(url, RUN_SLOTS)

        with engine.connect() as conn:
            held = dict(conn.execute(sa.text("SELECT status, holds_slot FROM runs")).all())
    finally:
        engine.dispose()
    assert held == {"queued": True, "running": True, "waiting": True, "finished": False}

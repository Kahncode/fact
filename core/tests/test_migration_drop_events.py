"""The `drop_events` migration drops the unused `events` table; its downgrade creates it again, indexes included."""

from pathlib import Path

import sqlalchemy as sa
from alembic import command
from fact.core.db import database_url
from fact.core.migrate import alembic_config, upgrade
from fact.core.settings import Settings

BEFORE = "d6a2b8c04e17"  # pragma: allowlist secret
DROP_EVENTS = "e7b3c9d15f28"  # pragma: allowlist secret


def test_drop_events_upgrade_and_downgrade(tmp_path: Path) -> None:
    url = database_url(Settings(data_dir=tmp_path))
    engine = sa.create_engine(url.replace("sqlite+aiosqlite", "sqlite"))
    try:
        upgrade(url, DROP_EVENTS)
        assert "events" not in sa.inspect(engine).get_table_names()

        command.downgrade(alembic_config(url), BEFORE)
        inspector = sa.inspect(engine)
        assert {c["name"] for c in inspector.get_columns("events")} == {
            "id",
            "run_id",
            "step_id",
            "type",
            "at",
            "payload",
        }
        assert {i["name"] for i in inspector.get_indexes("events")} == {"ix_events_run_id", "ix_events_step_id"}
    finally:
        engine.dispose()

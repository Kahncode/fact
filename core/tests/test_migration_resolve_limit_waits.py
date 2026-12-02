"""The `resolve_limit_waits` migration resolves the open notifications of the removed usage-limit type, only those."""

from pathlib import Path

import sqlalchemy as sa
from fact.core.db import database_url, render
from fact.core.migrate import upgrade
from fact.core.settings import Settings
from renamed_columns import NOTIFICATION_TYPE

BEFORE = "c7e9a1b3d5f8"  # pragma: allowlist secret
RESOLVE = "b7d9f1a3c5e8"  # pragma: allowlist secret


REMOVED = "usage_wait"  # the notification type the migration no longer has

NOTIFICATIONS = sa.table(
    "notifications",
    sa.column(NOTIFICATION_TYPE, sa.String),
    sa.column("title", sa.String),
    sa.column("body", sa.String),
    sa.column("created_at", sa.String),
    sa.column("resolved_at", sa.String),
    sa.column("dedupe_key", sa.String),
)


def _notification(key: str, notification_type: str, resolved_at: str | None = None) -> dict[str, object]:
    return {
        NOTIFICATION_TYPE: notification_type,
        "title": key,
        "body": "",
        "created_at": "2026-12-01",
        "resolved_at": resolved_at,
        "dedupe_key": key,
    }


def test_open_limit_waits_are_resolved_and_nothing_else(tmp_path: Path) -> None:
    url = database_url(Settings(data_dir=tmp_path))
    sync_url = render(url.set(drivername="sqlite"))
    upgrade(url, BEFORE)
    engine = sa.create_engine(sync_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                NOTIFICATIONS.insert(),
                [
                    _notification("open-wait", REMOVED),
                    _notification("old-wait", REMOVED, resolved_at="2026-12-01 10:00:00"),
                    _notification("gate", "gate_waiting"),
                ],
            )

        upgrade(url, RESOLVE)

        with engine.connect() as conn:
            rows = dict(conn.execute(sa.text("SELECT dedupe_key, resolved_at FROM notifications")).all())
    finally:
        engine.dispose()
    assert rows["open-wait"] is not None
    assert str(rows["old-wait"]).startswith("2026-12-01 10:00:00")  # kept, not stamped again
    assert rows["gate"] is None

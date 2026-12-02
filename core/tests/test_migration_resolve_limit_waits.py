"""The `resolve_limit_waits` migration resolves the open notifications of the removed usage-limit kind, only those."""

import importlib.util
from pathlib import Path

import sqlalchemy as sa
from fact.core.db import database_url, render
from fact.core.migrate import upgrade
from fact.core.settings import Settings

BEFORE = "a6c8e0f2b4d7"  # pragma: allowlist secret
RESOLVE = "b7d9f1a3c5e8"  # pragma: allowlist secret
VERSIONS = Path(__file__).resolve().parents[1] / "migrations" / "versions"
MIGRATION = VERSIONS / "20261202_0900_b7d9f1a3c5e8_resolve_limit_waits.py"


def _removed_kind() -> str:
    spec = importlib.util.spec_from_file_location("resolve_limit_waits", MIGRATION)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.KIND


REMOVED = _removed_kind()

NOTIFICATIONS = sa.table(
    "notifications",
    sa.column("kind", sa.String),
    sa.column("title", sa.String),
    sa.column("body", sa.String),
    sa.column("created_at", sa.String),
    sa.column("resolved_at", sa.String),
    sa.column("dedupe_key", sa.String),
)


def _notification(key: str, kind: str, resolved_at: str | None = None) -> dict[str, object]:
    return {
        "kind": kind,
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

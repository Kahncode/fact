"""
resolve limit waits: resolve the open `usage_wait` notifications, a kind this version no longer has.

A run waiting on the usage limit at the upgrade is stopped by it (`API_COMPAT` moved), and nothing resolves a
`usage_wait` any more; the UI treats an unknown kind as one that asks a person, so a leftover would stay on Home's
Needs you list. Data only, additive: an older generation still running never reads one.

Revision ID: b7d9f1a3c5e8
Revises: c7e9a1b3d5f8
Create Date: 2026-12-02 09:00:00.000000
"""

from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "b7d9f1a3c5e8"  # pragma: allowlist secret
down_revision: str | None = "c7e9a1b3d5f8"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

KIND = "usage_wait"  # the removed kind


def upgrade() -> None:
    notifications = sa.table(
        "notifications",
        sa.column("kind", sa.String),
        sa.column("resolved_at", sa.DateTime(timezone=True)),
    )
    op.execute(
        notifications.update()
        .where(notifications.c.kind == KIND, notifications.c.resolved_at.is_(None))
        .values(resolved_at=datetime.now(UTC))
    )


def downgrade() -> None:
    pass  # which ones were open is not kept; resolving them again is harmless

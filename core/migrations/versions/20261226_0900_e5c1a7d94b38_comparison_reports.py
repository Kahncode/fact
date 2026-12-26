"""
comparison reports: an analysis may be asked of a comparison (`fact.core.analysis_models`).

A comparison finished before this has no request, so none is analysed by itself: a person may ask.

Additive: a nullable column, and one index split in two (an experiment has one waiting request, and so has a comparison).

Revision ID: e5c1a7d94b38
Revises: d3a6f8b1c9e5
Create Date: 2026-12-26 09:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e5c1a7d94b38"
down_revision: str | None = "d3a6f8b1c9e5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OF_EXPERIMENT = "run_id IS NULL AND comparison_id IS NULL"
OF_COMPARISON = "run_id IS NULL AND comparison_id IS NOT NULL"


def _waiting_index(name: str, columns: list[str], where: str) -> None:
    condition = sa.text(where)
    op.create_index(name, "analysis_requests", columns, unique=True, sqlite_where=condition, postgresql_where=condition)


def upgrade() -> None:
    op.drop_index("uq_analysis_requests_waiting", table_name="analysis_requests")
    with op.batch_alter_table("analysis_requests", schema=None) as batch:
        batch.add_column(
            sa.Column(
                "comparison_id",
                sa.Integer(),
                sa.ForeignKey("comparisons.id", name="fk_analysis_requests_comparison_id_comparisons"),
                nullable=True,
            )
        )
    _waiting_index("uq_analysis_requests_waiting", ["project_id", "experiment"], OF_EXPERIMENT)
    _waiting_index("uq_analysis_requests_comparison_waiting", ["comparison_id"], OF_COMPARISON)


def downgrade() -> None:
    op.drop_index("uq_analysis_requests_comparison_waiting", table_name="analysis_requests")
    op.drop_index("uq_analysis_requests_waiting", table_name="analysis_requests")
    op.execute("DELETE FROM analysis_requests WHERE comparison_id IS NOT NULL")
    with op.batch_alter_table("analysis_requests", schema=None) as batch:
        batch.drop_column("comparison_id")
    _waiting_index("uq_analysis_requests_waiting", ["project_id", "experiment"], "run_id IS NULL")

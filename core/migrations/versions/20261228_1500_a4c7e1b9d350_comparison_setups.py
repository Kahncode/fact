"""
comparison setups: a comparison holds its setups, each a variant on a pool, and its reference; a run may keep to a pool.

Additive: `comparisons.pools` and `comparisons.reference`, each with a server default, and the nullable
`runs.kept_pool`. The comparisons there are keep their results and their reports: the default joins their variants, as
the last setup and the reference, each setup on the pool most of the comparison's runs used.

Revision ID: a4c7e1b9d350
Revises: a4d8c2e6f1b3
Create Date: 2026-12-28 15:00:00.000000
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

revision: str = "a4c7e1b9d350"
down_revision: str | None = "a4d8c2e6f1b3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COMPARISONS = sa.table(
    "comparisons",
    *(sa.column(name, sa.Integer) for name in ("id", "project_id", "reference")),
    *(sa.column(name, sa.JSON) for name in ("variants", "pools")),
)
BENCHMARK_RUNS = sa.table("benchmark_runs", sa.column("run_id", sa.String), sa.column("comparison_id", sa.Integer))
RUNS = sa.table("runs", sa.column("id", sa.String), sa.column("project_id", sa.Integer), sa.column("pool", sa.String))
OUTPUTS = sa.table("run_outputs", sa.column("id", sa.Integer), sa.column("key", sa.String), sa.column("data", sa.JSON))


def upgrade() -> None:
    op.add_column("comparisons", sa.Column("pools", sa.JSON(), server_default="[]", nullable=False))
    op.add_column("comparisons", sa.Column("reference", sa.Integer(), server_default="0", nullable=False))
    op.add_column("runs", sa.Column("kept_pool", sa.String(length=200), nullable=True))
    bind = op.get_bind()
    for row in bind.execute(sa.select(COMPARISONS)).all():
        variants = [*row.variants, "default"]
        pools = [_pool(bind, row)] * len(variants)
        values = {"variants": variants, "pools": pools, "reference": len(variants) - 1}
        bind.execute(sa.update(COMPARISONS).where(COMPARISONS.c.id == row.id).values(**values))
    for row in bind.execute(sa.select(OUTPUTS).where(OUTPUTS.c.key == "report")).all():
        if row.data and "best_variant" in row.data:  # a comparison's: an experiment's names none
            bind.execute(sa.update(OUTPUTS).where(OUTPUTS.c.id == row.id).values(data=_of_setups(row.data)))


def _pool(bind: sa.Connection, comparison: Any) -> str:  # noqa: ANN401 - a row
    """Return the pool most of the comparison's runs used, else most of its project's; "" with none."""
    used = sa.select(RUNS.c.pool).where(RUNS.c.pool.is_not(None)).group_by(RUNS.c.pool).order_by(sa.func.count().desc())
    started = sa.select(BENCHMARK_RUNS.c.run_id).where(BENCHMARK_RUNS.c.comparison_id == comparison.id)
    for where in (RUNS.c.id.in_(started), RUNS.c.project_id == comparison.project_id):
        if (pool := bind.scalar(used.where(where).limit(1))) is not None:
            return pool
    return ""


def _of_setups(report: dict[str, Any]) -> dict[str, Any]:
    """Return a comparison's stored report with its setups named as such."""
    kept = {name: value for name, value in report.items() if name != "best_variant"}
    ranking = [{"setup": each["variant"], "reason": each["reason"]} for each in report["ranking"]]
    return {**kept, "best_setup": report["best_variant"], "ranking": ranking}


def downgrade() -> None:
    op.drop_column("runs", "kept_pool")
    op.drop_column("comparisons", "reference")
    op.drop_column("comparisons", "pools")

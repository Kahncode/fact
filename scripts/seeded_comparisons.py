"""
The seeded API's comparisons of `demo` (`scripts/seeded_improve.py`): one per state its fake Temporal can keep.

They add no run: a comparison finds its runs by what they ran (`fact.api.comparison_runs`), so each reads those of the
finished one, made four months back. In the order they started: the finished one of `verify_tool`, whose second task
was left out and whose runs are too few to conclude; one of the ended `session_labels`, ended early; one stopped with
runs left; and one waiting for its first run, which the hand-written benchmark task says it is in. None is running,
which needs a run going.
"""

from datetime import UTC, datetime, timedelta

from fact.api.benchmark_fills import record_current
from fact.api.comparison_steps import UNREACHED
from fact.core.comparisons import Comparison, ComparisonEnding, ComparisonTask
from fact.core.models import Project
from sqlalchemy.ext.asyncio import AsyncSession

WAITED = timedelta(minutes=40)


async def seed_comparisons(
    session: AsyncSession, project: Project, finished: Comparison, copied: str, written: str
) -> None:
    """Write the other comparisons beside `finished`, over the `copied` benchmark task and the hand-`written` one."""
    await record_current(session, project, finished.config_version, finished.fact_version)  # a comparison needs one
    session.add(ComparisonTask(comparison_id=finished.id, task_key=written, left_out=UNREACHED))
    later = finished.started_at + timedelta(days=2)
    same = {
        "project_id": project.id,
        "scorers": finished.scorers,
        "config_version": finished.config_version,
        "fact_version": finished.fact_version,
    }
    early = Comparison(
        **same,
        experiment="session_labels",
        variants=["labeled", "default"],
        pools=finished.pools,
        reference=1,
        runs_each=2,
        started_at=later,
        ended_at=later + timedelta(hours=2),
        ending=ComparisonEnding.ENDED_EARLY,
        end_reason="The project no longer declares the experiment session_labels.",
    )
    stopped = Comparison(
        **same,
        experiment=finished.experiment,
        variants=finished.variants,
        pools=finished.pools,
        reference=finished.reference,
        runs_each=3,
        started_at=later + timedelta(days=1),
        ended_at=later + timedelta(days=1, hours=3),
        ending=ComparisonEnding.STOPPED,
    )
    waiting = Comparison(
        **same,
        experiment=finished.experiment,
        variants=finished.variants,
        pools=finished.pools,
        reference=finished.reference,
        runs_each=3,
        started_at=datetime.now(UTC) - WAITED,
    )
    for row, tasks in ((early, [copied]), (stopped, [copied, written]), (waiting, [written])):
        session.add(row)
        await session.flush()  # one at a time: the list is by id, the newest first
        session.add_all([ComparisonTask(comparison_id=row.id, task_key=key) for key in tasks])

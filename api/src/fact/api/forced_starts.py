"""
The variant a start forces on its run (`docs/spec/experiments.md`, Run on a task; `fact.core.benchmarks.Forced`).

Three starts force one: a comparison's benchmark run, its variant; Run on a task, the variant a person picked
(`fact.api.routers.experiment_runs`); and fact's own restart of a forced run (`RunStart.restart_of`: a lost run, a
breaking upgrade, the drain limit), which forces the variant again, so the restart does not silently become
a run of the default. A restart whose project no longer declares that variant is assigned as any run, never refused.
Every other start is assigned afresh by the probabilities, a task's next run after a forced one included. A benchmark
run is never assigned by them: it takes the default of every experiment but the one its comparison forces, if any.

The first two may also keep their run to one pool (`runs.kept_pool`), and a restart keeps the pool as it does the
variant, unless the project no longer declares it.
"""

from dataclasses import replace

from fact.api.dry_start import BenchmarkStart, forcing
from fact.api.run_start import FoundTask
from fact.core.benchmarks import Forced
from fact.core.experiments import DEFAULT_VARIANT
from fact.core.models import Project, Run
from fact.core.pools import find_pool
from fact.core.project_config import ProjectConfig, project_pools
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def with_forced(  # noqa: PLR0913 - the start's options
    session: AsyncSession,
    found: FoundTask,
    *,
    forced: Forced | None,
    benchmark: BenchmarkStart | None,
    restart_of: str | None,
    kept_pool: str | None = None,
) -> FoundTask:
    """
    Return the task as its start assigns experiments: a benchmark's or not, any variant forced; 409 if undeclared.

    With it, the one pool its run keeps to.
    """
    found = replace(found, kept_pool=kept_pool)
    if benchmark is not None:
        return forcing(replace(found, benchmark=True), benchmark.forced)
    if forced is not None:
        return forcing(found, forced)
    if restart_of is None:
        return found
    again, pool = await _kept_of(session, found, restart_of)
    if again is not None and declares(found.config, again):
        found = replace(found, forced=again)
    declared = pool is not None and find_pool(project_pools(found.ref.name, found.config), pool) is not None
    return replace(found, kept_pool=pool) if declared else found


async def _kept_of(session: AsyncSession, found: FoundTask, run_id: str) -> tuple[Forced | None, str | None]:
    """Return the variant forced on the run a restart starts again, and its kept pool; 422 for a run of another task."""
    query = (
        select(Run.task_key, Run.forced_experiment, Run.forced_variant, Run.kept_pool)
        .join(Project, Project.id == Run.project_id)
        .where(Run.id == run_id, Project.name == found.ref.name)
    )
    row = (await session.execute(query)).first()
    if row is None or row.task_key != found.check.task.key:
        detail = f"{run_id} is not a run of {found.check.task.key} in {found.ref.name}: it cannot be started again"
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail)
    return Forced.of(row.forced_experiment, row.forced_variant), row.kept_pool


def declares(config: ProjectConfig, forced: Forced) -> bool:
    """Whether the project's config declares the forced variant (the default of an experiment it declares too)."""
    experiment = config.experiments.get(forced.experiment)
    return experiment is not None and (forced.variant == DEFAULT_VARIANT or forced.variant in experiment.variants)

"""
What a comparison's analysis run reads (`fact.core.comparison_data.ComparisonData`), for `GET .../comparison`.

The same numbers as the comparison's page (`fact.api.comparison_reads`), with the tasks left out and why, each run that
counts and ended with what it measured, how many each scorer left without a score, and the end of a few runs' transcripts
of each arm, as an experiment's analysis gets them.
"""

from fact.api.comparison_reads import comparison_out, measured_runs
from fact.api.comparison_results import MeasuredRun
from fact.api.comparison_runs import CountedRun, counted_runs, scope_by_id
from fact.api.experiments import declared, sampled_transcripts, unscored_runs
from fact.api.projects import ref_of
from fact.core.artifacts import ArtifactStore
from fact.core.comparison_data import ComparisonData, TaskResults
from fact.core.comparisons import Comparison
from fact.core.experiment_stats import ArmRun
from fact.core.models import Project
from fact.core.settings import Settings
from sqlalchemy.ext.asyncio import AsyncSession


def _arm_run(run: CountedRun, measured: MeasuredRun) -> ArmRun:
    figures = {"machine_seconds": measured.machine_seconds}
    if measured.cost_usd is not None:
        figures["cost_usd"] = measured.cost_usd
    return ArmRun(
        run_id=run.run_id,
        variant=run.arm,
        task_key=run.task_key,
        outcome=run.outcome,
        measures=figures,
        scores=measured.scores,
    )


async def comparison_data(
    settings: Settings, session: AsyncSession, project: Project, row: Comparison, store: ArtifactStore | None
) -> ComparisonData:
    """Return everything the comparison's analysis reads; no transcript without a `store` (a results chat's context)."""
    read = await comparison_out(settings, session, project, row)
    counted = [run for run in await counted_runs(session, [await scope_by_id(session, row.id)]) if run.ended]
    runs = [_arm_run(*each) for each in zip(counted, await measured_runs(session, counted), strict=True)]
    config = (await declared(settings, ref_of(project)) or {}).get(row.experiment) if row.experiment else None
    variants = config.variants if config is not None else {}
    return ComparisonData(
        project=project.name,
        comparison=row.id,
        experiment=row.experiment or None,
        description=config.description if config is not None else "",
        declared=not row.experiment or config is not None,
        setups=read.setups,
        reference=read.reference,
        payloads={name: variants[name].payload for name in dict.fromkeys(row.variants) if name in variants},
        ending=row.ending or "",
        end_reason=row.end_reason,
        runs_each=row.runs_each,
        too_few_runs=read.too_few_runs,
        machines={each.setup: each.machine for each in read.machines},
        scorers=row.scorers,
        unscored=await unscored_runs(session, row.scorers, [run.run_id for run in runs]),
        results=read.results,
        tasks=[
            TaskResults(key=task.key, title=task.title, left_out=task.left_out, results=task.results)
            for task in read.task_results
        ],
        runs=runs,
        transcripts=await sampled_transcripts(session, store, runs) if store is not None else [],
    )

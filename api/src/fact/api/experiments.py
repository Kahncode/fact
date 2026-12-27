"""
A project's experiments, read from state (`docs/spec/experiments.md`, Experiments).

An experiment is *declared* while the project's `.fact/project.yaml` has it (`declared`, read as every config the API
reads, `fact.api.pools.project_config`); one that ended keeps its history in its runs' exposures (`run_exposures`), so
a project's experiments are both. What an analysis or the Experiments view reads of one (`experiment_data`): its
exposed runs, the live ones that ended (never a dry, a scoring or a forced run), each with its arm, the stage it was exposed at,
its task's work type and complexity, its built-in measures and the latest value of each of its scores
(`fact.core.experiment_stats.ArmRun`), and the arms' estimates; with `transcripts`, the end of the last agent step's
transcript of a few runs of each arm, picked by a hash of the run (the same every time), cut with a notice.
"""

import asyncio
from collections.abc import Sequence

from fact.api.pools import project_config
from fact.api.project_home import HomeError
from fact.core.artifacts import ArtifactStore
from fact.core.config_files import ConfigError
from fact.core.enums import RunOutcome, RunStatus, RunTrigger
from fact.core.experiment_stats import ArmRun, ExperimentData, TranscriptSample, arms
from fact.core.experiments import ExperimentConfig, bucket
from fact.core.exposures import RunExposure
from fact.core.logging import get_logger
from fact.core.models import Project, Run, RunScore, Step
from fact.core.payload_text import cut_text
from fact.core.settings import Settings
from fact.core.settings_sections import ProjectRef
from fact.core.task_mirror_models import MirroredTask
from fact.core.text_artifacts import text_tail
from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)

SAMPLED_PER_ARM = 3  # transcripts read per arm
TRANSCRIPT_MAX_BYTES = 12_000  # the end of each, cut with a notice


async def declared(settings: Settings, ref: ProjectRef) -> dict[str, ExperimentConfig] | None:
    """Return the experiments the project's config declares; None when it cannot be read."""
    try:
        return dict((await project_config(settings, ref)).experiments)
    except (HomeError, ConfigError) as exc:
        log.info("experiments_config_unread", project=ref.name, error=str(exc))
        return None


async def exposed_names(session: AsyncSession, project: Project) -> list[str]:
    """Return the experiments any run of the project was exposed to, by name."""
    query = (
        select(RunExposure.experiment)
        .join(Run, Run.id == RunExposure.run_id)
        .where(Run.project_id == project.id)
        .distinct()
    )
    return sorted(await session.scalars(query))


def ended_exposed(project: Project, name: str) -> list[ColumnElement[bool]]:
    """Match the project's live runs that were exposed to experiment `name` and ended (joined with `RunExposure`)."""
    return [
        Run.project_id == project.id,
        RunExposure.experiment == name,
        Run.status == RunStatus.FINISHED,
        Run.ended_at.is_not(None),
        Run.dry.is_(False),
        Run.trigger != RunTrigger.SCORE,
        Run.forced_experiment.is_(None),  # a person picked its task (Run on a task): it would bias the arms
    ]


async def exposed_runs(session: AsyncSession, project: Project, name: str) -> list[ArmRun]:
    """Return the project's live runs that were exposed to experiment `name` and ended, oldest ended first."""
    query = (
        select(Run, RunExposure, MirroredTask.work_type)
        .join(RunExposure, RunExposure.run_id == Run.id)
        .outerjoin(MirroredTask, MirroredTask.id == Run.task_id)
        .where(*ended_exposed(project, name))
        .order_by(Run.ended_at, Run.id)
    )
    rows = (await session.execute(query)).all()
    ids = [run.id for run, _, _ in rows]
    steps = await _step_counts(session, ids)
    scores = await latest_scores(session, ids)
    return [
        ArmRun(
            run_id=run.id,
            variant=exposure.variant,
            stage=exposure.stage,
            task_key=run.task_key,
            work_type=work_type,
            complexity=run.complexity,
            outcome=run.outcome,
            measures=_measures(run, *steps.get(run.id, (0, 0))),
            scores=scores.get(run.id, {}),
        )
        for run, exposure, work_type in rows
    ]


def _measures(run: Run, turns: int, steps: int) -> dict[str, float]:
    found = {
        "cost_usd": float(run.cost_usd),
        "machine_seconds": run.machine_seconds,
        "human_wait_seconds": run.human_wait_seconds,
        "human_touches": float(run.human_touches),
        "turns": float(turns),
        "steps": float(steps),
        "succeeded": 1.0 if run.outcome == RunOutcome.SUCCEEDED else 0.0,
    }
    if run.started_at is not None and run.ended_at is not None:
        found["wall_seconds"] = (run.ended_at - run.started_at).total_seconds()
    return found


async def _step_counts(session: AsyncSession, run_ids: Sequence[str]) -> dict[str, tuple[int, int]]:
    """Each run's agent turns and step attempts."""
    query = (
        select(Step.run_id, func.coalesce(func.sum(Step.turns), 0), func.count(Step.id))
        .where(Step.run_id.in_(run_ids))
        .group_by(Step.run_id)
    )
    return {run_id: (int(turns), int(count)) for run_id, turns, count in await session.execute(query)}


async def latest_scores(session: AsyncSession, run_ids: Sequence[str]) -> dict[str, dict[str, float]]:
    """Each run's scores by name, the latest recorded of each."""
    query = select(RunScore).where(RunScore.run_id.in_(run_ids)).order_by(RunScore.recorded_at, RunScore.id)
    found: dict[str, dict[str, float]] = {}
    for score in await session.scalars(query):
        found.setdefault(score.run_id, {})[score.name] = score.value
    return found


async def unscored_runs(session: AsyncSession, scorers: Sequence[str], run_ids: Sequence[str]) -> dict[str, int]:
    """How many of the runs each scorer never scored."""
    query = (
        select(RunScore.scorer, func.count(RunScore.run_id.distinct()))
        .where(RunScore.run_id.in_(run_ids), RunScore.scorer.in_(scorers))
        .group_by(RunScore.scorer)
    )
    scored = dict((await session.execute(query)).all())
    return {name: len(run_ids) - scored.get(name, 0) for name in scorers}


async def experiment_data(  # noqa: PLR0913 - the experiment and where to read it
    session: AsyncSession,
    project: Project,
    name: str,
    config: ExperimentConfig | None,
    *,
    store: ArtifactStore | None = None,
    declared_now: bool = True,
) -> ExperimentData:
    """Return what the experiment's analysis reads; with `store`, the sampled transcripts and the runs without a score too."""
    runs = await exposed_runs(session, project, name)
    variants = {variant: each.probability for variant, each in (config.variants.items() if config else ())}
    transcripts = await sampled_transcripts(session, store, runs) if store is not None else []
    scorers = list(config.scorers) if config else []
    unscored = await unscored_runs(session, scorers, [run.run_id for run in runs]) if store is not None else {}
    return ExperimentData(
        project=project.name,
        experiment=name,
        description=config.description if config else "",
        declared=config is not None and declared_now,
        variants=variants,
        scorers=scorers,
        unscored=unscored,
        arms=arms(variants, runs),
        runs=runs,
        transcripts=transcripts,
    )


async def sampled_transcripts(
    session: AsyncSession, store: ArtifactStore, runs: Sequence[ArmRun]
) -> list[TranscriptSample]:
    """Return the end of the last agent transcript of up to `SAMPLED_PER_ARM` runs of each arm, by a stable hash."""
    picked: list[ArmRun] = []
    for variant in dict.fromkeys(run.variant for run in runs):
        arm = sorted((r for r in runs if r.variant == variant), key=lambda r: bucket("transcripts", r.run_id))
        picked += arm[:SAMPLED_PER_ARM]
    found: list[TranscriptSample] = []
    for run in picked:
        query = (
            select(Step.stage_id, Step.transcript_ref)
            .where(Step.run_id == run.run_id, Step.transcript_ref.is_not(None))
            .order_by(Step.ended_at.desc(), Step.id.desc())
            .limit(1)
        )
        last = (await session.execute(query)).first()
        if last is None:
            continue
        text = await transcript_end(store, last.transcript_ref, TRANSCRIPT_MAX_BYTES)
        if text is not None:
            found.append(TranscriptSample(run_id=run.run_id, variant=run.variant, stage_id=last.stage_id, text=text))
    return found


async def transcript_end(store: ArtifactStore, key: str, max_bytes: int) -> str | None:
    """Return the end of artifact `key`, cut to `max_bytes` with a notice naming it; None when unreadable or gone."""
    try:
        data, size = await asyncio.to_thread(text_tail, store, key, max_bytes)
    except (OSError, KeyError, ValueError) as exc:
        log.info("experiment_transcript_unread", key=key, error=str(exc))
        return None
    if size == 0:  # deleted with its run's files (`fact.api.sync.run_files`): a missing file has no bytes
        return None
    return cut_text(data.decode("utf-8", errors="replace"), max_bytes, tail=True, whole=key, total=size)

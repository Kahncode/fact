"""
The seeded API's Improve tab of `demo` (`scripts/seeded_api.py`): benchmark tasks with their points, experiments and scorers.

Written straight in the database, as the worker and the runners would leave them (nothing here has a route that writes
it whole): fact's stock scorers `code_quality` and `diff_shape` with their scorer tasks (`keep_scorers`) and one scoring
run; two benchmark tasks (one copied from `gh:example/demo#1`, one written by hand, without a point), the first with a
timeline of four points over two config versions, two fact versions and a harness upgrade, and a finished comparison of
`verify_tool`'s variant beside the default (the other comparisons: `seeded_comparisons`), each point's dry runs with an agent step, their runtime versions and a `code_quality` score;
`demo`'s finished live runs exposed to `verify_tool` (declared in its `project.yaml`, `seeded_demo.PROJECT_YAML`), in
both arms, and to the ended `session_labels`, each scored by both scorers; and an analysis run of `verify_tool` with its report. Every run added here
is dated `AGO` days back, so the Insights ranges and the Runs page's first rows stay as the other seeds make them.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from fact.api.analyses import analysis_key
from fact.api.app import create_app
from fact.api.benchmark_tasks import TaskCopy, add_benchmark
from fact.api.scorer_tasks import keep_scorers
from fact.core.benchmarks import BenchmarkPoint, BenchmarkRun
from fact.core.comparisons import Comparison, ComparisonEnding, ComparisonTask
from fact.core.enums import OutputType, RunOutcome, RunStatus, RunTrigger, StepStatus
from fact.core.experiments import REPORT_KEY
from fact.core.exposures import RunExposure
from fact.core.models import Project, Run, RunOutputRow, RunScore, Step
from fact.core.pools import DEFAULT_POOL, pool_key
from fact.core.scorers import ScorerSpec, scorer_task_name
from fact.core.settings import Settings
from fact.core.tasks import internal_key
from seeded_comparisons import seed_comparisons
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

PROJECT = "demo"
EXPERIMENT = "verify_tool"
ENDED_EXPERIMENT = "session_labels"
CONFIG = "8e1d4b7a20c95f3e6a1b2c3d4e5f60718293a4b5"  # the current config version, a fake tree hash
OLD_CONFIG = "7d1b9e4c3a2f10e9d8c7b6a5f4e3d2c1b0a99887"
BASE = "a41e0c7d9b8f6e5d4c3b2a1908f7e6d5c4b3a291"  # a fake commit SHA
AGO = 120  # days back the first seeded run of the timeline started; the others follow a few days apart
REPETITIONS = 2
SCORER = "code_quality"
SHAPE_SCORER = "diff_shape"
REASONS = (  # the judge's, one per live run in turn
    "Clear split into modules; one helper repeated in two files.",
    "Small, direct change with its test.",
    "Three components repeat the same width check.",
)
REPORT = {
    "recommendation": "continue",
    "confidence": "directional",
    "summary": "Too early to call: the tool arm costs more per run so far, at about the same outcome.",
    "report": (
        "## What changed\n\nThe tool arm's median cost per run is higher: implement runs lint and tests inside its"
        " own session, and checks fixes have not fallen enough yet to pay for it.\n\n## How sure\n\nDirectional:"
        " a few exposed runs per arm, and every interval is wide.\n\n## Recommendation\n\nContinue: run more"
        " exposed runs per arm before deciding, and watch whether checks fixes fall."
    ),
}


@dataclass(frozen=True)
class SeededPoint:
    """A point of the copied benchmark task: its key, how its runs went, and what ran behind the harness."""

    days: int  # after the first
    config: str
    fact: str
    cost: float  # each run's, around it
    minutes: int
    harness_version: str
    variant: str | None = None  # forced by a comparison of `EXPERIMENT`
    failed: int = 0  # of its runs


POINTS = [
    SeededPoint(0, OLD_CONFIG, "0.5.1", 3.6, 12, "2.3.8", failed=1),
    SeededPoint(6, CONFIG, "0.5.1", 3.3, 15, "2.3.8"),
    SeededPoint(12, CONFIG, "0.5.1", 3.2, 16, "2.4.0"),
    SeededPoint(18, CONFIG, "0.5.2", 3.1, 16, "2.4.1"),
    SeededPoint(19, CONFIG, "0.5.2", 2.4, 13, "2.4.1", variant="tool"),
    SeededPoint(19, CONFIG, "0.5.2", 3.1, 16, "2.4.1", variant="default"),
]


def _start(days: int) -> datetime:
    today = datetime.now(UTC).replace(hour=3, minute=0, second=0, microsecond=0)
    return today - timedelta(days=AGO - days)


def _agent_step(run_id: str, started: datetime, minutes: int, cost: Decimal, version: str) -> Step:
    return Step(
        run_id=run_id,
        stage_id="implement",
        executor="agent",
        status=StepStatus.FINISHED,
        outcome="passed",
        harness="claude-code",
        model="opus",
        harness_version=version,
        served_model="claude-opus-5-5",
        started_at=started,
        ended_at=started + timedelta(minutes=minutes),
        cost_usd=cost,
        turns=40 + minutes,
    )


def _dry_run(project: Project, task_key: str, workflow_id: str, at: datetime, minutes: int) -> Run:
    return Run(
        workflow_id=workflow_id,
        project_id=project.id,
        task_key=task_key,
        workflow_type="standard",
        status=RunStatus.FINISHED,
        dry=True,
        holds_slot=False,
        created_at=at,
        started_at=at,
        ended_at=at + timedelta(minutes=minutes + 2),
        machine_seconds=minutes * 60.0,
    )


async def _comparison(session: AsyncSession, project: Project, task_key: str) -> Comparison:
    """Write the finished comparison the points with a variant are of."""
    compared = next(point for point in POINTS if point.variant is not None)
    row = Comparison(
        project_id=project.id,
        experiment=EXPERIMENT,
        variants=["tool", "default"],
        pools=[pool_key(project.name, DEFAULT_POOL)] * 2,
        reference=1,
        runs_each=REPETITIONS,
        scorers=[SCORER],
        config_version=compared.config,
        fact_version=compared.fact,
        started_at=_start(compared.days),
        ended_at=_start(compared.days + 1),
        ending=ComparisonEnding.FINISHED,
    )
    session.add(row)
    await session.flush()
    session.add(ComparisonTask(comparison_id=row.id, task_key=task_key))
    return row


async def _point(  # noqa: PLR0913, PLR0917 - the point and whose it is
    session: AsyncSession, project: Project, task_key: str, seeded: SeededPoint, n: int, comparison_id: int
) -> None:
    """Write the point and its runs, each with its agent step and its `code_quality` score."""
    at = _start(seeded.days)
    point = BenchmarkPoint(
        project_id=project.id,
        task_key=task_key,
        config_version=seeded.config,
        fact_version=seeded.fact,
        experiment=EXPERIMENT if seeded.variant else None,
        variant=seeded.variant,
        repetitions=REPETITIONS,
        created_at=at,
    )
    session.add(point)
    await session.flush()
    for rep in range(REPETITIONS):
        started = at + timedelta(hours=rep)
        minutes = seeded.minutes + rep * 2
        cost = Decimal(f"{seeded.cost + rep * 0.2:.2f}")
        run = _dry_run(project, task_key, f"seed-bench-{n}-{rep}", started, minutes)
        run.trigger, run.config_version, run.fact_version = RunTrigger.BENCHMARK, seeded.config, seeded.fact
        run.outcome = RunOutcome.FAILED if rep < seeded.failed else RunOutcome.SUCCEEDED
        run.cost_usd = cost
        run.forced_experiment, run.forced_variant = point.experiment, point.variant
        run.pool = pool_key(project.name, DEFAULT_POOL)
        session.add(run)
        await session.flush()
        started_by = comparison_id if seeded.variant else None
        session.add(BenchmarkRun(run_id=run.id, point_id=point.id, scorers=[SCORER], comparison_id=started_by))
        if seeded.variant is not None:
            session.add(RunExposure(run_id=run.id, experiment=EXPERIMENT, variant=seeded.variant, stage="implement"))
        session.add(_agent_step(run.id, started, minutes, cost, seeded.harness_version))
        session.add(_score(run.id, 0.74 + n * 0.015 + rep * 0.01))


def _score(run_id: str, value: float, note: str | None = None) -> RunScore:
    return RunScore(run_id=run_id, name=SCORER, value=round(value, 2), scorer=SCORER, scorer_version=CONFIG, note=note)


def _shape(run_id: str, n: int) -> list[RunScore]:
    """Return `diff_shape`'s scores of the run: a scorer that writes several, without a note."""
    values = {"files_touched": 2 + n % 5, "lines_changed": 40 + (n * 37) % 260}
    return [
        RunScore(run_id=run_id, name=name, value=value, scorer=SHAPE_SCORER, scorer_version=CONFIG)
        for name, value in values.items()
    ]


async def _benchmarks(session: AsyncSession, project: Project) -> None:
    copied = TaskCopy(
        title="Show the form's settings first",
        body="Open the settings form on its first section, as the issue asks.",
        work_type="feature",
        complexity="standard",
        base_sha={f"example/{PROJECT}": BASE},
        copied_from=f"gh:example/{PROJECT}#1",
    )
    task = await add_benchmark(session, project, copied)
    finished = await _comparison(session, project, task.task_key)
    for n, seeded in enumerate(POINTS):
        await _point(session, project, task.task_key, seeded, n, finished.id)
    written = TaskCopy(
        title="Rename the seeded runs",
        body="Rename every seeded run so its title says what it shows.",
        work_type="chore",
        complexity="trivial",
        base_sha={f"example/{PROJECT}": BASE},
    )
    by_hand = await add_benchmark(session, project, written)
    await seed_comparisons(session, project, finished, task.task_key, by_hand.task_key)
    await session.commit()


async def _exposures(session: AsyncSession, project: Project) -> None:
    """Expose `demo`'s finished live runs to the experiment, alternating arms, each scored; a few to the ended one."""
    query = (
        select(Run)
        .where(Run.project_id == project.id, Run.status == RunStatus.FINISHED, Run.dry.is_(False))
        .where(Run.ended_at.is_not(None))
        .order_by(Run.ended_at, Run.id)
    )
    runs = list(await session.scalars(query))
    for n, run in enumerate(runs):
        variant = "tool" if n % 2 else "default"
        session.add(RunExposure(run_id=run.id, experiment=EXPERIMENT, variant=variant, stage="implement"))
        session.add(_score(run.id, 0.82 - (n % 2) * 0.03 + (n % 3) * 0.01, REASONS[n % 3]))
        session.add_all(_shape(run.id, n))
        if n < 4:  # noqa: PLR2004 - the ended experiment's few runs
            arm = "labeled" if n % 2 else "default"
            session.add(RunExposure(run_id=run.id, experiment=ENDED_EXPERIMENT, variant=arm, stage="implement"))
    await session.commit()


async def _report(session: AsyncSession, project: Project) -> None:
    """Write a finished analysis run of the experiment, a built-in run of `demo`, with its report."""
    at = _start(-2)  # before the timeline
    run = _dry_run(project, analysis_key(PROJECT, EXPERIMENT), "seed-analyze-verify-tool", at, 4)
    run.dry, run.built_in, run.workflow_type = False, True, "analyze"
    run.outcome, run.cost_usd = RunOutcome.SUCCEEDED, Decimal("0.62")
    session.add(run)
    await session.flush()
    report = RunOutputRow(run_id=run.id, key=REPORT_KEY, output_type=OutputType.REPORT, state="continue", data=REPORT)
    report.created_at = report.updated_at = run.ended_at or at
    session.add(report)
    await session.commit()


async def _scorers(session: AsyncSession, project: Project) -> None:
    """Keep fact's stock scorers as a runner reports them, and one scoring run of `code_quality`."""
    await keep_scorers(session, project, [ScorerSpec(name=SCORER), ScorerSpec(name=SHAPE_SCORER)], CONFIG)
    at = _start(-1)
    run = _dry_run(project, internal_key(PROJECT, scorer_task_name(SCORER)), "seed-score-code-quality", at, 3)
    run.trigger, run.outcome, run.cost_usd = RunTrigger.SCORE, RunOutcome.SUCCEEDED, Decimal("0.38")
    session.add(run)
    await session.flush()
    session.add(_agent_step(run.id, at, 3, Decimal("0.38"), "2.4.1"))
    await session.commit()


async def _seed(sessions: async_sessionmaker[AsyncSession]) -> None:
    async with sessions() as session:
        project = await session.scalar(select(Project).where(Project.name == PROJECT))
        if project is None:
            msg = f"project {PROJECT} is not registered"
            raise RuntimeError(msg)
        await _exposures(session, project)  # before any run of this module: only the other seeds' live runs
        await _scorers(session, project)
        await _benchmarks(session, project)
        await _report(session, project)


async def seed_improve(settings: Settings) -> None:
    """Seed `demo`'s Improve tab, in the database the seeded API serves."""
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        await _seed(app.state.sessions)

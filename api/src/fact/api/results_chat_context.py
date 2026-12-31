"""
What a results chat's agent reads first (`RunInput.opening_context`, `docs/spec/experiments.md`, A chat on the results).

The subject with its numbers and its latest report, the endings its agent may propose, the names a comparison may use
(the declared experiments, the benchmark tasks), and what the chat said and its PR's reviews when a run goes on with
one. Text an agent or an outsider wrote goes in as untrusted data (`untrusted_block`). The runs' transcripts never do:
the run writes them in its workspace itself.
"""

from fact.api.analyses import reports
from fact.api.benchmark_points import PointOut, PointSpread, task_points
from fact.api.benchmark_tasks import benchmark_task, benchmark_tasks
from fact.api.chat_continuation import continuation, conversation
from fact.api.comparison_analysis import comparison_data
from fact.api.comparison_reports import latest_report
from fact.api.experiments import declared, experiment_data
from fact.api.projects import ref_of
from fact.api.results_chats import comparison_of
from fact.api.task_prs import OpenPR
from fact.core.benchmarks import MAX_REPETITIONS
from fact.core.comparison_context import comparison_context
from fact.core.experiment_context import analysis_context
from fact.core.experiments import ExperimentConfig
from fact.core.models import Project
from fact.core.payload_text import cut_text, untrusted_block
from fact.core.results_endings import ENDINGS_OF, EndingName
from fact.core.settings import Settings
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import ResultsChatKey, ResultsSubject, internal_key
from sqlalchemy.ext.asyncio import AsyncSession

CONTEXT_MAX_BYTES = 400_000  # the whole context: a run's input is a Temporal payload
POINTS_SHOWN = 6  # a benchmark task's newest
NEEDS = {
    EndingName.SHIP: "the variant in `variants`. It becomes the project's code, and the experiment goes",
    EndingName.TRY_LIVE: "the variant in `variants`. A share of the live runs takes it, and its experiment page counts them",
    EndingName.RUN_MORE: (
        "`runs_each`, the runs of each setup on each task in all, those done counted, and `tasks` to add or leave"
        " out some: the setups stay the same"
    ),
    EndingName.DROP: "nothing. The experiment goes, and the project keeps what it does by default",
    EndingName.COMPARE: (
        "`variants`, `tasks` and `runs_each`, and `experiment` when this chat is not on one. The default is always an arm"
    ),
    EndingName.RUN: "nothing. The benchmark task runs at the current versions, as many times as the project's setting says",
}


async def results_context(settings: Settings, session: AsyncSession, project: Project, chat: ResultsChatKey) -> str:
    """Return what the agent reads about the chat's subject, as markdown."""
    experiments = await declared(settings, ref_of(project))
    about = await subject_context(settings, session, project, chat.subject, chat.name, experiments)
    allowed = ENDINGS_OF[chat.subject]
    if chat.subject == ResultsSubject.COMPARISON and not (await comparison_of(session, project, chat.name)).experiment:
        allowed = (EndingName.RUN_MORE,)  # it compares runner pools: no variant to act on
    endings = [f"- `{name}`: {NEEDS[name]}." for name in allowed]
    names = await _names(session, project, experiments)
    return "\n".join([*about, "", "## The endings this chat may have", "", *endings, "", *names])


async def subject_context(  # noqa: PLR0913, PLR0917 - the subject, and the experiments its project declares
    settings: Settings,
    session: AsyncSession,
    project: Project,
    subject: ResultsSubject,
    name: str,
    experiments: dict[str, ExperimentConfig] | None,
) -> list[str]:
    """Return the subject's results and its latest report."""
    if subject == ResultsSubject.COMPARISON:
        return await _comparison(settings, session, project, name)
    if subject == ResultsSubject.EXPERIMENT:
        return await _experiment(session, project, name, (experiments or {}).get(name))
    return await _benchmark(session, project, name)


async def chat_context(  # noqa: PLR0913, PLR0917 - the subject, and the chat a run goes on with
    settings: Settings,
    session: AsyncSession,
    project: Project,
    chat: ResultsChatKey,
    task: MirroredTask,
    pr: OpenPR | None = None,
    *,
    continues: bool = False,
) -> str:
    """Return a run's whole first context: the subject's, then, when it `continues` one, the chat so far and its open PR's reviews (`pr`)."""
    parts = [await results_context(settings, session, project, chat)]
    if pr is not None:
        parts.append(await continuation(settings, session, task, pr))
    elif continues:
        parts.append("\n".join(await conversation(session, task.key)))
    return cut_text("\n\n".join(parts), CONTEXT_MAX_BYTES)


async def _comparison(settings: Settings, session: AsyncSession, project: Project, name: str) -> list[str]:
    row = await comparison_of(session, project, name)
    lines = [_without_transcripts(comparison_context(await comparison_data(settings, session, project, row, None)))]
    report = await latest_report(session, project, row.id)
    if report is None:
        return [*lines, "", "## Its report", "", "None is written yet."]
    source = f"its latest report (run {report.run_id}), whose next step is {report.next_step or 'none'}"
    return [*lines, "", "## Its report", "", untrusted_block(source, f"{report.summary}\n\n{report.report}")]


async def _experiment(session: AsyncSession, project: Project, name: str, config: ExperimentConfig | None) -> list[str]:
    lines = [_without_transcripts(analysis_context(await experiment_data(session, project, name, config)))]
    latest = next(iter(await reports(session, project.name, name)), None)
    if latest is None:
        return [*lines, "", "## Its report", "", "None is written yet."]
    found = latest.report
    source = f"its latest report (run {latest.run_id}): {found.recommendation}, {found.confidence}"
    return [*lines, "", "## Its report", "", untrusted_block(source, f"{found.summary}\n\n{found.report}")]


def _without_transcripts(context: str) -> str:
    """Return the context less its last section, the transcripts this one does not hold."""
    return context.partition("\n## Sampled transcripts\n")[0].rstrip()


def _spread(spread: PointSpread | None) -> str:
    return "-" if spread is None else f"{spread.median:.4g} [{spread.low:.4g}, {spread.high:.4g}]"


def _point(point: PointOut) -> list[str]:
    scores = ", ".join(f"{name} {_spread(point.scores.get(name))}" for name in point.score_names) or "no score"
    lines = [
        f"### Config {point.config_version}, fact {point.fact_version}, {point.created_at:%Y-%m-%d}",
        "",
        (
            f"{point.succeeded} of {point.runs} ended runs succeeded, {point.running} going, {point.repetitions} asked"
            f" for. Medians [lowest, highest]: cost_usd {_spread(point.cost_usd)}, machine_seconds"
            f" {_spread(point.machine_seconds)}, {scores}."
        ),
        "",
    ]
    lines += [f"- {run.id}: {run.outcome or run.status}, {run.cost_usd:.4g} USD" for run in point.run_list]
    return [*lines, ""]


async def _benchmark(session: AsyncSession, project: Project, name: str) -> list[str]:
    key = internal_key(project.name, name)
    _, task = await benchmark_task(session, project, key)
    points = await task_points(session, project.id, key, limit=POINTS_SHOWN)
    lines = [f"# Benchmark task `{key}` of project {project.name}", ""]
    lines += [untrusted_block("its title and text", f"{task.title}\n\n{task.body or ''}"), ""]
    lines += ["## Its newest points, oldest first", ""]
    lines += ["A point is the runs of one config and fact version.", ""]
    return [*lines, *(line for point in points for line in _point(point))] if points else [*lines, "It never ran."]


async def _names(session: AsyncSession, project: Project, experiments: dict[str, ExperimentConfig] | None) -> list[str]:
    """Return the names a comparison may use, as they are now."""
    lines = ["## What a comparison may use", "", f"At most {MAX_REPETITIONS} runs of each arm on each task.", ""]
    if experiments is None:
        lines.append("The project's `.fact/project.yaml` cannot be read now, so its experiments are not known.")
    for name, config in (experiments or {}).items():
        shares = ", ".join(
            f"`{variant}` ({each.probability:.0%} of live runs)" for variant, each in config.variants.items()
        )
        lines.append(f"- Experiment `{name}`: {shares}. {config.description.strip()}")
    if experiments == {}:
        lines.append("The project declares no experiment now.")
    tasks = "\n".join(f"{bench.task_key}: {task.title}" for bench, task in await benchmark_tasks(session, project))
    return [*lines, "", untrusted_block("the project's benchmark tasks", tasks or "none")]

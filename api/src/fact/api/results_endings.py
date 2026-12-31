"""
The endings of a chat on results (`docs/spec/experiments.md`, A chat on the results): what each would do now.

The agent proposes one (`fact.core.results_endings.ProposedEnding`), which does nothing. `work_out` reads it against the
project as it is now: its button's label with the runs it would start, or why it cannot be taken. The same reading
decides when a person clicks (`fact.api.routers.results_endings`), so a button does what it said or nothing.

Run more and Compare start a comparison, which counts the runs already done at the current version
(`fact.api.comparison_runs`), and Run fills the benchmark task's point of the current key: none repeats a run.
"""

from dataclasses import dataclass
from typing import NoReturn

from fact.api.ai_edit import current_edit
from fact.api.ai_edit_offer import offered
from fact.api.benchmark_config import benchmark_config
from fact.api.benchmark_fills import current_key, open_fill
from fact.api.benchmark_points import point_runs
from fact.api.comparison_asks import Asked, asked, preview
from fact.api.comparison_schemas import ComparisonAsk
from fact.api.results_chat_schemas import EndingOffer
from fact.api.results_chats import comparison_of
from fact.core.benchmarks import BenchmarkPoint
from fact.core.comparisons import ComparisonTask
from fact.core.experiments import DEFAULT_VARIANT, ExperimentConfig
from fact.core.models import Project
from fact.core.project_config import ProjectConfig, project_pools
from fact.core.results_endings import CHANGES, ENDINGS_OF, LABELS, EndingName, ProposedEnding
from fact.core.settings import Settings
from fact.core.setups import Setup
from fact.core.tasks import ResultsChatKey, ResultsSubject, internal_key
from fastapi import HTTPException, status
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

SHIP = (
    "Ship experiment `{name}` of this project: keep its variant `{variant}` as the project's code. In `.fact/`, make the"
    ' code of the `{variant}` branch the only path wherever it calls `self.experiment("{name}")` (remove the call, the'
    " default's path and any other variant's), then remove `{name}` from `experiments` in `.fact/project.yaml`."
)
TRY_LIVE = (
    "Try variant `{variant}` of experiment `{name}` on this project's live runs. In `.fact/project.yaml`, set the"
    " `probability` of `{variant}` under `experiments.{name}.variants` to the share of live runs we agreed on, or to 0.5"
    " when we named none. Leave the other variants' probabilities as they are unless they would add up to more than 1,"
    " and change nothing else: the workflows' code already branches on the experiment."
)
DROP = (
    'Drop experiment `{name}` of this project: remove every branch on `self.experiment("{name}")` from `.fact/`,'
    " keeping the default's path as the code was before the experiment, and remove `{name}` from `experiments` in"
    " `.fact/project.yaml`. A file of `.fact/` that overrides a base's file at its path and no longer differs from the"
    " base's once the branch is gone is removed, so the project takes the base's again."
)
INSTRUCTIONS = {EndingName.SHIP: SHIP, EndingName.TRY_LIVE: TRY_LIVE, EndingName.DROP: DROP}
ALL_DONE = "Every run it names is already done or going."


@dataclass(frozen=True)
class Worked:
    """An ending as it stands now: its button, and what taking it needs."""

    offer: EndingOffer
    config: ProjectConfig | None = None
    asked: Asked | None = None  # the comparison it starts
    instruction: str = ""  # what the agent is told to change
    variants: tuple[str, ...] = ()


def _refuse(detail: str) -> NoReturn:
    raise HTTPException(status.HTTP_409_CONFLICT, detail)


async def work_out(
    settings: Settings, session: AsyncSession, project: Project, chat: ResultsChatKey, ending: ProposedEnding
) -> Worked:
    """Return the proposed `ending` as it stands now; what refuses it is on its offer (`refused`), never raised."""
    label, changes = LABELS[ending.name], ending.name in CHANGES
    offer = EndingOffer(name=ending.name, label=label, text=ending.text, changes=changes)
    try:
        if ending.name not in ENDINGS_OF[chat.subject]:
            _refuse(f"A chat on this {chat.subject} has no such ending.")
        config = await benchmark_config(settings, session, project)
        if changes:
            return await _change(settings, session, project, chat, ending, config, offer)
        return await _runs(session, project, chat, ending, config, offer)
    except HTTPException as exc:
        return Worked(offer.model_copy(update={"refused": str(exc.detail)}))


async def _change(  # noqa: PLR0913, PLR0917 - the ending and where it is read
    settings: Settings,
    session: AsyncSession,
    project: Project,
    chat: ResultsChatKey,
    ending: ProposedEnding,
    config: ProjectConfig,
    offer: EndingOffer,
) -> Worked:
    name = chat.name
    if chat.subject == ResultsSubject.COMPARISON:
        name = (await comparison_of(session, project, chat.name)).experiment
        if not name:
            _refuse("This comparison is of runner pools: it has no variant to act on.")
    experiment = config.experiments.get(name)
    if experiment is None:
        _refuse(f"Experiment {name} is no longer declared in .fact/project.yaml.")
    variants = () if ending.name == EndingName.DROP else (_variant(name, experiment, ending.variants),)
    await offered(settings, session, project)
    edit = await current_edit(session, project.name)
    if edit.state != "none":
        _refuse(f"{project.name} has an AI edit going: finish or discard it first.")
    said = INSTRUCTIONS[ending.name].format(name=name, variant=variants[0] if variants else "")
    return Worked(offer, config, instruction=said, variants=variants)


def _variant(name: str, experiment: ExperimentConfig, named: list[str]) -> str:
    wanted = named or list(experiment.variants)
    if len(wanted) != 1:
        _refuse(f"The agent named no single variant of {name}: ask it which one.")
    if wanted[0] not in experiment.variants:
        _refuse(f"Experiment {name} has no variant {wanted[0]}.")
    return wanted[0]


async def _runs(  # noqa: PLR0913, PLR0917 - the ending and where it is read
    session: AsyncSession,
    project: Project,
    chat: ResultsChatKey,
    ending: ProposedEnding,
    config: ProjectConfig,
    offer: EndingOffer,
) -> Worked:
    wanted = None
    if ending.name == EndingName.RUN:
        left = await _task_runs_left(session, project, chat, config)
    else:
        try:
            wanted = await asked(session, project, config, await _comparison(session, project, chat, ending, config))
        except ValidationError:
            _refuse("The comparison the agent proposes is not one fact can run.")
        left = (await preview(session, wanted.scope)).runs_left
    if not left:
        _refuse(ALL_DONE)
    label = f"{offer.label}: {left} run{'' if left == 1 else 's'}"
    return Worked(offer.model_copy(update={"label": label, "runs": left}), config, wanted)


async def _comparison(
    session: AsyncSession, project: Project, chat: ResultsChatKey, ending: ProposedEnding, config: ProjectConfig
) -> ComparisonAsk:
    """Return the comparison the ending proposes: the chat's own again, or variants beside the default on one pool."""
    if ending.name == EndingName.RUN_MORE:
        row = await comparison_of(session, project, chat.name)
        query = select(ComparisonTask.task_key).where(
            ComparisonTask.comparison_id == row.id, ComparisonTask.left_out.is_(None)
        )
        return ComparisonAsk(
            experiment=row.experiment or None,
            setups=list(row.setups),
            reference=row.reference,
            tasks=ending.tasks or list(await session.scalars(query.order_by(ComparisonTask.id))),
            runs_each=ending.runs_each or row.runs_each,
        )
    mine = chat.name if chat.subject == ResultsSubject.EXPERIMENT else ""
    its_task = [internal_key(project.name, chat.name)] if chat.subject == ResultsSubject.BENCHMARK else []
    first = project_pools(project.name, config)[0].name
    variants = dict.fromkeys([*ending.variants, DEFAULT_VARIANT])
    return ComparisonAsk(
        experiment=mine or ending.experiment or None,
        setups=[Setup(variant=variant, pool=first) for variant in variants],
        tasks=ending.tasks or its_task,
        runs_each=ending.runs_each,
    )


async def _task_runs_left(session: AsyncSession, project: Project, chat: ResultsChatKey, config: ProjectConfig) -> int:
    """Return how many runs the benchmark task's point of the current key misses."""
    key = await current_key(session, project.id)
    if key is None:
        _refuse(f"{project.name} has no version made current yet: there is nothing to run on.")
    point = await session.scalar(
        select(BenchmarkPoint)
        .where(
            BenchmarkPoint.project_id == project.id,
            BenchmarkPoint.task_key == internal_key(project.name, chat.name),
            BenchmarkPoint.config_version == key.config_version,
            BenchmarkPoint.fact_version == key.fact_version,
            BenchmarkPoint.experiment.is_(None),
        )
        .order_by(BenchmarkPoint.id.desc())
        .limit(1)
    )
    if point is None:
        return config.benchmarks.repetitions
    going = await open_fill(session, project.id)
    if going is not None and point.id in going.points:
        _refuse("These runs are asked for already: they start by themselves.")
    return max(0, point.repetitions - len((await point_runs(session, [point]))[point.id]))

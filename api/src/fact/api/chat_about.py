"""
What a chat opened over a page is about (`docs/spec/ui-chats.md`, A chat over any page): one thing of its project.

A task, a run, a step, a comparison, an experiment or a benchmark task. `chat_about` reads the thing, so a chat is only
ever about one the project has: whoever may write in the project, which starting a chat asks, may read all of them. The
reference is context alone: the chat has a session task of its own (`fact.api.routers.planning`), which keeps it, named
as it was then (`MirroredTask.chat_about`), and no run or hold of the thing's own task follows from it. What its agent
is told is `fact.api.chat_about_context`'s.
"""

from fact.api.chat_about_schemas import AboutSubject, ChatAbout, ChatAboutIn
from fact.api.mirror.store import find
from fact.api.results_chats import subject_title
from fact.core.enums import RunOutcome, StepOutcome
from fact.core.models import Project, Run, Step
from fact.core.settings import Settings
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import ResultsSubject, is_internal, short_key
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

RESULTS = {
    AboutSubject.COMPARISON: ResultsSubject.COMPARISON,
    AboutSubject.EXPERIMENT: ResultsSubject.EXPERIMENT,
    AboutSubject.BENCHMARK: ResultsSubject.BENCHMARK,
}
ENDED_BADLY = {RunOutcome.FAILED: "failed ", RunOutcome.STOPPED: "stopped "}
STEP_FAILED = {StepOutcome.FAILED_CHECKS, StepOutcome.FAILED_ERROR}


def results_name(about: ChatAboutIn) -> str:
    """Return the name a results chat's subject goes by: a benchmark task's is its key's last part (`bench-1`)."""
    return about.ref.rpartition("/")[2] if about.subject == AboutSubject.BENCHMARK else about.ref


async def task_of(session: AsyncSession, project: Project, key: str) -> MirroredTask:
    """Return the project's task `key`, its body with it; 404 for none, or another project's."""
    row = await find(session, key)
    if row is None or row.minimal or row.project != project.name:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Project {project.name} has no task {key}")
    return row


async def run_of(session: AsyncSession, project: Project, run_id: str) -> Run:
    """Return the project's run; 404 for none, or another project's."""
    run = await session.get(Run, run_id)
    if run is None or run.project_id != project.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Project {project.name} has no run {run_id}")
    return run


async def step_of(session: AsyncSession, project: Project, step_id: str) -> tuple[Step, Run]:
    """Return the step and its run, the project's; 404 for none, or another project's."""
    step = await session.get(Step, step_id)
    if step is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Project {project.name} has no step {step_id}")
    return step, await run_of(session, project, step.run_id)


async def chat_about(settings: Settings, session: AsyncSession, project: Project, about: ChatAboutIn) -> ChatAbout:
    """Return what `about` names, by its name now; 404 when the project has no such thing."""
    ref, run_id = about.ref, None
    match about.subject:
        case AboutSubject.TASK:
            task = await task_of(session, project, ref)
            ref, name = task.key, _short(task.key)
        case AboutSubject.RUN:
            run = await run_of(session, project, ref)
            name = f"the {ENDED_BADLY.get(RunOutcome(run.outcome), '') if run.outcome else ''}run of {_short(run.task_key)}"
        case AboutSubject.STEP:
            step, run = await step_of(session, project, ref)
            failed = "failed " if step.outcome in STEP_FAILED else ""
            name = f"the {failed}{(step.name or step.stage_id).replace('_', ' ')} step of {_short(run.task_key)}"
            run_id = run.id
        case AboutSubject.COMPARISON | AboutSubject.EXPERIMENT | AboutSubject.BENCHMARK:
            title = await subject_title(settings, session, project, RESULTS[about.subject], results_name(about))
            name = f"the {about.subject} {title}" if about.subject != AboutSubject.BENCHMARK else title
    return ChatAbout(subject=about.subject, ref=ref, name=name, run_id=run_id)


def _short(key: str) -> str:
    """Return how a page of the project names its task: `#224`, or an internal task's own name."""
    return short_key(key).rpartition("/")[2] if is_internal(key) else f"#{key.rpartition('#')[2]}"

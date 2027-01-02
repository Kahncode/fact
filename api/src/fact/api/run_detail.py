"""
What the run page shows beyond the run's own row (`GET /api/v1/runs/{id}`, `docs/spec/ui-runs.md`).

Its task's title and tracker link, whether that task can be added to the benchmarks, its link in Temporal's UI (for a factory admin alone: Temporal's UI is behind
Cloudflare Access, which only they pass) its change set's PRs and, for a chat, a
file its work branch changes. Why it waits and the instructions still queued come from the workflow itself (`GET /runs/{id}/status`).
"""

from fact.api.auth.access import Viewer, is_factory_admin
from fact.api.benchmark_eligibility import can_add
from fact.api.chat_ends import changed_file
from fact.api.run_rows import merge_reviews, prs_of
from fact.api.run_schemas import OutputOut, RunPR
from fact.api.run_start import temporal_link
from fact.api.temporal import run_namespace
from fact.api.tracker_links import task_url
from fact.core.enums import RunStatus, RunTrigger
from fact.core.models import Project, Run
from fact.core.settings import Settings
from fact.core.task_mirror_models import MirroredTask
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


class RunExtras(BaseModel):
    task_title: str | None  # from the task mirror; None before its task is mirrored
    task_url: str | None  # the task's page in its tracker; None for an internal task
    temporal_url: str  # "" unless the viewer is a factory admin and `temporal.ui_url` is set
    prs: list[RunPR]
    can_benchmark: bool  # the run ended and its task can be added (`fact.api.benchmark_eligibility`)
    changed_file: str | None  # a file a chat's work branch changes (`fact.api.chat_ends`); None for any other run


async def run_extras(
    session: AsyncSession,
    settings: Settings,
    run: Run,
    outputs: list[OutputOut],
    *,
    viewer: Viewer,
) -> RunExtras:
    title = None
    if run.task_id is not None:
        title = await session.scalar(select(MirroredTask.title).where(MirroredTask.id == run.task_id))
    project = await session.scalar(select(Project.name).where(Project.id == run.project_id))
    ended = run.status == RunStatus.FINISHED
    review = (await merge_reviews(session, [run.id])).get(run.id)
    temporal = ""
    if is_factory_admin(viewer) and settings.temporal.ui_url:
        temporal = temporal_link(settings, await run_namespace(session, run), run.workflow_id)
    return RunExtras(
        task_title=title,
        task_url=task_url(run.task_key),
        temporal_url=temporal,
        prs=prs_of(outputs, review),
        can_benchmark=ended and project is not None and await can_add(session, project, run.task_key),
        changed_file=await changed_file(session, run) if run.trigger == RunTrigger.PLAN else None,
    )

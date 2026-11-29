"""
What the run page shows beyond the run's own row (`GET /api/v1/runs/{id}`, `docs/spec/11-ui-and-notifications.md`).

Its task's title and tracker link, its link in Temporal's UI, its change set's PRs and the handoff note a stopped run
left. Why it waits and the instructions still queued come from the workflow itself (`GET /runs/{id}/status`).
"""

from fact.api.run_rows import classification_labels, prs_of
from fact.api.run_schemas import OutputOut, RunPR
from fact.api.run_start import temporal_link
from fact.core.artifacts import ArtifactStore, handoff_key
from fact.core.models import MirroredTask, Run
from fact.core.settings import Settings
from fact.core.tasks.base import parse_key
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


class RunExtras(BaseModel):
    task_title: str | None  # from the task mirror; None before its task is mirrored
    task_url: str | None  # the issue on GitHub; None for a file task
    temporal_url: str
    prs: list[RunPR]
    handoff_ref: str | None  # the artifact key of the note a stopped run left, once it is written


def task_url(task_key: str) -> str | None:
    """`gh:owner/repo#12` is `https://github.com/owner/repo/issues/12`; a file task has no page of its own."""
    try:
        key = parse_key(task_key)
    except ValueError:
        return None
    return f"https://github.com/{key.repo}/issues/{key.id}" if key.kind == "gh" else None


async def run_extras(
    session: AsyncSession, settings: Settings, store: ArtifactStore, run: Run, outputs: list[OutputOut]
) -> RunExtras:
    title = None
    if run.task_id is not None:
        title = await session.scalar(select(MirroredTask.title).where(MirroredTask.id == run.task_id))
    label = (await classification_labels(session, [run.id])).get(run.id)
    note = handoff_key(run.id)
    return RunExtras(
        task_title=title,
        task_url=task_url(run.task_key),
        temporal_url=temporal_link(settings, run.workflow_id),
        prs=prs_of(outputs, label),
        handoff_ref=note if store.exists(note) else None,
    )

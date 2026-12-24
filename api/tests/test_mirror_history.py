"""A task row a run references is history: the mirror's own clean-up never removes it, the database refuses to."""

import pytest
from fact.api.mirror.derived import refresh
from fact.api.mirror.store import delete, remove
from fact.core.models import Project, Run
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession


async def _minimal_task_with_a_run(session: AsyncSession, number: int, *, run: bool) -> MirroredTask:
    key = f"gh:acme/app#{number}"
    row = MirroredTask(
        key=key,
        repo="acme/app",
        minimal=True,
        title="",
        labels=[],
        priority="medium",
        sub_issues=[],
        blockers=[],
        depends_on=[],
        waiting_on=[],
    )
    session.add(row)
    await session.flush()
    if run:
        project_id = await session.scalar(select(Project.id).where(Project.name == "fact"))
        run = Run(workflow_id=f"wf-{number}", project_id=project_id, task_key=key, workflow_type="std", task_id=row.id)
        session.add(run)
    await session.flush()
    return row


async def test_the_clean_up_drops_an_unreferenced_minimal_row_but_not_one_a_run_references(app: FastAPI) -> None:
    async with app.state.sessions() as session:
        await _minimal_task_with_a_run(session, 1, run=True)
        await _minimal_task_with_a_run(session, 2, run=False)

        rows = await refresh(session, [], named=["gh:acme/app#1", "gh:acme/app#2"])

        assert set(rows) == {"gh:acme/app#1"}


async def test_the_database_refuses_to_delete_a_row_a_run_references(app: FastAPI) -> None:
    async with app.state.sessions() as session:
        row = await _minimal_task_with_a_run(session, 1, run=True)
        await session.commit()
        key = "gh:acme/app#1"

        await delete(session, row)
        with pytest.raises(IntegrityError):
            await session.flush()
        await session.rollback()

        assert await session.scalar(select(MirroredTask.id).where(MirroredTask.key == key)) is not None


async def test_a_task_the_source_no_longer_has_is_deleted_without_runs_and_kept_closed_with_one(app: FastAPI) -> None:
    async with app.state.sessions() as session:
        with_run = await _minimal_task_with_a_run(session, 1, run=True)
        without = await _minimal_task_with_a_run(session, 2, run=False)

        assert await remove(session, with_run) is False
        assert await remove(session, without) is True
        await session.flush()

        kept = await session.scalar(select(MirroredTask).where(MirroredTask.key == "gh:acme/app#1"))
        run = await session.scalar(select(Run).where(Run.task_key == "gh:acme/app#1"))
        assert kept is not None
        assert (kept.state, kept.close_reason) == ("closed", "deleted")
        assert run is not None
        assert run.task_id == kept.id
        assert await session.scalar(select(MirroredTask.id).where(MirroredTask.key == "gh:acme/app#2")) is None

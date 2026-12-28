"""Human touches: how many times a person stepped into a run (`runs.human_touches`), counted as each one acts."""

from fact.api.events import ChangeType, changed
from fact.core.models import Run
from pydantic import BaseModel
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession


class Touched(BaseModel):
    run_id: str
    human_touches: int


async def touch(session: AsyncSession, run: Run) -> Touched:
    """Count one human touch atomically: two answers at once must both count."""
    await session.execute(update(Run).where(Run.id == run.id).values(human_touches=Run.human_touches + 1))
    changed(session, ChangeType.RUN, [run.id], run.project_id)
    await session.commit()
    await session.refresh(run)
    return Touched(run_id=run.id, human_touches=run.human_touches)

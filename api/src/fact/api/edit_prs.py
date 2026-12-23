"""
The PRs an AI edit's runs left open (`fact.api.ai_edit`): read from their change set outputs, never from GitHub.
"""

from dataclasses import dataclass

from fact.core.enums import ChangeSetState, OutputType
from fact.core.models import Run, RunOutputRow
from fact.core.run_output_keys import CHANGE_SET_KEY
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class OpenPR:
    repo: str
    number: int
    url: str


async def open_prs(session: AsyncSession, key: str) -> list[OpenPR]:
    """Return the PRs of the change sets the task's runs left open."""
    query = (
        select(RunOutputRow.data)
        .join(Run, Run.id == RunOutputRow.run_id)
        .where(func.lower(Run.task_key) == key.lower())
        .where(RunOutputRow.key == CHANGE_SET_KEY, RunOutputRow.output_type == OutputType.CHANGE_SET)
        .where(RunOutputRow.state == ChangeSetState.OPEN)
    )
    found: dict[tuple[str, int], OpenPR] = {}
    for data in await session.scalars(query):
        for pr in (data or {}).get("prs", []):
            if isinstance(pr, dict) and "repo" in pr and "number" in pr:
                found[(pr["repo"], int(pr["number"]))] = OpenPR(pr["repo"], int(pr["number"]), str(pr.get("url", "")))
    return list(found.values())

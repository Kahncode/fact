"""
Whether AI edit is offered on a project (`docs/spec/ui-chats.md`, AI edit).

Its run is the project's own, on a runner of its pools, which serves fact's built-in workflows only for a project whose
`.fact/project.yaml` reads (`fact.worker.builtin_versions`). So a start is refused, with its reason, while that file
does not read, no runner of them is connected or none of them has the harness it runs on, instead of a run that would wait for a runner that never comes.
"""

from fact.api.capacity import connected
from fact.api.chat_choices import lacking
from fact.api.pool_loads import pool_loads
from fact.api.pools import read_member
from fact.api.projects import ref_of
from fact.api.version_needs import RunVersion, workflow_needs
from fact.core.builtin_workflows import EDIT_WORKFLOW
from fact.core.model_columns import utcnow
from fact.core.models import Project
from fact.core.pool_choice import usable
from fact.core.settings import Settings
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession


async def offered(settings: Settings, session: AsyncSession, row: Project) -> None:
    """
    Refuse (409) AI edit while it is not offered, saying why (`docs/spec/ui-chats.md`, AI edit).

    It is not while the project's `.fact/project.yaml` does not read, no runner of its pools is connected, or none of the
    pools has the harness it runs on: no runner would serve its run.
    """
    member = await read_member(settings, ref_of(row))
    if member.config_error:
        detail = f"AI edit needs {row.name}'s .fact/project.yaml to read: {member.config_error}"
        raise HTTPException(status.HTTP_409_CONFLICT, detail)
    if not member.pools:
        detail = f"AI edit needs {row.name}'s .fact/project.yaml, which cannot be read now: {member.incompatible}"
        raise HTTPException(status.HTTP_409_CONFLICT, detail)
    names = [p.name for p in member.pools if p.runner_workflow is None]  # a `github` pool never serves it
    if names and not await connected(session, utcnow(), names):
        which = f"pool {names[0]}" if len(names) == 1 else f"pools {', '.join(names)}"
        detail = f"AI edit runs on {row.name}'s runner, and no runner of its {which} is connected: connect one"
        raise HTTPException(status.HTTP_409_CONFLICT, detail)
    known = await workflow_needs(session, RunVersion(row.id, built_in=True), EDIT_WORKFLOW)
    if (why := lacking(usable(await pool_loads(session, member.pools), built_in=True), known.of())) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"AI edit cannot start: {why}")

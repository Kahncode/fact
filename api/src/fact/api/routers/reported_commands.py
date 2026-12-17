"""
The commands a chat's message can start with (`docs/spec/ui-chats.md`, The composer; `docs/spec/harnesses.md`, Commands).

`PUT /runs/{run_id}/reported-commands` is the worker's: the commands an interactive turn's harness reported for the
run's repository (one of its project's) and harness, replacing the last list (`ReportedCommands`). `GET
/projects/{project}/commands` is the composer's: the last list of the project's home repository, before a chat exists
too; `harness` picks that harness's, else the latest reported. An empty list when none was reported yet.
"""

from typing import Annotated

from fact.api.auth import RUNNER, USER
from fact.api.auth.policy import project, runner
from fact.api.auth.resolvers import by_project
from fact.api.auth.scope import require_run_pool
from fact.api.deps import get_session
from fact.core.command_models import ReportedCommands
from fact.core.harness_commands import AgentCommand
from fact.core.model_columns import utcnow
from fact.core.models import Project, Repository, Run
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1")

Session = Annotated[AsyncSession, Depends(get_session)]
MAX_COMMANDS = 500


class CommandsReport(BaseModel):
    """What an interactive turn's harness reported: the whole list, for the repository the agent ran in."""

    repository: str = Field(min_length=1, max_length=300)  # `owner/repo`, one of the run's project
    harness: str = Field(min_length=1, max_length=100)
    commands: list[AgentCommand] = Field(default_factory=list, max_length=MAX_COMMANDS)


class ProjectCommands(BaseModel):
    """The last commands reported for the project's home repository, and the harness that reported them."""

    harness: str | None = None  # None: none reported yet
    commands: list[AgentCommand] = Field(default_factory=list)


@router.put(
    "/runs/{run_id}/reported-commands",
    dependencies=[RUNNER, runner(run=True)],
    status_code=status.HTTP_204_NO_CONTENT,
)
async def report_commands(run_id: str, body: CommandsReport, request: Request, session: Session) -> Response:
    """Keep the commands the run's harness reported for one of its project's repositories, replacing the last ones."""
    run = await session.get(Run, run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown run: {run_id}")
    await require_run_pool(request, session, run)
    full_name = body.repository.lower()
    known = await session.scalar(
        select(Repository.id).where(
            Repository.project_id == run.project_id, func.lower(Repository.full_name) == full_name
        )
    )
    if known is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"{body.repository} is not a repository of the run")
    commands = [c.model_dump(mode="json") for c in body.commands]
    row = await session.get(ReportedCommands, (full_name, body.harness))
    if row is None:
        session.add(
            ReportedCommands(full_name=full_name, harness=body.harness, commands=commands, reported_at=utcnow())
        )
    else:
        row.commands, row.reported_at = commands, utcnow()
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/projects/{project}/commands", dependencies=[USER, project("read", by_project())])
async def project_commands(project: str, session: Session, harness: str | None = None) -> ProjectCommands:
    """Return the last commands reported for the project's home repository: `harness`'s, else the latest."""
    home = await session.scalar(select(Project.home_repo).where(Project.name == project))
    if home is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown project: {project}")
    query = select(ReportedCommands).where(ReportedCommands.full_name == home.lower())
    if harness is not None:
        query = query.where(ReportedCommands.harness == harness)
    row = await session.scalar(query.order_by(ReportedCommands.reported_at.desc()).limit(1))
    if row is None:
        return ProjectCommands()
    return ProjectCommands(harness=row.harness, commands=[AgentCommand.model_validate(c) for c in row.commands])

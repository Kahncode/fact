"""
What a results chat's agent reads of its subject's runs, for its `write_results` activity (`fact.core.results_files`).

- `GET /api/v1/runner/runs/{run_id}/results` (`runner(run=True)`): the newest ended runs of the comparison, the
  experiment or the benchmark task the chat's task names (`fact.api.results_files`); 404 for a run of another task.
- `GET /api/v1/runner/runs/{run_id}/results/transcripts/{step_id}` (`runner(run=True)`): the end of one of those runs'
  agent transcripts, as text, cut with a notice; 404 for a step of any other run, or whose transcript is gone.
"""

from http import HTTPStatus
from typing import Annotated

from fact.api.auth import RUNNER
from fact.api.auth.policy import runner
from fact.api.auth.scope import require_run_pool
from fact.api.deps import get_session
from fact.api.experiments import transcript_end
from fact.api.results_files import results_runs, results_step
from fact.core.models import Project, Run
from fact.core.results_files import TRANSCRIPT_BYTES, ResultsRuns
from fact.core.tasks import ResultsChatKey, results_chat_of
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1")

Session = Annotated[AsyncSession, Depends(get_session)]


async def _chat(run_id: str, request: Request, session: AsyncSession) -> tuple[Project, ResultsChatKey]:
    """Return the project and the subject of results chat run `run_id`; 404 for any other run."""
    run = await session.get(Run, run_id)
    if run is None:
        raise HTTPException(HTTPStatus.NOT_FOUND, f"Unknown run: {run_id}")
    await require_run_pool(request, session, run)
    chat = results_chat_of(run.task_key) if run.built_in else None
    project = await session.get(Project, run.project_id) if chat is not None else None
    if chat is None or project is None or project.name != chat.project:
        raise HTTPException(HTTPStatus.NOT_FOUND, f"Run {run_id} is no chat on results")
    return project, chat


@router.get("/runner/runs/{run_id}/results", dependencies=[RUNNER, runner(run=True)])
async def read_results(run_id: str, request: Request, session: Session) -> ResultsRuns:
    """Return the runs the chat's agent reads: the newest ended ones of its subject."""
    return await results_runs(session, *await _chat(run_id, request, session))


@router.get(
    "/runner/runs/{run_id}/results/transcripts/{step_id}",
    dependencies=[RUNNER, runner(run=True)],
    response_class=PlainTextResponse,
)
async def read_results_transcript(run_id: str, step_id: str, request: Request, session: Session) -> PlainTextResponse:
    """Return the end of the transcript of agent step `step_id`, of one of the chat's subject's runs."""
    step = await results_step(session, *await _chat(run_id, request, session), step_id)
    key = step.transcript_ref if step is not None else None
    text = await transcript_end(request.app.state.artifacts, key, TRANSCRIPT_BYTES) if key is not None else None
    if text is None:
        raise HTTPException(HTTPStatus.NOT_FOUND, f"Step {step_id} has no transcript this chat may read")
    return PlainTextResponse(text)

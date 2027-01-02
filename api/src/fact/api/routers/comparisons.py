"""
Comparisons' routes (`docs/spec/benchmarks.md`, Comparisons; `fact.core.comparisons`).

- `POST /api/v1/projects/{project}/comparisons` (**New comparison**, `project(write)`, audited `comparison.start`):
  setups, each a variant or the default on a pool, on benchmark tasks (`fact.api.comparison_asks`); its missing runs start
  as background runs after the response. `GET .../comparison-preview` takes the same as its query and says what that
  would run (a project read, signed in).
- `GET .../comparisons` (as each read here, anyone's on a public project): the project's comparisons, newest first, or
  those of one `experiment`, a page (`X-Total-Count`); `GET .../comparisons/{comparison_id}` one, with its results; `GET .../{comparison_id}/runs`
  its runs, newest first, a page.
- `POST .../comparisons/{comparison_id}/stop` (**Stop comparison**, `project(write)`, audited `comparison.stop`):
  nothing more starts, and its runs nothing else needs are stopped (`fact.api.comparison_stop`). Asked again, it asks
  those still going again; one that ended by itself is left as it is.
- `POST .../comparisons/{comparison_id}/analyze` (**Analyze**, `project(write)`, audited `comparison.analyze`): asks for
  the report of a comparison that ended (`fact.api.analysis_requests`), written once its runs ended and were scored. One
  that finished asks by itself; 409 while it goes on, while one is asked for, or when none of its runs counts.
"""

from typing import Annotated

from fact.api import audit
from fact.api.analysis_requests import request_analysis, start_scored
from fact.api.auth import USER
from fact.api.auth import chat_words as words
from fact.api.auth.chat_acts import ChatLevel, chat_act
from fact.api.auth.policy import project as project_policy
from fact.api.auth.resolvers import by_project
from fact.api.benchmark_config import benchmark_config
from fact.api.comparison_asks import asked, preview, start
from fact.api.comparison_reads import comparison_out, comparison_rows, comparison_runs
from fact.api.comparison_runs import counted_runs, scope_by_id
from fact.api.comparison_schemas import (
    ComparedRun,
    ComparisonAsk,
    ComparisonOut,
    ComparisonPreview,
    ComparisonRow,
    PreviewAsk,
)
from fact.api.comparison_steps import settle
from fact.api.comparison_stop import stop_unneeded
from fact.api.deps import get_session
from fact.api.lookups import project_or_404
from fact.api.routers.experiments import AnalysisAsked
from fact.api.routers.runs import TOTAL_HEADER
from fact.api.scheduler import start_ready
from fact.core.comparisons import Comparison, ComparisonEnding
from fact.core.db import changed_rows
from fact.core.model_columns import utcnow
from fact.core.models import Project
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.service import RPCError

router = APIRouter(prefix="/api/v1")

MAX_PAGE = 50  # comparisons of a page
MAX_RUNS = 200  # runs of a page
Session = Annotated[AsyncSession, Depends(get_session)]
Offset = Annotated[int, Query(ge=0)]
READ = [USER, project_policy("read", by_project(), anonymous=True)]
READ_SIGNED_IN = [USER, project_policy("read", by_project())]
WRITE = [USER, project_policy("write", by_project())]


def _total(what: str) -> dict[int | str, dict[str, object]]:
    header = {"description": f"How many {what} there are in all.", "schema": {"type": "integer"}}
    return {status.HTTP_200_OK: {"headers": {TOTAL_HEADER: header}}}


async def _found(session: AsyncSession, project: str, comparison_id: int) -> tuple[Project, Comparison]:
    """Return the project's comparison; 404 for none, or another project's."""
    owner = await project_or_404(session, project)
    row = await session.get(Comparison, comparison_id)
    if row is None or row.project_id != owner.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Project {project} has no comparison {comparison_id}")
    return owner, row


@router.get("/projects/{project}/comparison-preview", dependencies=READ_SIGNED_IN)
async def preview_comparison(
    project: str, ask: Annotated[PreviewAsk, Query()], request: Request, session: Session
) -> ComparisonPreview:
    """Say how many runs the comparison would make, how many are done already, how many are left and what they cost."""
    row = await project_or_404(session, project)
    config = await benchmark_config(request.app.state.settings, session, row)
    return await preview(session, (await asked(session, row, config, ask.ask())).scope)


@router.post(
    "/projects/{project}/comparisons",
    status_code=status.HTTP_201_CREATED,
    dependencies=[
        *WRITE,
        chat_act(
            ChatLevel.CONSEQUENCES,
            words.says("Start a comparison in {}", "Started a comparison in {}", words.SPENDS),
            starts_run=True,
        ),
    ],
)
async def start_comparison(
    project: str, body: ComparisonAsk, request: Request, session: Session, background: BackgroundTasks
) -> ComparisonOut:
    """Start a comparison: only the runs it misses are run, and one that misses none is finished at once."""
    owner = await project_or_404(session, project)
    settings = request.app.state.settings
    config = await benchmark_config(settings, session, owner)
    row = await start(session, await asked(session, owner, config, body), request.state.viewer.user_id)
    detail = {
        "experiment": row.experiment or None,
        "setups": [setup.model_dump() for setup in row.setups],
        "tasks": body.tasks,
        "runs_each": row.runs_each,
    }
    await audit.record(session, request, "comparison.start", str(row.id), project=owner, detail=detail)
    await session.commit()
    await settle(session, owner.id)
    await session.refresh(row)
    background.add_task(start_scored, request.app.state, owner.name)  # one that missed no run is reported on at once
    background.add_task(start_ready, request.app.state, owner.name)
    return await comparison_out(settings, session, owner, row)


@router.get("/projects/{project}/comparisons", dependencies=READ, responses=_total("comparisons"))
async def list_comparisons(  # noqa: PLR0913, PLR0917 - the route's parameters
    project: str,
    response: Response,
    session: Session,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE)] = MAX_PAGE,
    offset: Offset = 0,
    experiment: Annotated[str | None, Query(max_length=100)] = None,
) -> list[ComparisonRow]:
    """Return the project's comparisons, or an experiment's, newest first: a page of `limit` after `offset`."""
    row = await project_or_404(session, project)
    rows, total = await comparison_rows(session, row, experiment, limit=limit, offset=offset)
    response.headers[TOTAL_HEADER] = str(total)
    return rows


@router.get("/projects/{project}/comparisons/{comparison_id}", dependencies=READ)
async def read_comparison(project: str, comparison_id: int, request: Request, session: Session) -> ComparisonOut:
    """Return one comparison with what each setup measured against the reference, over every task and per task."""
    owner, row = await _found(session, project, comparison_id)
    return await comparison_out(request.app.state.settings, session, owner, row)


@router.get("/projects/{project}/comparisons/{comparison_id}/runs", dependencies=READ, responses=_total("runs"))
async def list_comparison_runs(  # noqa: PLR0913, PLR0917 - the route's parameters
    project: str,
    comparison_id: int,
    response: Response,
    session: Session,
    limit: Annotated[int, Query(ge=1, le=MAX_RUNS)] = 50,
    offset: Offset = 0,
) -> list[ComparedRun]:
    """Return the comparison's runs, newest first: a page of at most `limit` after `offset`."""
    _, row = await _found(session, project, comparison_id)
    runs, total = await comparison_runs(session, row, limit=limit, offset=offset)
    response.headers[TOTAL_HEADER] = str(total)
    return runs


@router.post(
    "/projects/{project}/comparisons/{comparison_id}/stop",
    dependencies=[
        *WRITE,
        chat_act(
            ChatLevel.CONSEQUENCES,
            words.says(
                "Stop a comparison of {}",
                "Stopped a comparison of {}",
                "The runs in progress are stopped; those that ended stay.",
            ),
        ),
    ],
)
async def stop_comparison(project: str, comparison_id: int, request: Request, session: Session) -> ComparisonOut:
    """Stop the comparison: nothing more starts, its runs in progress are stopped, those that ended stay."""
    owner, row = await _found(session, project, comparison_id)
    going = (Comparison.id == row.id, Comparison.ended_at.is_(None))  # one that ended meanwhile keeps its own end
    values = {"ended_at": utcnow(), "ending": ComparisonEnding.STOPPED, "stopped_by_user": request.state.viewer.user_id}
    stopped = await changed_rows(session, update(Comparison).where(*going).values(**values))
    if stopped:
        await audit.record(session, request, "comparison.stop", str(row.id), project=owner)
    await session.commit()
    try:
        await stop_unneeded(request.app.state, row.id)
    except RPCError as exc:
        detail = f"The comparison is stopped, but Temporal refused to stop the runs: stop it again ({exc})"
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail) from exc
    await session.refresh(row)
    return await comparison_out(request.app.state.settings, session, owner, row)


@router.post(
    "/projects/{project}/comparisons/{comparison_id}/analyze",
    status_code=status.HTTP_201_CREATED,
    dependencies=[
        *WRITE,
        chat_act(
            ChatLevel.CONSEQUENCES,
            words.says(
                "Have an agent report on a comparison of {}", "Had an agent report on a comparison of {}", words.SPENDS
            ),
            starts_run=True,
        ),
    ],
)
async def analyze_comparison(
    project: str, comparison_id: int, request: Request, session: Session, background: BackgroundTasks
) -> AnalysisAsked:
    """Have an agent report on a comparison that ended, once its runs ended and were scored; 409 while one is going."""
    owner, row = await _found(session, project, comparison_id)
    if row.ended_at is None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Comparison {comparison_id} is still going")
    counted = await counted_runs(session, [await scope_by_id(session, row.id)])
    if not counted:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"No run of comparison {comparison_id} counts: nothing to analyze"
        )
    state, user = request.app.state, request.state.viewer.user_id
    asked = await request_analysis(
        state, session, owner, row.experiment, row.scorers, user=user, comparison_id=comparison_id
    )
    await session.refresh(owner)  # the analysis's task or run may have rolled back
    detail = {"run_id": asked.run_id} if asked.run_id else {"runs_left_to_score": asked.runs_left}
    await audit.record(session, request, "comparison.analyze", str(comparison_id), project=owner, detail=detail)
    await session.commit()
    if asked.run_id is None:
        background.add_task(start_ready, state, owner.name)
    return AnalysisAsked(run_id=asked.run_id, runs_left_to_score=asked.runs_left)

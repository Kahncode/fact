"""
Run on a task (`docs/spec/experiments.md`, Run on a task): a live run of an experiment's variant on a picked task.

`POST /api/v1/projects/{project}/experiments/{name}/runs` (`project(write)`, audited `experiment.run`) takes the task's
key and the variant, and starts the run as Run now would (`start_task`, a person's start) with that variant forced
(`fact.api.forced_starts`): the project's other experiments are assigned as usual. With a `pool`, the run keeps to it
for its whole life, and waits while it is paused or has no runner. Any open task of the project, marked
ready or not; a person's start's refusals stand (a run going, an unfinished dependency, an ancestor not ready, text
not trusted, a task for a person, a closed task). 404 for an experiment the project does not declare, 422 for a variant
or a pool it does not have. The run is marked forced: no analysis counts it, and the experiment's page lists it apart.
"""

from http import HTTPStatus
from typing import Annotated

from fact.api import audit
from fact.api.auth import USER
from fact.api.auth import chat_words as words
from fact.api.auth.chat_acts import ChatLevel, chat_act
from fact.api.auth.policy import project as project_policy
from fact.api.auth.resolvers import by_project
from fact.api.authors import author_of
from fact.api.deps import get_session
from fact.api.experiments import declared
from fact.api.lookups import project_or_404
from fact.api.pools import read_member
from fact.api.projects import ref_of
from fact.api.routers.experiments import Name
from fact.api.scheduler import start_ready
from fact.api.start_task import RunStart, RunStarted, start_task
from fact.core.benchmarks import Forced
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]


class ExperimentRunIn(BaseModel):
    task_key: str = Field(min_length=1, max_length=300)  # an open task of the project, as its page shows it
    variant: str = Field(min_length=1, max_length=100)  # one of the experiment's variants
    pool: str | None = Field(default=None, max_length=200)  # the key of the pool it keeps to; None: by priority


@router.post(
    "/projects/{project}/experiments/{name}/runs",
    dependencies=[
        project_policy("write", by_project()),
        chat_act(
            ChatLevel.CONSEQUENCES,
            words.says("Start an experiment's run of {}", "Started an experiment's run of {}", words.SPENDS),
            starts_run=True,
        ),
    ],
    status_code=HTTPStatus.CREATED,
)
async def run_on_task(  # noqa: PLR0913, PLR0917 - what a route takes
    project: str,
    name: Name,
    body: ExperimentRunIn,
    request: Request,
    session: Session,
    background: BackgroundTasks,
) -> RunStarted:
    """Start a live run of the variant on the task; the start's refusals are `POST /runs`'s."""
    row = await project_or_404(session, project)
    experiments = await declared(request.app.state.settings, ref_of(row))
    if experiments is None:
        detail = f"The .fact/project.yaml of {row.name} cannot be read: fix it to run an experiment"
        raise HTTPException(HTTPStatus.UNPROCESSABLE_CONTENT, detail)
    config = experiments.get(name)
    if config is None:
        raise HTTPException(HTTPStatus.NOT_FOUND, f"Project {row.name} declares no experiment {name}")
    if body.variant not in config.variants:
        detail = f"Experiment {name} has no variant {body.variant}: {', '.join(config.variants)}"
        raise HTTPException(HTTPStatus.UNPROCESSABLE_CONTENT, detail)
    pools = [pool.name for pool in (await read_member(request.app.state.settings, ref_of(row))).pools]
    if body.pool is not None and body.pool not in pools:
        detail = f"Project {row.name} has no runner pool {body.pool}: {', '.join(pools)}"
        raise HTTPException(HTTPStatus.UNPROCESSABLE_CONTENT, detail)
    start = RunStart(task_key=body.task_key.strip(), project=row.name)
    started = await start_task(
        request.app.state,
        start,
        session,
        user=request.state.viewer.user_id,
        author=await author_of(request, session),
        forced=Forced(experiment=name, variant=body.variant),
        kept_pool=body.pool,
    )
    await session.refresh(row)  # a start rolls back when another takes its workflow id first
    detail = {"run_id": started.run_id, "task_key": start.task_key, "variant": body.variant, "pool": body.pool}
    await audit.record(session, request, "experiment.run", name, project=row, detail=detail)
    await session.commit()
    if started.waiting:
        background.add_task(start_ready, request.app.state, started.project)
    return started

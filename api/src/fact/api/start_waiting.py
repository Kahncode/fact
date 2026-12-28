"""
Complete the starts that waited for a runner to serve their project (`fact.api.waiting_starts`).

`start_next` calls it under the project's lease, before it grants a slot or starts a new task, so once per project at
a time: a person started these, so neither a pause nor a pool's cap holds them. It runs again whenever `start_next`
does: right after the start, as the project's version is made current on a runner (`routers/route_holds.py`), as a
runner's capacity comes back, and at the end of each foreman pass. Nothing is kept in the process.
"""

from http import HTTPStatus

from fact.api.route_start import NotServedError
from fact.api.start_task import RunStart, RunStarted, start_task
from fact.api.upgrade_hold import start_hold
from fact.api.waiting_starts import WaitingStart, give_up, waiting_runs
from fact.core.benchmarks import Forced
from fact.core.logging import get_logger
from fastapi import HTTPException
from starlette.datastructures import State

log = get_logger(__name__)

# GitHub, Temporal or a runner did not answer in time: the start is tried again
TRY_AGAIN = frozenset({HTTPStatus.BAD_GATEWAY, HTTPStatus.SERVICE_UNAVAILABLE})


async def start_waiting(state: State, project: str) -> RunStarted | None:
    """Start the oldest of the project's waiting runs that can start now; None when none could."""
    async with state.sessions() as session:
        waiting = [
            (
                run.id,
                RunStart(task_key=run.task_key, project=project, **WaitingStart(**run.waiting_start or {}).stored()),
                run.started_by_user,
                Forced.of(run.forced_experiment, run.forced_variant),
                run.kept_pool,
            )
            for run in await waiting_runs(session, project)
        ]
    for run_id, body, user, forced, pool in waiting:
        async with state.sessions() as session:
            try:
                return await start_task(state, body, session, user=user, forced=forced, kept_pool=pool, waiting=run_id)
            except HTTPException as exc:
                await session.rollback()
                if isinstance(exc, NotServedError):  # nor would the others' `route` calls be taken
                    log.info("starts_wait_for_runner", project=project, runs=len(waiting), detail=exc.detail)
                    return None
                if exc.status_code in TRY_AGAIN or await start_hold(session, project):
                    log.info("start_still_waiting", run_id=run_id, project=project, detail=exc.detail)
                    continue
                log.warning("waiting_start_refused", run_id=run_id, project=project, detail=exc.detail)
                await give_up(session, run_id, _said(exc))
            except Exception:  # the next `start_next` tries again; one must not stop the others
                log.exception("waiting_start_failed", run_id=run_id, project=project)
    return None


def _said(exc: HTTPException) -> str:
    detail: object = exc.detail
    return str(detail["message"]) if isinstance(detail, dict) and "message" in detail else str(detail)

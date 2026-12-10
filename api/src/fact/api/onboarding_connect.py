"""
Onboarding's `connect` stage, the API's side (`docs/spec/12-integrations.md`, A runner is connected during onboarding).

The `onboard` workflow opens a gate at stage `connect` beside its other stages and waits on it only before `activate`.
Before any config of the project is merged, the pool tokens route accepts the pool onboarding connects (`connect_pool`:
the one its home's `.fact/project.yaml` names, else the template's `default`), so Connect a runner makes its token
there. A heartbeat of an onboarding project's pool answers the gate (`answer_connect`, after the response; its data
the machine id); a gate already answered, or a run that has none open, is left alone. Connect later is a person
approving the same gate (`POST /runs/{id}/gates/{gate_id}`), whoever may answer `review`.
"""

from datetime import timedelta

from fact.api.onboarding import task_key
from fact.api.project_home import HomeConfigError, read_home_config
from fact.api.run_start import active_run_id
from fact.api.temporal import connect_temporal
from fact.core.enums import ProjectStatus, StepExecutor, StepStatus
from fact.core.factory_project import FACTORY_PROJECT
from fact.core.gates import ANSWER_GATE, GateAnswer, GateDecision
from fact.core.logging import get_logger
from fact.core.models import Project, Run, Step
from fact.core.onboarding import TEMPLATE_POOL
from fact.core.pools import pool_owner
from fact.core.settings import Settings
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State

log = get_logger(__name__)

CONNECT_STAGE = "connect"  # the `onboard` workflow's stage
MACHINE_ID = "machine_id"  # the answer's data: the machine whose heartbeat answered it
UPDATE_TIMEOUT = timedelta(seconds=8)


async def connect_pool(settings: Settings, project: Project) -> str:
    """
    Return the name of the pool an onboarding project connects a runner to, before any of its config is merged.

    The `runner_pool` its home's `.fact/project.yaml` names, else (no file, or one that does not parse: onboarding
    writes or repairs it) the template's `default`. `HomeAccessError` when the App cannot read the home.
    """
    try:
        return (await read_home_config(settings, project.home_repo)).runner_pool
    except HomeConfigError:
        return TEMPLATE_POOL


async def onboarding_owners(session: AsyncSession, pools: list[str]) -> list[str]:
    """Return the onboarding projects owning any of `pools`, by name."""
    owners = {pool_owner(p) for p in pools} - {""}
    if not owners:
        return []
    query = select(Project.name).where(Project.name.in_(owners), Project.status == ProjectStatus.ONBOARDING)
    return sorted(await session.scalars(query))


async def open_connect_gate(session: AsyncSession, project: str) -> tuple[Run, str] | None:
    """Return the project's onboarding run and the id of its open `connect` gate; None when it has none open."""
    run_id = await active_run_id(session, FACTORY_PROJECT, task_key(project))
    run = await session.get(Run, run_id) if run_id is not None else None
    if run is None:
        return None
    query = (
        select(Step)
        .where(Step.run_id == run.id, Step.stage_id == CONNECT_STAGE, Step.executor == StepExecutor.GATE)
        .where(Step.status == StepStatus.WAITING)
        .order_by(Step.attempt.desc())
        .limit(1)
    )
    step = await session.scalar(query)
    gate_id = (step.outputs or {}).get("gate_id") if step is not None else None
    return (run, str(gate_id)) if gate_id else None


async def answer_connect(state: State, project: str, machine_id: str) -> bool:
    """
    Answer the open `connect` gate of the project's onboarding run for `machine_id`'s heartbeat; whether it did.

    Never raises (it runs after the heartbeat's response): a gate answered meanwhile, or Temporal out of reach, is
    logged, and the pool's next heartbeat tries again while the gate is open.
    """
    try:
        async with state.sessions() as session:
            found = await open_connect_gate(session, project)
        if found is None:
            return False
        run, gate_id = found
        client = await connect_temporal(state.temporal)
        answer = GateAnswer(gate_id=gate_id, decision=GateDecision.APPROVE, data={MACHINE_ID: machine_id})
        handle = client.get_workflow_handle(run.workflow_id)
        await handle.execute_update(ANSWER_GATE, answer, rpc_timeout=UPDATE_TIMEOUT)
    except Exception as exc:  # noqa: BLE001 - an event's side effect: the next heartbeat tries again
        log.info("onboarding_connect_not_answered", project=project, machine_id=machine_id, error=str(exc))
        return False
    log.info("onboarding_connect_answered", project=project, run_id=run.id, gate_id=gate_id, machine_id=machine_id)
    return True

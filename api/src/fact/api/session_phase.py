"""
Where an interactive turn is, for `GET /runs/{id}/session`: the workflow's phase, and the agent step's own once it runs.

The workflow knows the phases it runs (the slot, the workspace, the restored session, the checkpoint: `SessionPhase`)
and says `starting_agent` once the turn's agent step started; from then on the step's heartbeat says more
(`requesting`, `answering`: `fact.core.gates.agent_phase`), read here from the run's pending `agent_step`. Best effort:
a describe Temporal refuses leaves the workflow's phase.
"""

from datetime import timedelta

from fact.core.activity_contract import AGENT_STEP
from fact.core.gates import SessionPhase, SessionState, SessionStatus, agent_phase
from fact.core.logging import get_logger
from temporalio.client import WorkflowHandle
from temporalio.service import RPCError

log = get_logger(__name__)


async def with_agent_phase(handle: WorkflowHandle, session: SessionStatus, rpc_timeout: timedelta) -> SessionStatus:
    """Return `session` with its running agent step's phase, when the workflow says the agent is starting."""
    if session.state != SessionState.THINKING or session.phase != SessionPhase.STARTING_AGENT:
        return session
    try:
        described = await handle.describe(rpc_timeout=rpc_timeout)
    except RPCError as exc:
        log.warning("session_phase_unread", workflow_id=handle.id, error=str(exc))
        return session
    for pending in described.raw_description.pending_activities:
        if pending.activity_type.name != AGENT_STEP or not pending.HasField("heartbeat_details"):
            continue
        details = await described.data_converter.decode(pending.heartbeat_details.payloads)
        if (phase := agent_phase(details)) is not None:
            return session.model_copy(update={"phase": phase})
    return session

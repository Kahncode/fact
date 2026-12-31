"""
A chat's state (`ChatState`; `docs/spec/ui-chats.md`, The list): what its run, its conversation and its session say.

`chat_state` is the one rule, the first match first, which the open chat's header applies too (`web/src/lib/chat-state.ts`):

- the chat has a request open (`fact.api.chat_requests`): `your_turn`, whatever its run does;
- its run succeeded, which leaves a chat in the list only while its PR is open: `in_review`; it ended otherwise: `draft`;
- nobody spoke yet in this run, or the person spoke last: `answering`;
- the session's turn (one the agent started by itself included) or its Apply runs: `answering`; its commit runs:
  `committing_plan`, or `opening_pr` when it opens a PR and writes nothing else (`_opens_pr_alone`); it saves its draft: `saving_draft`;
- the run is in no session any more, its step ended: it finishes its commit, `committing_plan` or `opening_pr`;
- the session waits and may commit: `ready_to_commit` or `ready_for_pr`, unless its last commit failed (`commit_error`,
  until the agent says the plan is complete again);
- else `your_turn`, also when the status cannot be read.

Only the workflow knows what its session does, so `read_statuses` asks it, for the open runs where the agent or fact spoke
last alone. A chat going on by itself (`WORKING`) whose run is paused (`fact.api.run_holds.paused_runs`) is `paused`;
one that waits on the person stays so.

`reply_state` says what a reply asks of the person as it is recorded, for their devices and the cards of fact in front
(`fact.api.push`), who hear of it before the session waits again.
"""

import asyncio
from typing import Any

from fact.api.chat_schemas import ChatState, ReadyState
from fact.api.temporal import TemporalConnection, run_client
from fact.core.enums import RunOutcome, RunStatus
from fact.core.gates import STATUS, SessionPhase, SessionState, SessionStatus, WorkflowStatus
from fact.core.logging import get_logger
from fact.core.models import Run
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.client import WorkflowHandle

log = get_logger(__name__)

STATUS_TIMEOUT = 3.0  # seconds a chat's status query may take before it reads `your_turn`
WORKING: frozenset[ChatState] = frozenset({"answering", "committing_plan", "opening_pr", "saving_draft"})


async def read_statuses(
    temporal: TemporalConnection, session: AsyncSession, runs: list[Run]
) -> dict[str, WorkflowStatus]:
    """Return the workflow status of each of `runs`, by run id, asked at once; one that cannot be read is left out."""
    handles = []
    for run in runs:
        try:
            client = await run_client(temporal, session, run)
        except Exception as exc:  # noqa: BLE001 - Temporal out of reach: the chat reads `your_turn`
            log.debug("chat_status_unreachable", run_id=run.id, error=str(exc))
            continue
        handles.append((run.id, client.get_workflow_handle(run.workflow_id)))

    async def read(run_id: str, handle: WorkflowHandle[Any, Any]) -> WorkflowStatus | None:
        try:
            return await asyncio.wait_for(handle.query(STATUS, result_type=WorkflowStatus), STATUS_TIMEOUT)
        except Exception as exc:  # noqa: BLE001 - a status that cannot be read: the chat reads `your_turn`
            log.debug("chat_status_failed", run_id=run_id, error=str(exc))
            return None

    found = await asyncio.gather(*(read(run_id, handle) for run_id, handle in handles))
    return {run_id: status for (run_id, _), status in zip(handles, found, strict=True) if status is not None}


def _opens_pr_alone(live: SessionStatus) -> bool:
    """Whether the session's commit opens its `.fact/` PR and writes nothing else: its proposal holds the PR alone."""
    output = live.output or {}
    writes = any(output.get(key) for key in ("create", "edit", "close", "commit_title"))
    return output.get("fact_pr") is not None and not writes


def _session_state(status: WorkflowStatus | None) -> ChatState:
    """Return the state of an open chat where the agent or fact spoke last, from its workflow's status."""
    if status is None:
        return "your_turn"
    live = status.session
    pr_alone = live is not None and _opens_pr_alone(live)
    if live is None or live.state == SessionState.COMMITTING:
        return "opening_pr" if pr_alone else "committing_plan"
    if live.state in {SessionState.THINKING, SessionState.APPLYING}:
        return "answering"
    if live.state == SessionState.STOPPING:
        return "saving_draft"
    if live.can_commit and live.commit_error is None:
        return "ready_for_pr" if pr_alone else "ready_to_commit"
    return "your_turn"


def chat_state(run: Run, status: WorkflowStatus | None, *, agent_spoke: bool, asks: bool = False) -> ChatState:
    """
    Return the state of the chat whose last run is `run`, pauses aside.

    `asks`: its agent waits for its person to allow something. `agent_spoke`: the agent or fact spoke last in
    it. `status`: its workflow's, None when it was not or cannot be read.
    """
    if asks:
        return "your_turn"
    if run.status == RunStatus.FINISHED:
        return "in_review" if run.outcome == RunOutcome.SUCCEEDED else "draft"
    return _session_state(status) if agent_spoke else "answering"


def reply_state(status: WorkflowStatus | None) -> ReadyState | None:
    """
    Return the state the last reply of an open chat leaves it in, None while the chat goes on by itself.

    A reply is recorded before its turn ends and is saved after it, so a plan its agent called complete is ready to
    commit from then on, unless it has a `.fact/` change, whose check runs first. `status`: its workflow's, None when it
    cannot be read.
    """
    if status is None:
        return "your_turn"
    live = status.session
    if live is None or _goes_on(live):
        return None
    if live.commit_error is not None:
        return "your_turn"
    if _opens_pr_alone(live):
        return "ready_for_pr" if live.can_commit else "your_turn"
    unsaved = live.state == SessionState.THINKING or live.saving
    changes_fact = (live.output or {}).get("fact_pr") is not None
    completes = live.plan_complete and not live.questions and unsaved and not changes_fact
    return "ready_to_commit" if live.can_commit or completes else "your_turn"


def _goes_on(live: SessionStatus) -> bool:
    """Whether the session goes on without the person after its last reply: a queued message, its own turn, its end."""
    match live.state:
        case SessionState.STOPPING:
            return True
        case SessionState.COMMITTING:
            return live.commit_error is None
        case SessionState.THINKING if live.phase != SessionPhase.ANSWERING:
            return True
    return live.queued is not None

"""
The seeded API's planning runs, for the Playwright scenario that opens New task, sends a message and applies.

There is no worker: a planning start (`workflows.plan: plan` in the demo project) is recorded running at its `plan`
step, with the planner's opening reply in the task's conversation, and its interactive step is kept here, in memory, as
the `plan` workflow would keep it. A message gets a reply carrying a proposal (a parent and one sub-issue); an edit
replaces the proposal; Apply says what it created (made-up issue numbers, nothing is written to the fake GitHub);
Finish ends the run `succeeded`. The status query answers the step's `SessionStatus`.
"""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from http import HTTPStatus
from typing import Any

import httpx
from fact.core.gates import SessionAction, SessionActionType, SessionState, SessionStatus
from fact.core.types import RunInput
from fastapi import HTTPException

WORKFLOW = "plan"
STAGE = "plan"
MANIFEST = [{"id": STAGE, "label": "Plan", "executor": "agent"}]
OPENING = (
    "I read the task against the code.\n\n**Round 1**\n\n"
    "1.1 Should the export cover archived items too? Recommended: no, they are rarely needed.\n"
    "1.2 Which priority? Recommended: medium."
)
REPLY = "Here is a first breakdown: a parent holding the plan and one sub-issue that builds the export."
PROPOSAL: dict[str, Any] = {
    "create": [
        {
            "ref": "parent",
            "title": "feat: export items as CSV",
            "body": "## Goal\n\nExport items as CSV.",
            "labels": ["type:epic"],
            "ready": False,
        },
        {
            "ref": "export",
            "title": "feat(api): the CSV export route",
            "body": "## Goal\n\nThe route.\n\n## Do\n\nAdd `GET /export.csv`.",
            "acceptance_criteria": ["`GET /export.csv` answers the items as CSV"],
            "labels": ["type:feature", "complexity:standard"],
            "parent": "parent",
            "ready": True,
        },
    ],
    "edit": [],
}
FIRST_ISSUE = 100  # the made-up issues an Apply "creates"
STARTING: set[asyncio.Task[None]] = set()  # the starts being recorded, kept from the garbage collector


@dataclass
class _Session:
    run_id: str
    turns: int = 1
    reply: str = OPENING
    output: dict[str, Any] | None = None
    applied: dict[str, Any] | None = None
    messages: int = 0
    issues: dict[str, str] = field(default_factory=dict)

    def status(self) -> SessionStatus:
        return SessionStatus(
            stage_id=STAGE,
            state=SessionState.WAITING,
            turns=self.turns,
            reply=self.reply,
            output=self.output,
            session_id="seeded-session",
            can_apply=self.output is not None,
            applied=self.applied,
        )


SESSIONS: dict[str, _Session] = {}  # by workflow id


def _ok(response: httpx.Response) -> Any:  # noqa: ANN401
    if response.status_code not in {HTTPStatus.OK, HTTPStatus.CREATED}:
        msg = f"{response.request.method} {response.request.url} answered {response.status_code}: {response.text}"
        raise RuntimeError(msg)
    return response.json()


def record_start(client: Callable[[], httpx.AsyncClient], workflow: str, workflow_id: str, start: RunInput) -> None:
    """For a planning start, record its run at its `plan` step with the opening reply, once the run is stored."""
    if workflow != WORKFLOW:
        return
    session = _Session(run_id=start.run_id)
    SESSIONS[workflow_id] = session
    task = asyncio.get_running_loop().create_task(_started(client, session))
    STARTING.add(task)
    task.add_done_callback(STARTING.discard)


async def _started(client: Callable[[], httpx.AsyncClient], session: _Session) -> None:
    async with client() as api:
        for _ in range(50):  # the start's request commits the run after Temporal accepted it
            await asyncio.sleep(0.1)
            if (await api.get(f"/api/v1/runs/{session.run_id}")).status_code == HTTPStatus.OK:
                break
        now = datetime.now(UTC).isoformat()
        update = {"status": "running", "manifest": MANIFEST, "started_at": now}
        _ok(await api.patch(f"/api/v1/runs/{session.run_id}", json=update))
        step = {"stage_id": STAGE, "executor": "agent", "started_at": now}
        step_id = _ok(await api.post(f"/api/v1/runs/{session.run_id}/steps", json=step))["id"]
        _ok(await api.patch(f"/api/v1/steps/{step_id}", json={"status": "finished", "outcome": "passed"}))
        await _say(api, session, "agent", "Plan", OPENING)


async def _say(api: httpx.AsyncClient, session: _Session, author_type: str, author: str, body: str) -> None:
    """Record a message in the task's conversation, as the workflow's `record_message` would."""
    session.messages += 1
    message = {
        "author_type": author_type,
        "author": author,
        "source": "session",
        "body": body,
        "stage_id": STAGE,
        "at": datetime.now(UTC).isoformat(),
    }
    _ok(await api.put(f"/api/v1/runs/{session.run_id}/messages/m{session.messages}", json=message))


def status(workflow_id: str) -> SessionStatus | None:
    session = SESSIONS.get(workflow_id)
    return None if session is None else session.status()


async def act(api: httpx.AsyncClient, workflow_id: str, action: SessionAction) -> None:
    """Take a person's action as the `plan` workflow's interactive step would, its turn answered at once."""
    session = SESSIONS.get(workflow_id)
    if session is None:
        raise HTTPException(HTTPStatus.CONFLICT, "no interactive step is waiting for you")
    if action.action == SessionActionType.SEND:
        await _say(api, session, "person", action.author or "you", action.text)
        session.turns, session.reply, session.output = session.turns + 1, REPLY, session.output or PROPOSAL
        await _say(api, session, "agent", "Plan", REPLY)
    elif action.action == SessionActionType.EDIT:
        session.output = action.output
    elif action.action == SessionActionType.APPLY:
        await _apply(api, session)
    else:
        SESSIONS.pop(workflow_id)
        _ok(await api.patch(f"/api/v1/runs/{session.run_id}", json={"status": "finished", "outcome": "succeeded"}))


async def _apply(api: httpx.AsyncClient, session: _Session) -> None:
    if session.output is None:
        raise HTTPException(HTTPStatus.CONFLICT, "there is no output to apply yet")
    for task in session.output.get("create", []):
        number = FIRST_ISSUE + len(session.issues)
        session.issues.setdefault(task["ref"], f"gh:example/demo#{number}")
    created = {task["ref"]: session.issues[task["ref"]] for task in session.output.get("create", [])}
    session.applied = {"created": created, "edited": [edit["key"] for edit in session.output.get("edit", [])]}
    await _say(api, session, "fact", "fact", "Created " + ", ".join(created.values()))

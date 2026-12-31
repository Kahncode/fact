"""
The seeded API's planning runs, for the Playwright scenario of the planning page (New task, Commit plan, Discard).

There is no worker: a planning start (`workflows.chat: chat` in the demo project) is recorded running at its `chat`
step, with the planner's opening reply and its two questions in the task's conversation, and its interactive step is kept here, in memory, as
the `chat` workflow would keep it. A message gets a reply carrying a proposal (a parent and one sub-issue) that says the
plan is complete, stored as the run's `proposal` output, and a planning checkpoint that changed one spec file
(`outputs.changes`); an edit replaces the proposal; Pause ends the run `stopped`, keeping its draft; Commit plan says
what it created (made-up issue numbers, nothing is written to the fake GitHub), records the `tasks` output and ends
the run `succeeded`. Discard cancels an open run (`cancel`), which ends it `stopped`; a message to a draft starts a new
run that takes the stored proposal, the message recorded before its reply. The status query answers the step's `SessionStatus`.
"""

import asyncio
from collections.abc import Awaitable, Callable, Coroutine, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from http import HTTPStatus
from typing import Any, Protocol

import httpx
from fact.core.chat_files import ChatFile
from fact.core.chat_questions import ChatQuestion, QuestionAnswer
from fact.core.gates import SessionAction, SessionActionType, SessionState, SessionStatus
from fact.core.types import RunInput
from fastapi import HTTPException

WORKFLOW = "chat"
STAGE = "chat"
MANIFEST = [{"id": STAGE, "label": "Chat", "executor": "agent"}]
OPENING = "I read the task against the code. The spec says nothing of archived items."
QUESTIONS = [
    ChatQuestion.model_validate(
        {
            "text": "Should the export cover archived items too?",
            "options": [
                {"label": "No", "meaning": "They are rarely needed.", "recommended": True},
                {"label": "Yes", "meaning": "The file then holds everything."},
            ],
        }
    ),
    ChatQuestion.model_validate(
        {
            "text": "Which priority?",
            "options": [
                {"label": "Medium", "meaning": "In its turn.", "recommended": True},
                {"label": "High", "meaning": "Before the others."},
            ],
        }
    ),
]
REPLY = "Here is a first breakdown: a parent holding the plan and one sub-issue that builds the export."
PROPOSAL: dict[str, Any] = {
    "commit_title": "docs(spec): items export as CSV, archived ones left out",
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
SPEC = "spec/export.md"
SPEC_DIFF = (
    f"diff --git a/{SPEC} b/{SPEC}\nnew file mode 100644\n--- /dev/null\n+++ b/{SPEC}\n"
    "@@ -0,0 +1,3 @@\n+# Export\n+\n+Items export as CSV, archived ones left out.\n"
)
FIRST_ISSUE = 100  # the made-up issues a commit "creates"
STARTING: set[asyncio.Task[None]] = set()  # the starts being recorded, kept from the garbage collector


class Conversing(Protocol):
    """A seeded session: its run, and the messages it recorded so far, which name the next one."""

    run_id: str
    messages: int


@dataclass
class _Session:
    run_id: str
    turns: int = 1
    reply: str = OPENING
    output: dict[str, Any] | None = None
    plan_complete: bool = False
    messages: int = 0
    questions: list[ChatQuestion] = field(default_factory=lambda: list(QUESTIONS))  # until a message
    issues: dict[str, str] = field(default_factory=dict)

    def status(self) -> SessionStatus:
        return SessionStatus(
            stage_id=STAGE,
            state=SessionState.WAITING,
            turns=self.turns,
            reply=self.reply,
            output=self.output,
            session_id="seeded-session",
            plan_complete=self.plan_complete,
            can_commit=self.plan_complete and self.output is not None,
            questions=self.questions,
        )


SESSIONS: dict[str, _Session] = {}  # by workflow id


def ok(response: httpx.Response) -> Any:  # noqa: ANN401
    if response.status_code not in {HTTPStatus.OK, HTTPStatus.CREATED}:
        msg = f"{response.request.method} {response.request.url} answered {response.status_code}: {response.text}"
        raise RuntimeError(msg)
    return response.json()


def record_start(client: Callable[[], httpx.AsyncClient], workflow: str, workflow_id: str, start: RunInput) -> None:
    """For a planning start, record its run at its `plan` step with the opening reply, once the run is stored."""
    if workflow != WORKFLOW:
        return
    session = _Session(run_id=start.run_id, output=start.proposal)  # a continued session takes its stored proposal
    SESSIONS[workflow_id] = session
    message = start.resume_message  # a message to a draft: the person's, then the planner's answer to it

    async def opening(api: httpx.AsyncClient) -> None:
        if message is not None:
            await say(
                api, session, "person", message.author, message.text, answers=message.answers, files=message.files
            )
        await say(api, session, "agent", "Plan", OPENING, questions=QUESTIONS)

    keep(started(client, session.run_id, opening, MANIFEST))


def keep(coroutine: Coroutine[Any, Any, None]) -> None:
    """Run `coroutine` in the background, kept from the garbage collector and cancelled by `stop`."""
    task = asyncio.get_running_loop().create_task(coroutine)
    STARTING.add(task)
    task.add_done_callback(STARTING.discard)


async def started(
    client: Callable[[], httpx.AsyncClient],
    run_id: str,
    opening: Callable[[httpx.AsyncClient], Awaitable[None]],
    manifest: list[dict[str, str]],
) -> None:
    """Record the run running at its interactive step (the manifest's first stage), then its opening turn's message."""
    async with client() as api:
        for _ in range(50):  # the start's request commits the run after Temporal accepted it
            await asyncio.sleep(0.1)
            if (await api.get(f"/api/v1/runs/{run_id}")).status_code == HTTPStatus.OK:
                break
        now = datetime.now(UTC).isoformat()
        update = {"status": "running", "manifest": manifest, "started_at": now}
        ok(await api.patch(f"/api/v1/runs/{run_id}", json=update))
        step = {"stage_id": manifest[0]["id"], "executor": "agent", "started_at": now}
        step_id = ok(await api.post(f"/api/v1/runs/{run_id}/steps", json=step))["id"]
        ok(await api.patch(f"/api/v1/steps/{step_id}", json={"status": "finished", "outcome": "passed"}))
        await opening(api)


async def say(  # noqa: PLR0913 - a message's fields
    api: httpx.AsyncClient,
    session: Conversing,
    author_type: str,
    author: str,
    body: str,
    *,
    stage: str = STAGE,
    questions: Sequence[ChatQuestion] = (),
    answers: Sequence[QuestionAnswer] = (),
    files: Sequence[ChatFile] = (),
) -> None:
    """Record a message in the task's conversation, as the workflow's `record_message` would."""
    session.messages += 1
    message = {
        "author_type": author_type,
        "author": author,
        "source": "session",
        "body": body,
        "stage_id": stage,
        "questions": [each.model_dump() for each in questions],
        "answers": [each.model_dump() for each in answers],
        "files": [each.model_dump() for each in files],
        "at": datetime.now(UTC).isoformat(),
    }
    ok(await api.put(f"/api/v1/runs/{session.run_id}/messages/m{session.messages}", json=message))


def status(workflow_id: str) -> SessionStatus | None:
    session = SESSIONS.get(workflow_id)
    return None if session is None else session.status()


async def act(api: httpx.AsyncClient, workflow_id: str, action: SessionAction) -> None:
    """Take a person's action as the `chat` workflow's interactive step would, its turn answered at once."""
    session = SESSIONS.get(workflow_id)
    if session is None:
        raise HTTPException(HTTPStatus.CONFLICT, "no interactive step is waiting for you")
    if action.action == SessionActionType.SEND:
        await say(
            api, session, "person", action.author or "you", action.text, answers=action.answers, files=action.files
        )
        session.questions = []
        session.turns, session.reply, session.output = session.turns + 1, REPLY, session.output or PROPOSAL
        session.plan_complete = True
        await _store_proposal(api, session)
        await _checkpoint(api, session)
        await say(api, session, "agent", "Plan", REPLY)
    elif action.action == SessionActionType.EDIT:
        session.output = action.output
        await _store_proposal(api, session)
    elif action.action == SessionActionType.COMMIT:
        await _commit(api, workflow_id, session)
    elif action.action == SessionActionType.PAUSE:  # the run ends `stopped`: the session lives on as its draft
        await cancel(api, workflow_id)
    else:
        raise HTTPException(
            HTTPStatus.CONFLICT, "a planning session ends with Commit plan: it takes no Apply or Finish"
        )


async def cancel(api: httpx.AsyncClient, workflow_id: str) -> None:
    """End the run `stopped` (Pause, or Discard's cancel), its conversation and stored proposal kept."""
    session = SESSIONS.pop(workflow_id, None)
    if session is not None:
        ok(await api.patch(f"/api/v1/runs/{session.run_id}", json={"status": "finished", "outcome": "stopped"}))


async def _store_proposal(api: httpx.AsyncClient, session: _Session) -> None:
    """Store the proposal as the run's `proposal` output, as the step does after every turn and edit."""
    body = {"output_type": "proposal", "data": session.output or {}}
    ok(await api.put(f"/api/v1/runs/{session.run_id}/outputs/proposal", json=body))


async def _checkpoint(api: httpx.AsyncClient, session: _Session) -> None:
    """Record a planning checkpoint whose work branch changes one spec file, for the Spec tab."""
    now = datetime.now(UTC).isoformat()
    step = {"stage_id": "checkpoint", "executor": "shell", "started_at": now, "attempt": session.turns}
    step_id = ok(await api.post(f"/api/v1/runs/{session.run_id}/steps", json=step))["id"]
    changes = [{"repo": "example/demo", "path": SPEC, "status": "A", "diff": SPEC_DIFF}]
    update = {"status": "finished", "outcome": "passed", "outputs": {"pushed": {}, "changes": changes}}
    ok(await api.patch(f"/api/v1/steps/{step_id}", json=update))


async def _commit(api: httpx.AsyncClient, workflow_id: str, session: _Session) -> None:
    if session.output is None or not session.plan_complete:
        raise HTTPException(HTTPStatus.CONFLICT, "the planner has not said its plan is complete")
    for task in session.output.get("create", []):
        number = FIRST_ISSUE + len(session.issues)
        session.issues.setdefault(task["ref"], f"gh:example/demo#{number}")
    created = {task["ref"]: session.issues[task["ref"]] for task in session.output.get("create", [])}
    edited = [edit["key"] for edit in session.output.get("edit", [])]
    await say(api, session, "fact", "fact", "Created " + ", ".join(created.values()))
    tasks = {"output_type": "tasks", "data": {"created": created, "edited": edited}}
    ok(await api.put(f"/api/v1/runs/{session.run_id}/outputs/tasks", json=tasks))
    SESSIONS.pop(workflow_id)
    ok(await api.patch(f"/api/v1/runs/{session.run_id}", json={"status": "finished", "outcome": "succeeded"}))


async def stop() -> None:
    """Cancel the starts still being recorded and forget every session, before the seeded API resets."""
    for task in STARTING:
        task.cancel()
    await asyncio.gather(*STARTING, return_exceptions=True)
    SESSIONS.clear()

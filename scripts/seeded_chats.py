"""
The seeded API's chats (`docs/spec/ui-chats.md`, Chats): one planning chat of `demo` in each state.

Each is a planning session task (`fact:demo/plan-<n>`, made as New task makes one) with a planning run and its
conversation, seeded through the API's own routes: `answering` (the run open, the person spoke last), `your_turn` (the
agent spoke last), `ready_to_commit` (the same, and the stand-in for Temporal answers its status query with a complete
plan, `status`) and `draft` (the run ended `stopped`, its proposal kept). None was opened, so those the agent spoke
last in are unread. The draft's last message shows a page (`PAGE`), which a scenario opens. Their messages are on days before Insights' 30 days, newest first Archive old runs (answering), then
Rename the queue states, Retry flaky checks once and Group runs by workflow (the draft), so a chat a scenario starts is
the newest.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import httpx
from fact.api.planning_sessions import create_session_task
from fact.core.chat_files import PAGE_TYPE, ChatFile, chat_file_key
from fact.core.chat_questions import ChatQuestion
from fact.core.gates import SessionState, SessionStatus
from fact.core.models import Run
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

WORKFLOW = "plan"
STAGE = "plan"
MANIFEST = [{"id": STAGE, "label": "Plan", "executor": "agent"}]
# before Insights' 30 days and the history's days, so the seeded numbers stay as they were
DAY = datetime.now(UTC).replace(hour=9, minute=0, second=0, microsecond=0) - timedelta(days=40)
PROPOSAL: dict[str, Any] = {
    "create": [{"ref": "group", "title": "feat(web): group runs by workflow", "body": "## Goal\n\nGroup them."}],
    "edit": [],
}

ASKED = tuple(
    ChatQuestion.model_validate(each)
    for each in (
        {
            "text": "Should Blocked become Waiting?",
            "options": [
                {"label": "Yes, with what it waits for", "meaning": 'Such as "Waiting on #228".', "recommended": True},
                {"label": "Yes, the word alone", "meaning": "Shorter, but the reason takes a click."},
                {"label": "No, keep both", "meaning": "Blocked for tasks, Waiting for runs."},
            ],
        },
        {
            "text": "Which pages change with it?",
            "several": True,
            "options": [
                {"label": "The queue", "meaning": "Where the two words meet.", "recommended": True},
                {"label": "The task's page", "meaning": "Its state, at the top.", "recommended": True},
                {"label": "The Inbox", "meaning": "Its cards name the state."},
            ],
        },
        {"text": "What do you call it when you talk about it?"},
    )
)

PAGE_FILE = "runs.html"
PAGE = """<!doctype html>
<html lang="en">
<style>
  body { font: 16px system-ui, sans-serif; margin: 0; padding: 16px; }
  section { border: 1px solid #ccc; border-radius: 6px; margin-top: 12px; padding: 12px; min-height: 160px; }
</style>
<h1>Runs by workflow</h1>
<button type="button">Show failed</button>
<p id="state">All runs</p>
<section>implement: 12 runs</section>
<section>plan: 4 runs</section>
<section>ci-fix: 3 runs</section>
<script>
  document.querySelector("button").addEventListener("click", () => {
    document.getElementById("state").textContent = "Failed runs";
  });
</script>
</html>
"""
DRAFT_REPLY = (
    f"Which view first?\n\n![The runs grouped by workflow](chat-files/{PAGE_FILE})\n\nEach group opens on its own."
)


@dataclass(frozen=True)
class _Chat:
    state: Literal["answering", "your_turn", "ready_to_commit", "draft"]
    title: str
    said: tuple[tuple[str, str], ...]  # (author type, body) in order
    day: int  # days after DAY of its last message
    questions: tuple[ChatQuestion, ...] = ()  # what its last message asks
    files: tuple[ChatFile, ...] = ()  # what its last message shows, each holding `PAGE`


CHATS = [
    _Chat(
        "draft",
        "Group runs by workflow",
        (("person", "Group runs by workflow"), ("agent", DRAFT_REPLY)),
        0,
        files=(ChatFile(id="5eed", name=PAGE_FILE, media_type=PAGE_TYPE, size=len(PAGE)),),
    ),
    _Chat(
        "ready_to_commit",
        "Retry flaky checks once",
        (("person", "Retry flaky checks once"), ("agent", "The plan is complete: one task, ready to commit.")),
        1,
    ),
    _Chat(
        "your_turn",
        "Rename the queue states",
        (("person", "Rename the queue states"), ("agent", "Blocked and Waiting read the same in the queue.")),
        2,
        ASKED,
    ),
    _Chat(
        "answering",
        "Archive old runs",
        (("person", "Archive old runs"), ("agent", "Which age?"), ("person", "90 days")),
        3,
    ),
]


def workflow_id(chat: _Chat) -> str:
    return f"seed-chat-{chat.state}"


def status(workflow: str) -> SessionStatus | None:
    """Answer an open seeded chat's status query: waiting for the person, complete for `ready_to_commit`."""
    chat = next((chat for chat in CHATS if workflow_id(chat) == workflow and chat.state != "draft"), None)
    if chat is None:
        return None
    ready = chat.state == "ready_to_commit"
    return SessionStatus(
        stage_id=STAGE,
        state=SessionState.THINKING if chat.state == "answering" else SessionState.WAITING,
        turns=len(chat.said) // 2 + 1,
        reply=chat.said[-1][1],
        output=PROPOSAL if ready else None,
        session_id="seeded-session",
        plan_complete=ready,
        can_commit=ready,
        questions=list(chat.questions),
    )


async def seed_chats(client: httpx.AsyncClient, sessions: async_sessionmaker[AsyncSession], project: str) -> None:
    """Seed `CHATS` in `project`: a session task, its planning run and its conversation each."""
    for chat in CHATS:
        async with sessions() as session:
            task = await create_session_task(session, project, chat.said[0][1], title=chat.title)
        run_id = await _seed(client, project, task.key, chat)
        async with sessions() as session:  # created on its day, not today: Insights' last 7 days stay as seeded
            run = await session.get(Run, run_id)
            if run is not None:
                run.created_at = DAY + timedelta(days=chat.day) - timedelta(minutes=len(chat.said) + 1)
                await session.commit()


async def _seed(client: httpx.AsyncClient, project: str, key: str, chat: _Chat) -> str:
    body = {
        "project": project,
        "workflow_id": workflow_id(chat),
        "task_key": key,
        "workflow_type": WORKFLOW,
        "trigger": "plan",
    }
    run = await _send(client, "POST", "/api/v1/run-records", body)
    last = DAY + timedelta(days=chat.day)
    first = last - timedelta(minutes=len(chat.said))
    update = {"status": "running", "manifest": MANIFEST, "started_at": first.isoformat()}
    await _send(client, "PATCH", f"/api/v1/runs/{run['id']}", update)
    for file in chat.files:
        key = chat_file_key(run["id"], file.id, file.name)
        (await client.put(f"/api/v1/artifacts/{key}", content=PAGE.encode())).raise_for_status()
    for n, (author_type, text) in enumerate(chat.said, start=1):
        message = {
            "author_type": author_type,
            "author": "Plan" if author_type == "agent" else "you",
            "source": "session",
            "body": text,
            "stage_id": STAGE,
            "questions": [each.model_dump() for each in chat.questions] if n == len(chat.said) else [],
            "files": [each.model_dump() for each in chat.files] if n == len(chat.said) else [],
            "at": (first + timedelta(minutes=n)).isoformat(),
        }
        await _send(client, "PUT", f"/api/v1/runs/{run['id']}/messages/m{n}", message)
    if chat.state == "draft":
        proposal = {"output_type": "proposal", "data": PROPOSAL}
        await _send(client, "PUT", f"/api/v1/runs/{run['id']}/outputs/proposal", proposal)
        ended = {"status": "finished", "outcome": "stopped", "ended_at": last.isoformat()}
        await _send(client, "PATCH", f"/api/v1/runs/{run['id']}", ended)
    return run["id"]


async def _send(client: httpx.AsyncClient, method: str, url: str, body: dict[str, Any]) -> Any:  # noqa: ANN401
    response = await client.request(method, url, json=body)
    response.raise_for_status()
    return response.json()

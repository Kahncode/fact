"""
The seeded API's live step, for the Playwright scenario that follows a step's output.

`fact:demo/seed-live` is running its `implement` agent step, with a log and a transcript (fact's events) started, so a
scenario can write them again, longer (`PUT /api/v1/artifacts/<key>`), and see the output follow without a reload. The step received two instructions (`steps.instructions`): one for the next run in its context, and an Add
instruction while it ran whose stack trace is wider than the panel, for the Instructions tab in both themes.

Its task is in the task mirror, as every task with a run is: Home's Running lists tasks, not runs.
"""

import json
from datetime import UTC, datetime
from http import HTTPStatus

import httpx
from fact.core.task_mirror_models import MirroredTask
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

LIVE_RUN = {"workflow_id": "seed-live", "task_key": "fact:demo/seed-live"}
LIVE_TITLE = "Fix the widget"
# the current version of `standard`, as the loop run's and the history's v2 (`seeded_history.py`)
LIVE_MANIFEST = [
    {"id": "implement", "label": "Implement", "executor": "agent"},
    {"id": "checks", "label": "Checks", "executor": "shell", "loops_to": "implement"},
    {"id": "wait_for_review", "label": "Wait for review", "executor": "gate"},
]
SESSION = "seed-live-session"
# fact's transcript events (`fact.core.harness_protocol`), what the step's transcript shows: its notices too, a row of
# each look (info, warning, error, unknown), a folded line with a failed call and one with an edit (its diff), for the
# themes scenario
EVENTS = [
    {"event": "message", "role": "user", "text": "Fix the widget."},
    {"event": "session", "session_id": SESSION},
    {
        "event": "notice",
        "notice_type": "compaction",
        "severity": "info",
        "text": "Context compacted · 182K → 41K tokens",
    },
    {
        "event": "notice",
        "notice_type": "api_retry",
        "severity": "warning",
        "text": "Rate limited · retrying in 30 s (attempt 2 of 10)",
    },
    {
        "event": "notice",
        "notice_type": "rate_limit",
        "severity": "error",
        "text": "Usage limit reached (five-hour) · resets 2026-12-13 15:00 UTC",
    },
    {
        "event": "notice",
        "notice_type": "unknown",
        "severity": "info",
        "text": "Not understood yet: system/vcs_state_changed",
        "native_type": "system/vcs_state_changed",
    },
    {"event": "message", "role": "assistant", "text": "Reading the widget."},
    {"event": "tool_call", "id": "seed-ls", "name": "Bash", "input": {"command": "ls src"}},
    {"event": "tool_result", "id": "seed-ls", "output": "widget.py"},
    {"event": "tool_call", "id": "seed-pytest", "name": "Bash", "input": {"command": "uv run pytest"}},
    {"event": "tool_result", "id": "seed-pytest", "output": "1 failed", "is_error": True},
    {"event": "message", "role": "assistant", "text": "The widget returns 0: making it return 1."},
    {
        "event": "tool_call",
        "id": "seed-edit",
        "name": "Edit",
        "input": {
            "file_path": "src/widget.py",
            "old_string": "def widget():\n    return 0\n",
            "new_string": "def widget():\n    value = 1\n    return value\n",
        },
    },
    {"event": "tool_result", "id": "seed-edit", "output": "The file src/widget.py has been updated."},
]
# what the step's session received, as the agent step and the workflow record it (`fact.core.conversation.StepInstruction`)
INSTRUCTIONS = [
    {
        "author": "ada",
        "at": "2026-11-02T08:00:00Z",
        "source": "next_run",
        "delivery": "context",
        "text": "I rotated the staging key; the widget tests read it from WIDGET_KEY.",
    },
    {
        "author": "octo",
        "at": "2026-11-02T09:05:00Z",
        "source": "add_instruction",
        "delivery": "running_session",
        "text": (
            "The widget test still fails on main:\n"
            "Traceback (most recent call last):\n"
            '  File "/workspace/demo/src/demo/widgets/rendering/very/deep/module/path/widget_renderer.py", line 128,'
            " in render_widget_with_all_of_its_options_at_once\n"
            "    raise WidgetError(f'cannot render {widget!r}')"
        ),
    },
]
LOG = "$ claude -p --output-format stream-json\nsession started\n"


def _ok(response: httpx.Response) -> httpx.Response:
    if response.status_code not in {HTTPStatus.OK, HTTPStatus.CREATED, HTTPStatus.NO_CONTENT}:
        msg = f"{response.request.method} {response.request.url} answered {response.status_code}: {response.text}"
        raise RuntimeError(msg)
    return response


async def seed_live(client: httpx.AsyncClient, sessions: async_sessionmaker[AsyncSession], project: str) -> None:
    """Create the task, its running run and agent step, and write the start of the step's log and transcript."""
    async with sessions() as session:
        session.add(MirroredTask(key=LIVE_RUN["task_key"], project=project, title=LIVE_TITLE, body="", state="open"))
        await session.commit()
    body = {"project": project, "workflow_type": "standard", **LIVE_RUN}
    run = _ok(await client.post("/api/v1/run-records", json=body)).json()
    now = datetime.now(UTC).isoformat()
    update = {"status": "running", "manifest": LIVE_MANIFEST, "started_at": now}
    _ok(await client.patch(f"/api/v1/runs/{run['id']}", json=update))
    step = {"stage_id": "implement", "executor": "agent", "started_at": now, "harness": "claude-code", "model": "opus"}
    created = _ok(await client.post(f"/api/v1/runs/{run['id']}/steps", json=step)).json()
    _ok(await client.patch(f"/api/v1/steps/{created['id']}", json={"instructions": INSTRUCTIONS}))
    folder = f"/api/v1/artifacts/runs/{run['id']}/implement/1"
    events = "".join(json.dumps(event) + "\n" for event in EVENTS)
    _ok(await client.put(f"{folder}/events.jsonl", content=events.encode()))
    _ok(await client.put(f"{folder}/output.log", content=LOG.encode()))

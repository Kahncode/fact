"""
The seeded API's live step, for the Playwright scenario that follows a step's output.

`task:seed-live` is running its `implement` agent step, with a log and a transcript started, so a scenario can
append to them (`PATCH /api/v1/artifacts/<key>?offset=N`, as the worker does) and see the output follow without a
reload.
"""

import json
from datetime import UTC, datetime
from http import HTTPStatus

import httpx

LIVE_RUN = {"workflow_id": "seed-live", "task_key": "task:seed-live"}
# the current version of `standard`, as the loop run's and the history's v2 (`seeded_history.py`)
LIVE_MANIFEST = [
    {"id": "implement", "label": "Implement", "executor": "agent"},
    {"id": "checks", "label": "Checks", "executor": "shell", "loops_to": "implement"},
    {"id": "wait_for_review", "label": "Wait for review", "executor": "github"},
]
SESSION = "seed-live-session"
TRANSCRIPT = [
    {"type": "system", "subtype": "init", "session_id": SESSION, "model": "claude-opus-5-5"},
    {
        "type": "assistant",
        "parent_tool_use_id": None,
        "session_id": SESSION,
        "message": {"id": "msg_1", "role": "assistant", "content": [{"type": "text", "text": "Reading the widget."}]},
    },
]
LOG = "$ claude -p --output-format stream-json\nsession started\n"


def _ok(response: httpx.Response) -> httpx.Response:
    if response.status_code not in {HTTPStatus.OK, HTTPStatus.CREATED, HTTPStatus.NO_CONTENT}:
        msg = f"{response.request.method} {response.request.url} answered {response.status_code}: {response.text}"
        raise RuntimeError(msg)
    return response


async def seed_live(client: httpx.AsyncClient, project: str) -> None:
    """Create the running run and its running agent step, and write the start of its log and transcript."""
    body = {"project": project, "workflow_type": "standard", **LIVE_RUN}
    run = _ok(await client.post("/api/v1/run-records", json=body)).json()
    now = datetime.now(UTC).isoformat()
    update = {"status": "running", "manifest": LIVE_MANIFEST, "started_at": now}
    _ok(await client.patch(f"/api/v1/runs/{run['id']}", json=update))
    step = {"stage_id": "implement", "executor": "agent", "started_at": now, "harness": "claude-code", "model": "opus"}
    _ok(await client.post(f"/api/v1/runs/{run['id']}/steps", json=step))
    folder = f"/api/v1/artifacts/runs/{run['id']}/implement/1"
    transcript = "".join(json.dumps(message) + "\n" for message in TRANSCRIPT)
    _ok(await client.patch(f"{folder}/transcript.jsonl", params={"offset": 0}, content=transcript.encode()))
    _ok(await client.patch(f"{folder}/output.log", params={"offset": 0}, content=LOG.encode()))

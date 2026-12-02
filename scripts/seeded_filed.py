"""
The seeded API's step that filed tasks, for the scenario that renders a step's Tasks in both themes.

`task:seed-passed` left follow-ups: its `follow_ups` step records the keys it created (`outputs.tasks`), as the
worker's `file_follow_ups` does: two of the demo project's issues, whose titles the task mirror has
(`seeded_github.py`), and one the mirror does not have, which the panel shows by its key.
"""

from datetime import UTC, datetime
from typing import Any

import httpx

STARTED = datetime(2026, 11, 2, 9, tzinfo=UTC)
ENDED = datetime(2026, 11, 2, 9, 1, tzinfo=UTC)
CREATED = ["gh:example/demo#3", "gh:example/demo#1", "gh:example/demo#42"]


async def seed_filed(client: httpx.AsyncClient, run_id: str) -> None:
    """Give the run a finished `follow_ups` step that created `CREATED`."""
    body = {"stage_id": "follow_ups", "executor": "github", "attempt": 1, "started_at": STARTED.isoformat()}
    step = await _send(client, "POST", f"/api/v1/runs/{run_id}/steps", body)
    outputs = {"created": dict(zip(["a", "b", "c"], CREATED, strict=True)), "not_created": [], "rejected": []}
    outputs["tasks"] = {"created": CREATED, "edited": []}
    done = {"status": "finished", "outcome": "passed", "ended_at": ENDED.isoformat(), "outputs": outputs}
    await _send(client, "PATCH", f"/api/v1/steps/{step['id']}", done)


async def _send(client: httpx.AsyncClient, method: str, url: str, body: dict[str, Any]) -> Any:  # noqa: ANN401
    response = await client.request(method, url, json=body)
    response.raise_for_status()
    return response.json()

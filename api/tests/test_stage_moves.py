"""The moves runs made between stages and how many went each way (`fact.api.stage_moves`)."""

from datetime import UTC, datetime, timedelta
from http import HTTPStatus

from fact.core.models import Project, Run, Step
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select

URL = "/api/v1/projects/fact/workflows/task/insights"
WINDOW = {"from": "2026-01-10T00:00:00Z", "to": "2026-01-13T00:00:00Z"}
START = datetime(2026, 1, 10, 9, tzinfo=UTC)

MANIFEST = [
    {"id": "implement", "executor": "agent", "place": "main_path", "label": "Implement"},
    {"id": "checkpoint", "executor": "shell", "place": "folded", "label": "Checkpoint"},
    {"id": "checks", "executor": "shell", "place": "main_path", "label": "Checks"},
    {"id": "review", "executor": "agent", "place": "main_path", "label": "Review"},
    {"id": "ask", "executor": "gate", "place": "any_agent_step", "label": "Needs human"},
]


async def _seed(app: FastAPI, name: str, stages: str, *, day: int = 10, manifest: list | None = None) -> None:
    """Add a run of `task` whose steps ran `stages` in order, a second apart."""
    created = START.replace(day=day)
    attempts: dict[str, int] = {}
    async with app.state.sessions() as session:
        project = await session.scalar(select(Project.id).where(Project.name == "fact"))
        run = Run(id=name, workflow_id=name, workflow_type="task", task_key=f"task:{name}", project_id=project)
        run.created_at, run.manifest = created, manifest or MANIFEST
        session.add(run)
        await session.flush()
        for at, stage in enumerate(stages.split()):
            attempts[stage] = attempts.get(stage, 0) + 1
            started = created + timedelta(seconds=at)
            session.add(
                Step(run_id=name, stage_id=stage, executor="agent", attempt=attempts[stage], started_at=started)
            )
        await session.commit()


def _pairs(found: list[dict]) -> list[tuple]:
    return [tuple(edge.values()) for edge in found]


async def test_each_run_counts_once_on_its_first_way_out_and_every_move_of_the_version_is_drawn(
    app: FastAPI, client: AsyncClient
) -> None:
    await _seed(app, "looped", "implement checkpoint checks implement checks review")
    await _seed(app, "published", "implement checks publish")
    await _seed(app, "asked", "implement ask checks")
    await _seed(app, "before", "implement review", day=1)  # outside the window: its move stays
    other = [{**MANIFEST[0], "executor": "shell"}]
    await _seed(app, "other-version", "review implement", day=2, manifest=other)

    response = await client.get(URL, params=WINDOW | {"version": 1})

    assert response.status_code == HTTPStatus.OK, response.text
    body = response.json()
    assert body["version_runs"] == len({"looped", "published", "asked"})
    assert _pairs(body["edges"]) == [
        ("checks", "implement", 1),
        ("checks", "publish", 1),
        ("implement", "ask", 1),
        ("implement", "checks", 2),
    ]
    moves = [
        ("checks", "implement"),
        ("checks", "publish"),
        ("checks", "review"),
        ("implement", "ask"),
        ("implement", "checks"),
        ("implement", "review"),
    ]
    assert _pairs(body["moves"]) == moves
    run_page = await client.get("/api/v1/runs/published/moves")
    assert _pairs(run_page.json()) == moves

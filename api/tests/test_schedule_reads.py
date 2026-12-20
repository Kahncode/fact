"""
A project's schedule files are read at once, outside the sync pass: when it goes live, and on a push touching `.fact/`.

`docs/spec/scheduled-tasks.md`, The mirror row; the sync pass's own read is `test_schedule_firing.py`'s.
"""

# ruff: noqa: F811 - fixtures imported from onboarding_env by name
from http import HTTPStatus

import pytest
from fact.api.mirror.store import find
from fact.api.webhooks.dispatch import handle
from fact.api.webhooks.payloads import PUSH_COMMITS_LIMIT, Payload, touches_fact
from fact.core.models import Project
from fastapi import FastAPI
from httpx import AsyncClient
from onboarding_env import HOME, NAME, FakeHome, FakeTemporal, github, temporal  # noqa: F401 - fixtures
from sqlalchemy import select
from task_repo import PROJECT_YAML

KEY, SCHEDULE_ID = f"fact:{NAME}/nightly", f"fact-schedule-{NAME}-nightly"
FILE, PATH = "nightly.yaml", ".fact/schedules/nightly.yaml"
SCHEDULE = 'title: Nightly bump\ncron: "{cron}"\nworkflow: standard\nbody: Bump the dependencies.\n'
SHA = "a" * 40


def _push(*paths: str, ref: str = "refs/heads/trunk") -> Payload:
    """Return a push of one commit changing `paths` (none: a payload without its commits)."""
    push: Payload = {
        "ref": ref,
        "after": SHA,
        "head_commit": {"id": SHA},
        "repository": {"full_name": HOME, "default_branch": "trunk"},
    }
    if paths:
        push["commits"] = [{"added": [], "modified": list(paths), "removed": []}]
    return push


async def _create(client: AsyncClient) -> str:
    created = await client.post("/api/v1/projects", json={"name": NAME, "home": HOME})
    assert created.status_code == HTTPStatus.CREATED, created.text
    return created.json()["status"]


async def _crons(app: FastAPI, temporal: FakeTemporal) -> tuple[str | None, list[str]]:
    """Return the scheduled task's cron in the mirror, and its Temporal Schedule's crons."""
    async with app.state.sessions() as session:
        row = await find(session, KEY)
    schedule = temporal.schedules.get(SCHEDULE_ID)
    return (row.cron if row is not None else None), (schedule.spec.cron_expressions if schedule is not None else [])


@pytest.mark.parametrize("live_by", ["new project", "push"])
async def test_a_project_going_live_reads_its_schedules_at_once(
    app: FastAPI, client: AsyncClient, github: FakeHome, temporal: FakeTemporal, live_by: str
) -> None:
    github.schedules = {FILE: SCHEDULE.format(cron="0 3 * * *")}
    if live_by == "new project":
        github.project_yaml = PROJECT_YAML
    status = await _create(client)
    if live_by == "push":
        assert status == "onboarding"
        github.project_yaml = PROJECT_YAML
        await handle(app.state, "d-1", "push", _push(".fact/project.yaml", PATH))

    assert await _crons(app, temporal) == ("0 3 * * *", ["0 3 * * *"])
    assert github.schedule_reads == 1  # a project the push made live is read once


async def test_a_push_to_the_default_branch_that_touches_fact_follows_the_schedule_files(
    app: FastAPI, client: AsyncClient, github: FakeHome, temporal: FakeTemporal
) -> None:
    github.project_yaml = PROJECT_YAML
    github.schedules = {FILE: SCHEDULE.format(cron="0 3 * * *")}
    assert await _create(client) == "active"

    github.schedules = {FILE: SCHEDULE.format(cron="0 4 * * *")}
    await handle(app.state, "d-1", "push", _push(PATH, ref="refs/heads/other"))
    await handle(app.state, "d-2", "push", _push("src/app.py"))
    untouched = await _crons(app, temporal)
    await handle(app.state, "d-3", "push", _push(PATH))
    edited = await _crons(app, temporal)
    github.schedules = {}
    await handle(app.state, "d-4", "push", _push())  # its changed files unknown: read
    removed = await _crons(app, temporal)

    assert untouched == ("0 3 * * *", ["0 3 * * *"])
    assert edited == ("0 4 * * *", ["0 4 * * *"])
    assert removed == (None, [])


@pytest.mark.parametrize("down", ["github", "temporal"])
async def test_a_failed_read_leaves_the_project_live_and_the_push_recorded(
    app: FastAPI, client: AsyncClient, github: FakeHome, temporal: FakeTemporal, down: str
) -> None:
    github.project_yaml = PROJECT_YAML
    github.schedules = {FILE: SCHEDULE.format(cron="0 3 * * *")}
    github.schedules_down, temporal.schedules_down = down == "github", down == "temporal"

    status = await _create(client)
    await handle(app.state, "d-1", "push", _push(PATH))

    async with app.state.sessions() as session:
        project = await session.scalar(select(Project).where(Project.name == NAME))
    assert project is not None
    assert (status, project.home_pushed_sha) == ("active", SHA)
    assert temporal.schedules == {}  # the next sync pass brings them in step


def _commit(*paths: str, listed: bool = True) -> dict:
    return {"added": [], "modified": list(paths), "removed": []} if listed else {"id": SHA}


@pytest.mark.parametrize(
    ("push", "touches"),
    [
        ({"commits": [_commit("src/a.py"), _commit("README.md")]}, False),
        ({"commits": [_commit("src/a.py"), _commit(".fact/schedules/x.yaml")]}, True),
        ({"commits": [{"added": [], "modified": [], "removed": [".fact/project.yaml"]}]}, True),
        ({"commits": [_commit(".factory/a.py")]}, False),  # not the folder, though it starts alike
        ({"commits": [_commit("src/a.py")], "forced": True}, True),
        ({"commits": [_commit("src/a.py")], "created": True}, True),
        ({"commits": []}, True),
        ({}, True),
        ({"commits": [_commit("src/a.py", listed=False)]}, True),
        ({"commits": [_commit("src/a.py")] * PUSH_COMMITS_LIMIT}, True),  # GitHub's limit: some may be left out
    ],
)
def test_a_push_touches_fact_when_a_commit_lists_it_or_the_payload_cannot_tell(push: Payload, *, touches: bool) -> None:
    assert touches_fact(push) is touches

"""
Nothing crosses projects, an anonymous visitor writes nothing and no read writes (`19-cloud.md`, Auth, Tests).

On the matrix's three projects (`route_matrix_seed`): a project's task asked through another project's path is not
found; every route an anonymous visitor may read, the change stream's hints included, shows nothing of the private or
the internal project; every route but a GET is 401 without a credential; and no GET changes a row.
"""

import json
from collections.abc import AsyncIterator
from itertools import permutations
from pathlib import Path
from typing import Any

import pytest
from fact.api.events import ChangeEvent, ChangeType
from fact.core.db import Base
from fact.core.github import app as github_app
from fact.core.settings import Settings
from route_matrix import OWNED, app_routes, projects_of, request
from route_matrix_client import Outcome, Who, send
from route_matrix_oracle import TABLE, Rule
from route_matrix_seed import HIDDEN, PROJECTS, PUBLIC, Seeded, UnreachableGitHub, fill, fixture_names, seeded_app
from sqlalchemy import select
from sse_stream import open_stream

ANONYMOUS_READS = {Rule.OPEN, Rule.ANON_READ, Rule.STREAM}
# Found by this walk, not fixed here as it is no one-line policy change (#456): an anonymous read of a public project names
# every project of its pool, private and internal ones too (`pool.projects`). Left out of the walk, pinned below.
POOL_MEMBERS = ("GET", "/api/v1/projects/{project}")


@pytest.fixture
async def seeded(settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Seeded]:
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: UnreachableGitHub())
    async with seeded_app(settings, tmp_path / "homes") as found:
        yield found


def _nested(path: str) -> bool:
    """Whether the path names a project and one of its resources (a task) beside it."""
    return "project" in fixture_names(path) and bool(set(fixture_names(path)) & (OWNED - {"project"}))


async def test_a_resource_through_another_projects_path_is_not_found(seeded: Seeded) -> None:
    routes = [(method, path) for method, path in sorted(TABLE) if _nested(path)]
    assert routes, "no route names a project's resource under a project"
    found = []
    for (method, path), (named, owner) in [(r, pair) for r in routes for pair in permutations(PROJECTS, 2)]:
        reply = await send(seeded, Who.SERVICE, method, fill(seeded, path, named, nested=owner))
        if reply.outcome is not Outcome.NOT_FOUND:
            found.append((method, path, named, owner, reply.status))
    assert found == []


async def test_nothing_of_a_hidden_project_reaches_an_anonymous_visitor(seeded: Seeded) -> None:
    reads = [(method, path) for (method, path), rule in sorted(TABLE.items()) if rule in ANONYMOUS_READS]
    leaked = []
    for method, path in reads:
        for project in projects_of(method, path):
            reply = await request(seeded, Who.ANONYMOUS, method, path, project, whole=path != "/api/v1/stream")
            if HIDDEN in _without_pool_members(method, path, reply.body):
                leaked.append((method, path, project, reply.body))
    assert leaked == []
    assert HIDDEN not in await _stream_hints(seeded)


def _without_pool_members(method: str, path: str, body: str) -> str:
    if (method, path) != POOL_MEMBERS:
        return body
    found = json.loads(body)
    if isinstance(found.get("pool"), dict):
        found["pool"].pop("projects", None)
    return json.dumps(found)


@pytest.mark.xfail(strict=True, reason="#456: a public project's page names its pool's hidden projects")
async def test_a_public_projects_pool_names_no_hidden_project(seeded: Seeded) -> None:
    reply = await send(seeded, Who.ANONYMOUS, "GET", f"/api/v1/projects/{PUBLIC}")
    assert HIDDEN not in json.dumps(json.loads(reply.body)["pool"])


async def _stream_hints(seeded: Seeded) -> str:
    """Return the hints the public project's anonymous stream carries while every project changes."""
    hints = ""
    async with open_stream(seeded.app, f"/api/v1/stream?topic=project:{PUBLIC}", {}) as stream:
        for name in PROJECTS:
            seeded.app.state.broker.publish(
                ChangeEvent(type=ChangeType.RUN, id=f"r-{name}", project=name, run=f"r-{name}")
            )
        seeded.app.state.broker.publish(ChangeEvent(type=ChangeType.PROJECT, id="mark", project=PUBLIC))
        while json.loads(data := (await stream.next()).data)["id"] != "mark":
            hints += data
    assert PUBLIC in hints, "the public project's own hint did not arrive"
    return hints


async def test_an_anonymous_visitor_passes_no_route_but_a_get(seeded: Seeded) -> None:
    writes = [(method, path) for method, path in app_routes(seeded.app) if method != "GET"]
    assert writes, "no write route found"
    passed = []
    for method, path in writes:
        for project in projects_of(method, path):
            reply = await request(seeded, Who.ANONYMOUS, method, path, project)
            if reply.outcome is not Outcome.UNAUTHORIZED:
                passed.append((method, path, project, reply.status))
    assert passed == []


async def test_no_get_changes_a_row(seeded: Seeded) -> None:
    before = await _rows(seeded)
    for method, path in [route for route in app_routes(seeded.app) if route[0] == "GET"]:
        for project in projects_of(method, path):
            for who in [Who.ANONYMOUS, Who.USER, Who.RUNNER, Who.SERVICE]:
                await request(seeded, who, method, path, project)
    assert await _rows(seeded) == before


# What a read may move: a pool token's use is recorded on every authenticated runner call (`pool_of`).
TOUCHED = {("pool_tokens", "last_used_at")}


async def _rows(seeded: Seeded) -> dict[str, list[tuple[Any, ...]]]:
    """Every row of every table, in a stable order: what a read must leave as it found it."""
    async with seeded.app.state.sessions() as session:
        found = {}
        for table in Base.metadata.sorted_tables:
            columns = [column for column in table.columns if (table.name, column.name) not in TOUCHED]
            rows = (await session.execute(select(*columns))).all()
            found[table.name] = sorted([tuple(row) for row in rows], key=repr)
        return found

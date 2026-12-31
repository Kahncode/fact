"""
The route matrix: every route, sent by every principal about each sort of project, against `route_matrix_oracle`.

A route about a project (a path naming one of its resources, the stream's topic, or a start's body) is sent once per
project; any other once. A few routes get the request their handler needs to reach its own pool check (`REQUESTS`); every other
request is `{}`, which a route that takes a body refuses (422) after auth let it through.
"""

from collections.abc import AsyncIterator, Iterable
from dataclasses import dataclass

from fastapi import FastAPI
from route_matrix_client import Reply, Who, send
from route_matrix_oracle import ProjectCase, chat_expects, expect
from route_matrix_seed import INTERNAL, PRIVATE, PUBLIC, Seeded, fill, fixture_names
from route_matrix_table import CHAT_ITSELF, CHAT_NEVER, TABLE

CASE_OF = {PUBLIC: ProjectCase.PUBLIC, PRIVATE: ProjectCase.PRIVATE, INTERNAL: ProjectCase.INTERNAL}
OWNED = {"project", "run_id", "step_id", "task_key", "gate_id", "artifact_key"}  # a project's own resources
STEP = '{"stage_id": "implement", "executor": "agent", "attempt": 2, "queued_at": "2026-01-01T00:00:00Z"}'
# (method, path) -> (query, body), `{project}` replaced by the project's name
REQUESTS: dict[tuple[str, str], tuple[str, str]] = {
    ("GET", "/api/v1/stream"): ("topic=project:{project}", ""),
    ("GET", "/api/v1/projects/{project}/started-tasks"): ("key=gh:o/{project}%231", ""),
    ("POST", "/api/v1/runs"): ("", '{"project": "{project}"}'),  # no task: an allowed start is refused (422)
    ("PUT", "/api/v1/artifacts/{key:path}"): ("", "log"),
    ("POST", "/api/v1/runs/{run_id}/steps"): ("", STEP),
    ("PATCH", "/api/v1/steps/{step_id}"): ("", '{"status": "running"}'),
    ("POST", "/api/v1/runner/runs/{run_id}/github-token"): ("", '{"access": "read", "repositories": ["o/{project}"]}'),
    ("POST", "/api/v1/runner/runs/{run_id}/github-job/find"): (
        "",
        '{"repository": "o/{project}", "workflow": "fact-runner.yaml"}',
    ),
    ("POST", "/api/v1/runner/runs/{run_id}/github-job/dispatch"): (
        "",
        '{"repository": "o/{project}", "workflow": "fact-runner.yaml", "ref": "main", "factory_sha": "ffffffffffffffffffffffffffffffffffffffff", "home_sha": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}',
    ),
    ("POST", "/api/v1/runner/runs/{run_id}/github-job/cancel"): (
        "",
        '{"repository": "o/{project}", "actions_run_id": 1}',
    ),
    ("POST", "/api/v1/runner/runs/{run_id}/run-token"): ("", '{"project": "{project}", "workflow_id": "wf-{project}"}'),
    ("POST", "/api/v1/runner/runs/{run_id}/chat-token"): ("", '{"user_id": 1}'),
    ("PATCH", "/api/v1/runs/{run_id}"): ("", '{"status": "running"}'),
    ("POST", "/api/v1/runs/{run_id}/slot"): ("", '{"ask": false}'),
    ("POST", "/api/v1/runs/{run_id}/runner-configuration-error"): ("", '{"reason": "x"}'),
    ("PUT", "/api/v1/runs/{run_id}/outputs/{key}"): ("", '{"output_type": "change_set", "state": "open"}'),
    ("PUT", "/api/v1/runs/{run_id}/scores"): ("", '[{"name": "quality", "value": 0.5}]'),
    ("PUT", "/api/v1/runs/{run_id}/reported-commands"): ("", '{"repository": "o/{project}", "harness": "claude-code"}'),
    ("PUT", "/api/v1/runs/{run_id}/exposures/{experiment}"): ("", '{"variant": "default"}'),
    ("PUT", "/api/v1/runs/{run_id}/messages/{key}"): (
        "",
        '{"author_type": "agent", "author": "a", "body": "hi", "source": "session", "at": "2026-01-01T00:00:00Z"}',
    ),
}


@dataclass(frozen=True)
class Cell:
    """One request of the matrix and what it got, where that is not what the table says."""

    method: str
    path: str
    project: str
    who: Who
    expected: str
    got: str
    status: int


def app_routes(app: FastAPI) -> list[tuple[str, str]]:
    """Every (method, path) the app serves; OPTIONS is implicit."""
    return sorted(
        {
            (method, ctx.path)
            for route in app.routes
            for ctx in route.effective_route_contexts()
            for method in ctx.methods or ()
            if method != "OPTIONS"
        }
    )


def projects_of(method: str, path: str) -> list[str]:
    """Return the projects a route is sent about: all three when it names one, else the public one's values."""
    about_one = bool(set(fixture_names(path)) & OWNED) or any(
        "{project}" in each for each in REQUESTS.get((method, path), ())
    )
    return list(CASE_OF) if about_one else [PUBLIC]


async def request(  # noqa: PLR0913 - a request of the matrix
    seeded: Seeded, who: Who, method: str, path: str, project: str, *, whole: bool = False
) -> Reply:
    """Send one request of the matrix: `path` filled with `project`'s values, its query and body (`REQUESTS`)."""
    query, body = REQUESTS.get((method, path), ("", "{}"))
    url = fill(seeded, path, project)
    if query:
        url += "?" + query.replace("{project}", project)
    return await send(seeded, who, method, url, body.replace("{project}", project).encode(), whole=whole)


async def mismatches(seeded: Seeded, method: str, path: str, callers: Iterable[Who] = Who) -> list[Cell]:
    """Send `method path` as each of `callers` about each project; return the cells that differ from the table."""
    return [cell async for cell in _cells(seeded, method, path, list(callers)) if cell.expected != cell.got]


async def _cells(seeded: Seeded, method: str, path: str, callers: list[Who]) -> AsyncIterator[Cell]:
    rule = TABLE[method, path]
    for project in projects_of(method, path):
        for who in callers:  # the refused ones first: an allowed write may change what the next one finds
            reply = await request(seeded, who, method, path, project)
            expected = expect(rule, who, CASE_OF[project], method)
            if who is Who.TOKEN_CHAT:
                named = {"never": (method, path) in CHAT_NEVER, "itself": (method, path) in CHAT_ITSELF}
                expected = chat_expects(rule, CASE_OF[project], method, **named)
            yield Cell(method, path, project, who, expected, reply.outcome, reply.status)

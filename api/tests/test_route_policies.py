"""
Project-scoped routes: each `user` route naming a project, run, task, gate, step or artifact declares a project policy.

A resource asked through another project's path, or one that does not exist, answers 404 before its handler.
"""

import re
from dataclasses import dataclass
from http import HTTPStatus

import pytest
from fact.api.app import create_app
from fact.api.auth import AuthClass
from fact.api.auth.access import Action
from fact.api.auth.chat_acts import UNDECLARED, act_of
from fact.api.auth.guard import route_classes
from fact.api.auth.mounting import route_policies
from fact.api.auth.policy import PolicyType
from fact.core.settings import Settings
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from httpx import AsyncClient

SCOPED = {"project", "run_id", "gate_id", "key", "step_id"}  # a path naming one of these is about a project
TASK = "gh:acme/app#7"  # mirrored in `fact`
FILE = "sessions/s-1.jsonl"  # stored, but outside any run
# Named by its project, but a factory admin's alone: clearing a pool's pause or a harness's (`fact.api.routers.pool_pauses`)
FACTORY_ADMINS = {
    ("DELETE", "/api/v1/pools/{project}/{pool}/pause"),
    ("DELETE", "/api/v1/pools/{project}/{pool}/harnesses/{harness}/pause"),
}
# Read by whoever may write alone: every fix is theirs, and a problem's text can name a machine
WRITERS_READS = {"/api/v1/projects/{project}/problems"}


@dataclass(frozen=True)
class Route:
    method: str
    path: str
    dependant: Dependant


def _user_routes(app: FastAPI) -> list[Route]:
    """Every `user` route of the app, one per method, as `test_auth.app_routes` enumerates them."""
    return [
        Route(method, ctx.path, ctx.dependant)
        for included in app.routes
        for ctx in included.effective_route_contexts()
        for method in sorted(ctx.methods or ())
        if method != "OPTIONS" and route_classes(ctx.dependencies) == [AuthClass.USER]
    ]


def _params(path: str) -> set[str]:
    return {p.split(":")[0] for p in re.findall(r"{([^}]+)}", path)}


def _scoped(settings: Settings) -> list[Route]:
    routes = _user_routes(create_app(settings))
    return [r for r in routes if _params(r.path) & SCOPED and (r.method, r.path) not in FACTORY_ADMINS]


def test_each_user_route_naming_a_project_resource_never_writes_on_a_get(settings: Settings) -> None:
    """A GET reads, or reads what only an admin may see (repository setup) or a writer (`WRITERS_READS`); any other method writes."""
    routes = _scoped(settings)
    assert routes, "no project-scoped route found"
    for route in routes:
        policies = [p for p in route_policies(route.dependant) if p.policy_type is PolicyType.PROJECT]
        reads = route.method == "GET" and route.path not in WRITERS_READS
        expected = {Action.READ if reads else Action.WRITE, Action.ADMIN}
        assert len(policies) == 1, f"{route.method} {route.path}"
        assert policies[0].action in expected, f"{route.method} {route.path}"


def test_only_a_write_route_declares_what_a_chat_may_do(settings: Settings) -> None:
    """Nothing reads the declaration of a GET: it was meant for the route beside it, which asks without its words."""
    reads = [route for route in _user_routes(create_app(settings)) if route.method == "GET"]
    assert [route.path for route in reads if act_of(route.dependant) is not UNDECLARED] == []


def _mismatched(route: Route) -> str:
    """Fill the route's path with another project's task, or a run, gate, step, project, artifact or repository that is not there."""
    params = _params(route.path)
    artifact = route.path.startswith("/api/v1/artifacts/")
    values = {
        "project": "remote" if "key" in params else "nope",  # `remote` exists, the task is `fact`'s
        "run_id": "nope",
        "gate_id": "review-1",
        "key:path": FILE if artifact else TASK.replace("#", "%23"),
        "key": "nope",  # a run's output or message, which holds no slash
        "workflow_type": "standard",
        "step_id": "nope",
        "name": "log",
        "stage_id": "implement",
        "attempt": "1",
        "notification_id": "1",
        "pool": "local",
        "token_id": "1",
        "comparison_id": "1",
        "file_id": "nope",
        "request_id": "nope",
        "owner": "nope",  # a repository, as `{owner}/{name}`
    }
    return re.sub(r"{([^}]+)}", lambda m: values[m.group(1)], route.path)


@pytest.fixture
async def seeded(app: FastAPI) -> FastAPI:
    async with app.state.sessions() as session, session.begin():
        session.add(MirroredTask(key=TASK, project="fact", title="t", state="open", labels=["fact:ready"]))
    app.state.artifacts.put_bytes(FILE, b"{}\n")
    return app


@pytest.mark.usefixtures("seeded")
async def test_another_project_s_or_an_unknown_resource_is_not_found(client: AsyncClient, settings: Settings) -> None:
    for route in _scoped(settings):
        path = _mismatched(route)
        response = await client.request(route.method, path, json={})
        assert (response.status_code, response.json()) == (HTTPStatus.NOT_FOUND, {"detail": "Not found"}), path

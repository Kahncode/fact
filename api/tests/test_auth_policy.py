"""Policies: a route's policy is data a test reads, `can` decides, and resolvers find the project or answer 404."""

from collections.abc import AsyncIterator
from http import HTTPStatus

import pytest
from fact.api import organizations
from fact.api.auth import pool_tokens
from fact.api.auth.access import Action, Principal, Viewer, can
from fact.api.auth.policy import Kind, Policy, factory_admin, project, public, route_policies, runner, service, webhook
from fact.api.auth.resolvers import By, by_artifact, by_gate, by_project, by_run, by_task
from fact.api.auth.session import COOKIE
from fact.core.factory_project import DEFAULT_ORGANIZATION, FACTORY_ORGANIZATION, FACTORY_PROJECT
from fact.core.local_auth import auth_headers
from fact.core.models import MirroredTask, Organization, Project, Run
from fact.core.settings import Settings
from fastapi import APIRouter, FastAPI
from fastapi.params import Depends as DependsParam
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient

FACTORY, DEFAULT = Organization(name=FACTORY_ORGANIZATION), Organization(name=DEFAULT_ORGANIZATION)


@pytest.mark.parametrize("action", list(Action))
@pytest.mark.parametrize(
    ("principal", "normal", "internal"),
    [
        (Principal.USER, True, True),  # a factory admin until roles
        (Principal.SERVICE, True, True),  # the factory itself
        (Principal.RUNNER, False, False),
        (Principal.WEBHOOK, False, False),
        (Principal.ANONYMOUS, False, False),
    ],
)
def test_can(principal: Principal, action: Action, *, normal: bool, internal: bool) -> None:
    viewer = Viewer(principal, pool="local" if principal is Principal.RUNNER else None)
    assert can(viewer, Project(name="acme", organization=DEFAULT), action) is normal
    assert can(viewer, Project(name=FACTORY_PROJECT, organization=FACTORY), action) is internal


def test_an_anonymous_visitor_only_reads_a_public_project_that_is_not_internal() -> None:
    anonymous = Viewer(Principal.ANONYMOUS)
    public = Project(name="acme", organization=DEFAULT, visibility="public")
    assert can(anonymous, public, Action.READ)
    assert not can(anonymous, public, Action.WRITE)
    assert not can(anonymous, Project(name="acme", organization=DEFAULT, visibility="private"), Action.READ)
    assert not can(anonymous, Project(name="_factory", organization=FACTORY, visibility="public"), Action.READ)


def test_a_route_s_policy_is_read_from_its_dependant() -> None:
    router = APIRouter()
    declared = {
        "/a": (public(), Policy(Kind.PUBLIC)),
        "/b": (webhook(), Policy(Kind.WEBHOOK)),
        "/c": (runner(), Policy(Kind.RUNNER)),
        "/d": (service(), Policy(Kind.SERVICE)),
        "/e": (factory_admin(), Policy(Kind.FACTORY_ADMIN)),
        "/runs/{run_id}": (project("write", by_run()), Policy(Kind.PROJECT, Action.WRITE, by_run())),
    }
    for path, (dependency, _) in declared.items():
        router.get(path, dependencies=[dependency])(lambda: None)
    read = {r.path: route_policies(r.dependant) for r in router.routes if isinstance(r, APIRoute)}
    assert read == {path: [policy] for path, (_, policy) in declared.items()}
    assert read["/runs/{run_id}"][0].resolver.by is By.RUN


def _app(app: FastAPI) -> FastAPI:
    """Return a test app on `app`'s state, one route per resolver, each a project read policy."""
    probe = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
    probe.state = app.state
    routes = {
        "/projects/{project}": by_project(),
        "/runs/{run_id}": by_run(),
        "/projects/{project}/runs/{run_id}": by_run(),
        "/tasks/{key:path}": by_task(),
        "/projects/{project}/tasks/{key:path}": by_task(),
        "/runs/{run_id}/gates/{gate_id}": by_gate(),
        "/projects/{project}/runs/{run_id}/gates/{gate_id}": by_gate(),
        "/artifacts/{key:path}": by_artifact(),
        "/projects/{project}/artifacts/{key:path}": by_artifact(),
    }
    for path, resolver in routes.items():
        probe.get(path, dependencies=[project(Action.READ, resolver)])(lambda: {"ok": True})
    return probe


@pytest.fixture
async def seeded(app: FastAPI) -> FastAPI:
    async with app.state.sessions() as session, session.begin():
        acme, other = Project(name="acme", home_repo="o/acme"), Project(name="other", home_repo="o/other")
        factory = (await organizations.ensure(session))[FACTORY_ORGANIZATION]
        hidden = Project(name="hidden", home_repo="o/hidden", organization=factory)
        session.add_all([acme, other, hidden])
        await session.flush()
        for run_id, owner in [("r-acme", acme), ("r-other", other), ("r-hidden", hidden)]:
            session.add(
                Run(id=run_id, workflow_id=f"wf-{run_id}", project_id=owner.id, task_key="k", workflow_type="s")
            )
        session.add(MirroredTask(key="gh:o/acme#1", project="acme", title="t"))
        session.add(MirroredTask(key="gh:o/x#9", minimal=True))
        app.state.runner_token = (await pool_tokens.create(session, "local", "tests")).token
    return _app(app)


@pytest.fixture
async def probe(seeded: FastAPI, settings: Settings) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=seeded, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test", headers=auth_headers(settings)) as c:
        yield c


@pytest.mark.parametrize(
    ("path", "status"),
    [
        ("/projects/acme", HTTPStatus.OK),
        ("/projects/nope", HTTPStatus.NOT_FOUND),
        ("/runs/r-acme", HTTPStatus.OK),
        ("/runs/nope", HTTPStatus.NOT_FOUND),
        ("/projects/acme/runs/r-acme", HTTPStatus.OK),
        ("/projects/acme/runs/r-other", HTTPStatus.NOT_FOUND),  # another project's run
        ("/tasks/gh:o/acme%231", HTTPStatus.OK),
        ("/tasks/GH:O/ACME%231", HTTPStatus.OK),  # keys match case-insensitively
        ("/tasks/gh:o/x%239", HTTPStatus.NOT_FOUND),  # a minimal row belongs to no project
        ("/projects/acme/tasks/gh:o/acme%231", HTTPStatus.OK),
        ("/projects/other/tasks/gh:o/acme%231", HTTPStatus.NOT_FOUND),  # another project's task
        ("/projects/acme/tasks/gh:o/acme%232", HTTPStatus.OK),  # not mirrored yet: the path's project
        ("/runs/r-acme/gates/review-1", HTTPStatus.OK),
        ("/runs/nope/gates/review-1", HTTPStatus.NOT_FOUND),
        ("/projects/other/runs/r-acme/gates/review-1", HTTPStatus.NOT_FOUND),  # another project's gate
        ("/artifacts/runs/r-acme/handoff.md", HTTPStatus.OK),
        ("/artifacts/runs/nope/handoff.md", HTTPStatus.NOT_FOUND),
        ("/artifacts/sessions/r-acme.jsonl", HTTPStatus.NOT_FOUND),  # outside `runs/<run>/`
        ("/artifacts/runs/r-acme/%2E%2E/r-hidden/handoff.md", HTTPStatus.NOT_FOUND),  # climbs out of its run
        ("/artifacts/runs/r-acme/%2E/handoff.md", HTTPStatus.NOT_FOUND),  # not in normal form
        ("/artifacts/runs/r-acme//handoff.md", HTTPStatus.NOT_FOUND),  # an empty segment
        ("/artifacts/runs/r-acme/handoff.md/", HTTPStatus.NOT_FOUND),  # a trailing empty segment
        ("/projects/other/artifacts/runs/r-acme/handoff.md", HTTPStatus.NOT_FOUND),  # another project's artifact
    ],
)
async def test_resolvers(probe: AsyncClient, path: str, status: HTTPStatus) -> None:
    assert (await probe.get(path)).status_code == status


def _headers(app: FastAPI, settings: Settings, principal: str) -> dict[str, str]:
    return {
        "user": {"Cookie": f"{COOKIE}={app.state.auth.sessions.issue()}"},
        "service": auth_headers(settings),
        "runner": {"Authorization": f"Bearer {app.state.runner_token}", "X-Fact-Machine-Id": "m-1"},
        "anonymous": {},
    }[principal]


@pytest.mark.parametrize(
    ("principal", "normal", "internal"),
    [
        ("user", HTTPStatus.OK, HTTPStatus.OK),
        ("service", HTTPStatus.OK, HTTPStatus.OK),
        ("runner", HTTPStatus.NOT_FOUND, HTTPStatus.NOT_FOUND),
        ("anonymous", HTTPStatus.UNAUTHORIZED, HTTPStatus.UNAUTHORIZED),  # a read not marked for anonymous visitors
    ],
)
async def test_a_project_policy_answers_404_to_whoever_may_not(
    seeded: FastAPI, settings: Settings, principal: str, normal: HTTPStatus, internal: HTTPStatus
) -> None:
    headers = _headers(seeded, settings, principal)
    transport = ASGITransport(app=seeded, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test", headers=headers) as c:
        assert (await c.get("/runs/r-acme")).status_code == normal
        assert (await c.get("/runs/r-hidden")).status_code == internal


async def test_a_credential_that_is_not_valid_is_never_anonymous(probe: AsyncClient) -> None:
    response = await probe.get("/projects/acme", headers={"Authorization": "Bearer not-the-token"})
    assert response.status_code == HTTPStatus.UNAUTHORIZED


@pytest.mark.parametrize(
    ("policy", "principal", "status"),
    [
        (service(), "service", HTTPStatus.OK),
        (service(), "runner", HTTPStatus.FORBIDDEN),
        (service(), "anonymous", HTTPStatus.UNAUTHORIZED),
        (runner(), "runner", HTTPStatus.OK),
        (runner(), "user", HTTPStatus.FORBIDDEN),
        (factory_admin(), "user", HTTPStatus.OK),
        (factory_admin(), "runner", HTTPStatus.FORBIDDEN),
        (webhook(), "service", HTTPStatus.UNAUTHORIZED),  # a delivery's signature, never a token
        (public(), "anonymous", HTTPStatus.OK),
    ],
)
async def test_a_policy_about_no_project_checks_the_credential(
    seeded: FastAPI, settings: Settings, policy: DependsParam, principal: str, status: HTTPStatus
) -> None:
    seeded.get("/global", dependencies=[policy])(lambda: None)
    headers = _headers(seeded, settings, principal)
    transport = ASGITransport(app=seeded, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test", headers=headers) as c:
        assert (await c.get("/global")).status_code == status

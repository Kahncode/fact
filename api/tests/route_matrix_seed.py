"""
The route matrix's world: three projects, and a value for every path parameter (`docs/spec/access.md`, Auth, Tests).

A public, a private and an internal project, each with a run, a step, a task, a gate and an artifact (its step's log),
and the people who call them (`PEOPLE`): one with no role, a `viewer`, a `member` and an `admin` of all three (a role
on the internal project never counts) and a factory admin with no role, each with their session cookie; the admin and
the factory admin also have API tokens (`API_TOKENS`).

Every hidden name holds `hush`, so a body that mentions one is easy to find (`test_route_leaks`). The internal project
is public on paper: being the factory's own wins. Each declares pools `local` and `docker` in its `.fact/project.yaml`
and runs on `local`, so the runner holding the three `local` tokens is the projects' and the one holding the three
`docker` tokens is another pool's.
"""

import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import NoReturn
from urllib.parse import quote

from fact.api import organizations
from fact.api.app import create_app
from fact.api.auth import api_tokens, pool_tokens
from fact.api.auth.session import Identity
from fact.core.access_models import ProjectAccess, User
from fact.core.artifacts import step_key
from fact.core.enums import StepStatus
from fact.core.gates import WorkflowStatus
from fact.core.github import GitHubError
from fact.core.models import Notification, Project, Run, Step
from fact.core.pools import pool_key
from fact.core.settings import Settings
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI
from project_homes import HomesApp, declare_home
from pydantic import SecretStr
from sqlalchemy import select
from task_repo import write

PUBLIC, PRIVATE, INTERNAL = "showcase", "hush-private", "hush-internal"
PROJECTS = {PUBLIC: ("public", False), PRIVATE: ("private", False), INTERNAL: ("public", True)}
HIDDEN = "hush"  # in every name, title, body and log line of the private and internal projects
POOL = "local"  # each project's, keyed `<project>/<pool>`
OTHER_POOL = pool_key("elsewhere", "local")  # none of these projects'
GATE = "needs_human-1"
WEBHOOK_SECRET = "matrix-webhook-secret"  # noqa: S105
PARAM = re.compile(r"{([^}]+)}")
# name -> (role on each of the three projects, factory admin)
PEOPLE: dict[str, tuple[str | None, bool]] = {
    "user": (None, False),
    "viewer": ("viewer", False),
    "member": ("member", False),
    "admin": ("admin", False),
    "factory_admin": (None, True),
}
CHAT_TOKEN = "token_chat"  # noqa: S105 - the caller whose token is a chat's, of a run of `PRIVATE`
# an API token's caller (`route_matrix_client.Who`) -> (its person of `PEOPLE`, Read and write, Admin)
API_TOKENS: dict[str, tuple[str, bool, bool]] = {
    "token_read": ("admin", False, True),
    "token_member": ("admin", True, False),
    "token_operator": ("factory_admin", True, False),
    "token_factory_admin": ("factory_admin", True, True),
    "token_chat": ("admin", True, False),
}
PROJECT_YAML = """name: {name}
fact: ">=0.0.0"
repositories:
  - full_name: o/{name}
    role: app
task_source:
  type: github
  repo: o/{name}
pools:
  - name: local
  - name: docker
"""


class MissingFixtureError(AssertionError):
    """A route's path parameter names a fixture the matrix has no value for: seed one (`_seed_project`, `_seed_shared`)."""


@dataclass
class Seeded:
    """The app and what fills its paths: per project (`owned`), and the same for all (`shared`)."""

    app: FastAPI
    owned: dict[str, dict[str, str]] = field(default_factory=dict)
    shared: dict[str, str] = field(default_factory=dict)
    tokens: dict[str, str] = field(default_factory=dict)  # pool key -> a pool token of it
    cookies: dict[str, str] = field(default_factory=dict)  # a person's name (`PEOPLE`) -> their session cookie
    api_tokens: dict[str, str] = field(default_factory=dict)  # an API token's caller (`API_TOKENS`) -> the token

    def value(self, fixture: str, project: str) -> str:
        if fixture in self.owned[project]:
            return self.owned[project][fixture]
        if fixture in self.shared:
            return self.shared[fixture]
        msg = f"no fixture for path parameter {fixture!r}"
        raise MissingFixtureError(msg)


def fixture_name(path: str, param: str) -> str:
    """Return the fixture a path parameter takes: `key:path` is an artifact key under the stores, else a task key."""
    if param == "key:path":
        return "artifact_key" if path.startswith(("/api/v1/artifacts/", "/api/v1/presigned/")) else "task_key"
    return param


def fixture_names(path: str) -> list[str]:
    return [fixture_name(path, p) for p in PARAM.findall(path)]


def fill(seeded: Seeded, path: str, project: str, nested: str | None = None) -> str:
    """Return `path` with `project`'s values; with `nested`, its resources are `nested`'s (the wrong project's)."""

    def one(match: re.Match[str]) -> str:
        fixture = fixture_name(path, match.group(1))
        owner = project if nested is None or fixture == "project" else nested
        return quote(seeded.value(fixture, owner), safe="/:")

    return PARAM.sub(one, path)


def task_key(name: str) -> str:
    return f"gh:o/{name}#1"


async def _accepted(*_args: object, **_kwargs: object) -> None:
    return None


class _Handle:
    """A workflow that answers the status query and accepts every other call (an update, a signal, a cancel)."""

    async def query(self, *_args: object, **_kwargs: object) -> WorkflowStatus:
        return WorkflowStatus(stage="implement", attempt=1)

    def __getattr__(self, _name: str) -> object:
        return _accepted


class _Client:
    def get_workflow_handle(self, _workflow_id: str) -> _Handle:
        return _Handle()

    def __getattr__(self, _name: str) -> object:
        return _accepted


class UnreachableGitHub(HomesApp):
    """A GitHub App every call of which but a home's reads fails as GitHub does: never with a 500's traceback."""

    @staticmethod
    def refuse() -> NoReturn:
        msg = "GitHub is out of reach in the route matrix"
        raise GitHubError(msg, 503)


class FakeTemporal:
    """A Temporal that accepts whatever a route asks of it: an allowed request is answered, not a 500."""

    async def client(self, namespace: str | None = None) -> _Client:  # noqa: ARG002 - every namespace alike
        return _Client()


def matrix_settings(settings: Settings) -> Settings:
    """Return `settings` with webhooks on, so a signed delivery is the webhook principal."""
    update = {"github_webhooks": True, "github_webhook_secret": SecretStr(WEBHOOK_SECRET)}
    return settings.model_copy(update=update)


@asynccontextmanager
async def seeded_app(settings: Settings, homes: Path) -> AsyncIterator[Seeded]:
    """Start the API on `settings`' database and seed the three projects, their homes under `homes`."""
    app = create_app(matrix_settings(settings))
    async with app.router.lifespan_context(app):
        app.state.temporal = FakeTemporal()
        seeded = Seeded(app)
        now = datetime.now(UTC)
        for name, (visibility, internal) in PROJECTS.items():
            write(homes / name, {".fact/project.yaml": PROJECT_YAML.format(name=name)})
            declare_home(name, f"o/{name}", homes / name)
            seeded.owned[name] = await _seed_project(app, name, visibility, internal=internal)
            app.state.artifacts.put_bytes(seeded.owned[name]["artifact_key"], f"{name} log line\n".encode())
        await _seed_shared(seeded, now)
        await _seed_people(seeded, now)
        yield seeded


async def _seed_project(app: FastAPI, name: str, visibility: str, *, internal: bool) -> dict[str, str]:
    now, run_id = datetime.now(UTC), f"r-{name}"
    async with app.state.sessions() as session, session.begin():
        row = Project(name=name, home_repo=f"o/{name}", visibility=visibility, internal=internal)
        row.organization = await organizations.ensure(session)
        session.add(row)
        await session.flush()
        session.add(
            Run(
                id=run_id,
                workflow_id=f"wf-{name}",
                project_id=row.id,
                task_key=task_key(name),
                workflow_type="standard",
                pool=pool_key(name, POOL),
            )
        )
        step = Step(run_id=run_id, stage_id="implement", executor="agent", attempt=1, status=StepStatus.FINISHED)
        step.started_at = step.ended_at = now
        session.add(step)
        title = f"{name} task title"
        session.add(MirroredTask(key=task_key(name), project=name, title=title, state="open", body=f"{name} body"))
        await session.flush()
        session.add(_notification(row.id, run_id, name))
        step_id = step.id
    return {
        "project": name,
        "run_id": run_id,
        "step_id": str(step_id),
        "task_key": task_key(name),
        "gate_id": GATE,
        "artifact_key": step_key(run_id, "implement", 1, "output.log"),
    }


def _notification(project_id: int, run_id: str, name: str) -> Notification:
    return Notification(
        project_id=project_id,
        run_id=run_id,
        task_key=task_key(name),
        notification_type="gate_waiting",
        title=f"{name} waits at {GATE}",
        dedupe_key=f"gate_waiting:{run_id}:{GATE}",
    )


async def _seed_shared(seeded: Seeded, now: datetime) -> None:
    """Fill the fixtures no project owns: the public project's notification, pool `local`; each project's pool tokens."""
    async with seeded.app.state.sessions() as session:
        for name in PROJECTS:
            key = pool_key(name, POOL)
            seeded.tokens[key] = (await pool_tokens.create(session, key, "matrix", now=now)).token
            spare = await pool_tokens.create(session, pool_key(name, POOL), "spare", now=now)
            seeded.owned[name]["token_id"] = str(spare.row.id)
        seeded.tokens[OTHER_POOL] = (await pool_tokens.create(session, OTHER_POOL, "matrix", now=now)).token
        notification = await session.scalar(select(Notification.id).where(Notification.run_id == f"r-{PUBLIC}"))
    seeded.shared = {
        "notification_id": str(notification),
        "pool": POOL,
        "harness": "claude-code",  # a harness key of a pool
        "key": "k",  # an output's or a message's key
        "workflow_type": "standard",
        "stage_id": "implement",
        "attempt": "1",
        "name": "log",
        "owner": "o",  # a repository's: `o/log`
        "version": "0.0.0",  # of the docs for agents: another version's, the handler's 404
        "page": "sdk.md",
        "experiment": "e",  # an experiment's name: a run's exposure to it
        "request_id": "none",  # no request: the handler's 404
        "api_token_id": "999999",  # no one's: revoking it is the handler's 404, and no token of the matrix goes
        "device_id": "999999",  # no one's, as well
        "comparison_id": "999999",  # no project's: the handler's 404
        "file_id": "f0",  # no message's: the handler's 404
        "view_id": "matrix-view",
    }


async def _seed_people(seeded: Seeded, now: datetime) -> None:
    """Add each of `PEOPLE` with their role on every project, and keep their session cookie and API tokens."""
    users: dict[str, int] = {}
    async with seeded.app.state.sessions() as session, session.begin():
        project_ids = list(await session.scalars(select(Project.id).where(Project.name.in_(PROJECTS))))
        for name, (role, admin) in PEOPLE.items():
            user = User(supabase_id=f"matrix-{name}", factory_admin=admin, created_at=now)
            session.add(user)
            await session.flush()
            for project_id in project_ids if role else []:
                session.add(ProjectAccess(user_id=user.id, project_id=project_id, role=role, checked_at=now))
            seeded.cookies[name] = seeded.app.state.auth.sessions.issue(
                Identity(user_id=user.id, supabase_id=user.supabase_id)
            )
            users[name] = user.id
        for who, (name, writes, admin) in API_TOKENS.items():
            made = await api_tokens.create(session, users[name], who, write=writes, admin=admin, days=30, now=now)
            if who == CHAT_TOKEN:
                made.row.run_id = f"r-{PRIVATE}"
            seeded.api_tokens[who] = made.token

"""
Resolvers: how a project policy finds the project a request is about (`docs/spec/access.md`, Auth).

Each reads the path: the project's name, a run id, a task key, a gate (through its run), a step (through its run) or
an artifact key (its `runs/<run>/` prefix), and returns the project or answers 404. A start (`POST /runs`) names its
project in its body instead (`by_start`): its `project`, else its task's (an internal key's own project, any other the
project of its full mirror row). A start naming no project the mirror knows of resolves to none, which only an operator
passes (`fact.api.auth.policy`): it searches every project's task source.

A factory run with a subject project takes its access from the subject (`docs/spec/onboarding.md`, Onboarding a project,
Who acts on it; `docs/spec/ui-chats.md`, AI edit): the project it works for (`Run.for_project_id`, an AI edit), else its
task's subject (`MirroredTask.subject`, a project's onboarding). It resolves to the subject, marked `subject`, and the
policy asks `admin` on it for every action that is not a read: the subject's admins (and factory admins) answer its
gates, stop it and use its session, its members and viewers read it. A subject deleted since (an abandoned onboarding)
leaves the run the factory project's. When the path also names a project (`{project}`), a
nested run, task, gate or artifact of another project answers 404 as well, never 403, so no probe learns which
private names exist.
"""

from dataclasses import dataclass
from enum import StrEnum
from http import HTTPStatus

from fact.api.mirror import store as mirror_store
from fact.core.factory_project import is_factory
from fact.core.models import Project, Run, Step
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import is_internal, parse_key
from fastapi import HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

PROJECT_PARAM = "project"
RUNS_PREFIX = "runs/"
NOT_FOUND = "Not found"  # one answer for unknown, hidden and mismatched, so none tells them apart


def not_found() -> HTTPException:
    return HTTPException(HTTPStatus.NOT_FOUND, NOT_FOUND)


class By(StrEnum):
    PROJECT = "project"
    RUN = "run"
    TASK = "task"
    GATE = "gate"
    ARTIFACT = "artifact"
    STEP = "step"
    START = "start"


@dataclass(frozen=True)
class Resolved:
    """The project a request is about; `subject`: a factory run's subject, on which only its admins act."""

    project: Project
    subject: bool = False


@dataclass(frozen=True)
class Resolver:
    """Find a request's project `by` the path parameter `param` (a gate's `run_param` holds its run)."""

    by: By
    param: str
    run_param: str = "run_id"

    def __str__(self) -> str:
        """Write the resolver as the route snapshot does: `by_run(run_id)`, `by_gate(gate_id, run_id)`."""
        if self.by is By.START:  # the body's fields, not the path's
            return f"by_start({PROJECT_PARAM}, {self.param})"
        params = f"{self.param}, {self.run_param}" if self.by is By.GATE else self.param
        return f"by_{self.by}({params})"

    async def __call__(self, request: Request, session: AsyncSession) -> Resolved | None:
        """Return the request's project; None only for a start naming none (`_by_start`), which an operator may make."""
        value = str(request.path_params.get(self.param, ""))
        named = request.path_params.get(PROJECT_PARAM)
        if self.by is By.PROJECT:
            found = _plain(await _by_name(session, value))
        elif self.by is By.TASK:
            found = _plain(await _by_task(session, value, named))
        elif self.by is By.STEP:
            found = await _by_step(session, value)
        elif self.by is By.START:
            named_by_body = await _by_start(request, session, self.param)
            if named_by_body is None:
                return None
            found = _plain(named_by_body.project)
        else:
            found = await _by_run(session, self._run_id(request, value))
        if found is None or (named is not None and found.project.name != named):
            raise not_found()
        return found

    def _run_id(self, request: Request, value: str) -> str:
        if self.by is By.GATE:  # a gate id is unique within its run only: its run is the path's
            return str(request.path_params.get(self.run_param, "")) if value else ""
        if self.by is By.ARTIFACT:
            return _artifact_run_id(value)
        return value


def _artifact_run_id(key: str) -> str:
    """
    Return the run of an artifact key's `runs/<run>/` prefix, or "" when the key has none.

    A key with an empty, `.` or `..` segment names no run: the store would resolve it elsewhere than its prefix
    reads (`runs/r-a/../r-b/x` is `r-b`'s), so the project check would guard the wrong project.
    """
    segments = key.split("/")
    if not key.startswith(RUNS_PREFIX) or any(s in ("", ".", "..") for s in segments):
        return ""
    return segments[1]


async def _by_name(session: AsyncSession, name: str) -> Project | None:
    return await session.scalar(select(Project).where(Project.name == name)) if name else None


def _plain(project: Project | None) -> Resolved | None:
    return None if project is None else Resolved(project)


async def _by_run(session: AsyncSession, run_id: str) -> Resolved | None:
    """Return the project a run is about: a factory run's subject (`run_subject`), else its own."""
    run = await session.get(Run, run_id) if run_id else None
    if run is None:
        return None
    if (subject := await run_subject(session, run)) is not None:
        return Resolved(subject, subject=True)
    return _plain(await session.get(Project, run.project_id))


async def run_subject(session: AsyncSession, run: Run) -> Project | None:
    """
    Return the subject a run takes its access from, None for none.

    The project it works for (`Run.for_project_id`), else, for a factory run, its task's subject while that project
    exists.
    """
    if run.for_project_id is not None:
        return await session.get(Project, run.for_project_id)
    own = await session.get(Project, run.project_id)
    if own is None or not is_factory(own.name):
        return None
    task = await session.get(MirroredTask, run.task_id) if run.task_id is not None else None
    if task is None:
        task = await mirror_store.find(session, run.task_key)
    if task is None or task.subject is None:
        return None
    return await _by_name(session, task.subject)


async def _by_step(session: AsyncSession, step_id: str) -> Resolved | None:
    step = await session.get(Step, step_id) if step_id else None
    return None if step is None else await _by_run(session, step.run_id)


async def _by_task(session: AsyncSession, key: str, named: str | None) -> Project | None:
    """
    Return the project of the task's full mirror row, else the path's project (its route reads the task's source).

    A task with no full row and no project in the path is not found.
    """
    row = await mirror_store.find(session, key) if key else None
    if row is not None and not row.minimal and row.project is not None:
        return await _by_name(session, row.project)
    return await _by_name(session, named) if named is not None and key else None


@dataclass(frozen=True)
class _Named:
    project: Project | None  # None: the name the body gives is no project's


async def _by_start(request: Request, session: AsyncSession, key_field: str) -> _Named | None:
    """
    Return the project a start's JSON body names: its `project`, else its task's; None when it names none.

    An internal task is its key's project's (`fact:<project>/<name>`), any other its full mirror row's. A start naming
    no project the mirror knows of searches every project's task source, which only an operator may do.
    """
    named, key = await _start_fields(request, key_field)
    if named:
        return _Named(await _by_name(session, named))
    if not key:
        return None
    if is_internal(key):
        try:
            return _Named(await _by_name(session, parse_key(key).project or ""))
        except ValueError:
            return None
    row = await mirror_store.find(session, key)
    if row is None or row.minimal or row.project is None:
        return None
    return _Named(await _by_name(session, row.project))


async def _start_fields(request: Request, key_field: str) -> tuple[str, str]:
    """Return a start body's project and task key, each "" when it is not a string (the route refuses the body)."""
    try:
        body = await request.json()
    except ValueError:  # not JSON: the route refuses it (422) once the caller may start runs at all
        return "", ""
    if not isinstance(body, dict):
        return "", ""
    named, key = body.get(PROJECT_PARAM), body.get(key_field)
    return (named if isinstance(named, str) else ""), (key if isinstance(key, str) else "")


async def find_project(session: AsyncSession, name: str) -> Project | None:
    """Return the project named `name`, or None."""
    return await _by_name(session, name)


def by_project(param: str = PROJECT_PARAM) -> Resolver:
    return Resolver(By.PROJECT, param)


def by_run(param: str = "run_id") -> Resolver:
    return Resolver(By.RUN, param)


def by_task(param: str = "key") -> Resolver:
    return Resolver(By.TASK, param)


def by_gate(param: str = "gate_id", run_param: str = "run_id") -> Resolver:
    return Resolver(By.GATE, param, run_param)


def by_artifact(param: str = "key") -> Resolver:
    return Resolver(By.ARTIFACT, param)


def by_step(param: str = "step_id") -> Resolver:
    return Resolver(By.STEP, param)


def by_start(key_field: str = "task_key") -> Resolver:
    """Find a start's project from its body: its `project`, else the project of its task `key_field` (`_by_start`)."""
    return Resolver(By.START, key_field)

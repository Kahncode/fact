"""
New project and its onboarding page over HTTP (`docs/spec/onboarding.md`; `fact.api.onboarding`).

`POST /projects` takes a name, a home and New project's choices (`OnboardingChoices`). Once the person is `admin` on the
home by GitHub (`fact.api.home_admin`; a factory admin skips it), it reads the home (422 saying what the App lacks, 409
when a project has it already) and registers the project `onboarding`, its choices on it. A home with a valid `.fact/`
makes it `active` at once (`fact.api.onboarding_activation`). Nothing runs either way: fact runs nothing for a project
before it has a runner of its own, its setup included.

`GET /projects/{project}/onboarding` is what the page's checklist and its prompt need: whether the project is still
onboarding, what is wrong with the `.fact/project.yaml` its home's default branch has (`config_problem`) or why
fact could not read the home (`access_problem`: GitHub failed, the App is not there), and the facts
the prompt for the person's agent is written from (the home, its pool, this factory's fact version and the ref its
`fact-check` runs at, the docs for agents at that version, the starter files). `POST /projects/{project}/onboarding/check`
reads the home again and makes the project live if its file reads now: the page's Check again, where no webhook tells it
of a push.

Abandon is Delete project (`DELETE /projects/{project}`, `fact.api.routers.projects`): nothing ran, so nothing is left.
"""

from typing import Annotated

from fact.api import analytics_tasks, audit
from fact.api.auth import USER
from fact.api.auth import chat_words as words
from fact.api.auth.chat_acts import ChatLevel, chat_act
from fact.api.auth.policy import home_admin, project
from fact.api.auth.resolvers import by_project
from fact.api.deps import get_session
from fact.api.home_admin import grant_registrant, require_home_admin
from fact.api.lookups import project_or_404
from fact.api.onboarding import read_home, register
from fact.api.onboarding_activation import HomeProblem, activate_if_ready, home_problem
from fact.api.project_home import HomeError
from fact.api.projects import is_onboarding, projects_by_home
from fact.api.routers.projects import project_out
from fact.api.schemas import ProjectOut
from fact.api.temporal_namespaces import ensure_namespace
from fact.core.agent_docs import AgentPage, docs_url
from fact.core.fact_check import FACT_REF, check_line
from fact.core.github import split_full_name
from fact.core.models import Project, Repository
from fact.core.onboarding import SCAFFOLD_POOL, OnboardingChoices, ScaffoldInput, TaskSourceChoice
from fact.core.project_config import FACT_DIR
from fact.core.project_names import PROJECT_NAME, check_chosen_name
from fact.core.starter_config import starter_files
from fact.core.version import VERSION
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1")  # each route declares its class

Session = Annotated[AsyncSession, Depends(get_session)]

PROJECT_NAME_MAX_CHARS = 200


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=PROJECT_NAME_MAX_CHARS, pattern=PROJECT_NAME)
    home: str = Field(max_length=300)  # GitHub "owner/repo", which will hold the project's `.fact/`
    # New project's options, which the starter `project.yaml` is written from; a home with one keeps its own
    choices: OnboardingChoices = Field(default_factory=OnboardingChoices)

    @field_validator("home")
    @classmethod
    def _full_name(cls, value: str) -> str:
        split_full_name(value)
        return value

    @field_validator("name")
    @classmethod
    def _chosen(cls, value: str) -> str:
        return check_chosen_name(value)


class StarterFile(BaseModel):
    path: str  # under the home, such as `.fact/project.yaml`
    content: str


class Onboarding(BaseModel):
    """Where a project's onboarding stands, and what the prompt for the person's agent is written from."""

    project: str
    status: str  # `onboarding`, or `active` once its home holds a valid `.fact/`
    # why the `.fact/project.yaml` its home's default branch has does not make it live; None: none yet, or it is live
    config_problem: str | None = None
    access_problem: str | None = None  # why fact could not read the home just now, which says nothing of its file
    home: str
    default_branch: str
    task_source: TaskSourceChoice  # New project's choice: the home's issues, or fact's own tasks
    runner_pool: str  # the pool the starter `project.yaml` declares, which Connect a runner joins
    fact_version: str  # this factory's
    docs_url: str  # the index of fact's docs for agents at that version, on this factory's address; it ends with `/`
    docs_pages: list[AgentPage]  # every page there is, each a path under `docs_url`: a prompt links no other
    check_command: str  # `fact-check` at the factory's commit, one line for the person's shell
    webhooks: bool  # a push tells the page by itself; off, the page has Check again
    starter_files: list[StarterFile] = Field(default_factory=list)


@router.post("/projects", dependencies=[USER, home_admin()], status_code=status.HTTP_201_CREATED)
async def create_project(body: ProjectCreate, request: Request, session: Session) -> ProjectOut:
    """Register the project `onboarding`, or `active` if its home is set up already; nothing runs for it."""
    viewer, settings = request.state.viewer, request.app.state.settings
    confirmed = await require_home_admin(session, settings, viewer, body.home)
    if await session.scalar(select(Project).where(func.lower(Project.name) == body.name.lower())) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Project {body.name} exists already")
    if (other := (await projects_by_home(session)).get(body.home.lower())) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Project {other} has {body.home} as its home already")
    try:
        branch = await read_home(settings, body.home)
    except HomeError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    try:
        project = await register(
            session, settings, body.name, body.home, branch, choices=body.choices, user_id=viewer.user_id
        )
        if confirmed:  # the registrant's role: no refresh reads an onboarding project
            viewer = await grant_registrant(session, viewer, project)
        await session.commit()
    except IntegrityError as exc:  # created meanwhile by another request
        raise HTTPException(status.HTTP_409_CONFLICT, f"Project {body.name} exists already") from exc
    await ensure_namespace(request.app.state.temporal, settings, project.name)  # its runs' once it is active
    detail = {"home": body.home, "choices": body.choices.model_dump(mode="json")}
    await audit.record(session, request, "project.create", body.name, project=project, detail=detail)
    analytics_tasks.project_registered(session, project, viewer.user_id, body.choices)
    await session.commit()
    await activate_if_ready(request.app.state, session, project)
    return await project_out(session, project, viewer, settings)


@router.get("/projects/{project}/onboarding", dependencies=[USER, project("read", by_project())])
async def get_onboarding(project: str, request: Request, session: Session) -> Onboarding:
    """Return whether the project is onboarding, what is wrong with its home's `.fact/`, and its prompt's facts."""
    row = await project_or_404(session, project)
    return await _onboarding(request, session, row)


@router.post(
    "/projects/{project}/onboarding/check",
    dependencies=[
        USER,
        project("write", by_project()),
        chat_act(
            ChatLevel.EASY, words.says("Check the setup of {} again", "Checked the setup of {} again", words.AGAIN)
        ),
    ],
)
async def check_onboarding(project: str, request: Request, session: Session) -> Onboarding:
    """Read the home's `.fact/project.yaml` again and make the project live if it reads now (Check again)."""
    row = await project_or_404(session, project)
    await activate_if_ready(request.app.state, session, row)
    return await _onboarding(request, session, row)


async def _onboarding(request: Request, session: AsyncSession, row: Project) -> Onboarding:
    settings = request.app.state.settings
    problem = await home_problem(settings, row) if is_onboarding(row) else HomeProblem()
    branch = await _default_branch(session, row)
    choices = OnboardingChoices.stored(row.onboarding_choices)
    sha, version = getattr(request.app.state, "factory_version", (None, VERSION))
    spec = ScaffoldInput(project=row.name, home=row.home_repo, default_branch=branch, choices=choices)
    return Onboarding(
        project=row.name,
        status=row.status,
        config_problem=problem.config,
        access_problem=problem.access,
        home=row.home_repo,
        default_branch=branch,
        task_source=choices.task_source,
        runner_pool=SCAFFOLD_POOL,
        fact_version=version,
        docs_url=docs_url(settings),
        docs_pages=list(AgentPage),
        check_command=check_line(sha or FACT_REF),
        webhooks=settings.github_webhooks,
        starter_files=[StarterFile(path=f"{FACT_DIR}/{p}", content=c) for p, c in starter_files(spec).items()],
    )


async def _default_branch(session: AsyncSession, row: Project) -> str:
    """Return the home's default branch, as registered; `main` when its row is gone (a live project's config moved it)."""
    query = select(Repository.default_branch).where(
        Repository.project_id == row.id, func.lower(Repository.full_name) == row.home_repo.lower()
    )
    return await session.scalar(query) or "main"

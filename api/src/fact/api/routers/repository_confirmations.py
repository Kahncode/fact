"""
Confirming a repository a project names (`docs/spec/project-isolation.md`, A repository is confirmed once).

`GET /projects/{project}/repository-confirmations` (the project's admins, as its Settings) lists the repositories its
config names that no admin of them has confirmed yet (`fact.api.repository_confirmations.waiting`), each saying
whether the viewer may confirm it and, when not, why. `POST /projects/{project}/repositories/{owner}/{name}/confirm`
(a project admin) records the viewer as having confirmed it, once GitHub says they are `admin` on it now, read with
their login as registering reads the home (`fact.api.home_admin`); 403 otherwise, GitHub not answering included: fail
closed. A factory admin needs `admin` on it too: the confirmation is a person who administers the repository.
"""

import asyncio
from datetime import datetime
from typing import Annotated

from fact.api import audit
from fact.api.auth import USER
from fact.api.auth import chat_words as words
from fact.api.auth.chat_acts import ChatLevel, chat_act
from fact.api.auth.policy import project
from fact.api.auth.resolvers import by_project
from fact.api.deps import get_session
from fact.api.home_admin import CONCURRENCY, github_login
from fact.api.lookups import project_or_404
from fact.api.project_access.github import AccessUnresolvedError, is_repository_admin
from fact.api.repository_confirmations import confirm, is_confirmed, waiting
from fact.core.access_models import User
from fact.core.github import GitHubAppConfigError
from fact.core.github import app as github_app
from fact.core.models import Project, Repository
from fact.core.settings import Settings
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]


class WaitingRepository(BaseModel):
    full_name: str
    role: str | None = None
    can_confirm: bool  # the viewer is `admin` on it on GitHub now
    reason: str | None = None  # why the viewer cannot confirm it


class RepositoryConfirmations(BaseModel):
    waiting: list[WaitingRepository] = []  # by name


class ConfirmedRepository(BaseModel):
    full_name: str
    confirmed_by: str | None = None  # their GitHub login; None for the home, which its registration confirmed
    confirmed_at: datetime | None = None  # None for a home registered before confirmations were recorded


async def _refusal(settings: Settings, login: str | None, full_name: str) -> str | None:
    """Why `login` may not confirm `full_name` now, read on GitHub; None when they are `admin` on it."""
    if login is None:
        return f"Confirming it needs admin on {full_name} on GitHub: sign in with GitHub"
    try:
        admin = await is_repository_admin(github_app.shared_app(settings), login, full_name)
    except AccessUnresolvedError, GitHubAppConfigError:
        return f"GitHub could not say whether {login} is admin on {full_name} now (or the GitHub App does not reach it)"
    return None if admin else f"Confirming it needs admin on {full_name} on GitHub, which {login} does not have"


@router.get("/projects/{project}/repository-confirmations", dependencies=[project("admin", by_project())])
async def get_repository_confirmations(project: str, request: Request, session: Session) -> RepositoryConfirmations:
    """List the repositories waiting for an admin of them to confirm them, and whether the viewer may; reads GitHub."""
    row = await project_or_404(session, project)
    rows = await waiting(session, row)
    login = await github_login(session, request.state.viewer)
    gate = asyncio.Semaphore(CONCURRENCY)

    async def refusal(full_name: str) -> str | None:
        async with gate:
            return await _refusal(request.app.state.settings, login, full_name)

    reasons = await asyncio.gather(*(refusal(r.full_name) for r in rows))
    return RepositoryConfirmations(
        waiting=[
            WaitingRepository(full_name=r.full_name, role=r.role, can_confirm=reason is None, reason=reason)
            for r, reason in zip(rows, reasons, strict=True)
        ]
    )


async def _repository(session: AsyncSession, project: Project, full_name: str) -> Repository:
    query = select(Repository).where(
        Repository.project_id == project.id, func.lower(Repository.full_name) == full_name.lower()
    )
    repo = await session.scalar(query)
    if repo is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{full_name} is not a repository of {project.name}")
    return repo


@router.post(
    "/projects/{project}/repositories/{owner}/{name}/confirm",
    dependencies=[
        project("admin", by_project()),
        chat_act(
            ChatLevel.CONSEQUENCES,
            words.says(
                "Confirm a repository of {}",
                "Confirmed a repository of {}",
                f"fact may then write to it. {words.ADMIN}",
            ),
        ),
    ],
)
async def confirm_repository(
    project: str, owner: str, name: str, request: Request, session: Session
) -> ConfirmedRepository:
    """Record the viewer as having confirmed the repository, once GitHub says they are `admin` on it; else 403."""
    row = await project_or_404(session, project)
    repo = await _repository(session, row, f"{owner}/{name}")
    viewer = request.state.viewer
    if not is_confirmed(repo, row.home_repo):
        login = await github_login(session, viewer)
        if (refused := await _refusal(request.app.state.settings, login, repo.full_name)) is not None:
            raise HTTPException(status.HTTP_403_FORBIDDEN, refused)
        confirm(repo, viewer.user_id)
        await audit.record(session, request, "repository.confirm", repo.full_name, project=row)
        await session.commit()
    return await _confirmed(session, repo)


async def _confirmed(session: AsyncSession, repo: Repository) -> ConfirmedRepository:
    by = None
    if repo.confirmed_by is not None:
        by = await session.scalar(select(User.github_login).where(User.id == repo.confirmed_by))
    return ConfirmedRepository(full_name=repo.full_name, confirmed_by=by, confirmed_at=repo.confirmed_at)

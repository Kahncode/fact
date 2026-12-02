"""
`resolve(app, user, project)`: a person's role on a project, read from GitHub with the App's installation token.

Their effective permission on the project's home repository (`GET /repos/{home}/collaborators/{login}/permission`,
which needs only the App's Metadata read): `admin` is `admin`, `write` (which `maintain` reads as) is `member`, `read`
(which `triage` reads as) is `viewer` only when the home is private, as everyone reads a public one. Other
repositories of the project are ignored. A person without a GitHub login, or one GitHub does not know, has no role.
A call that fails raises `AccessUnresolvedError`: the caller then leaves the rows as they are, never granting more.
`homes` keeps each home's `private` flag across the calls of one refresh, so a home is read once per refresh, and
`hook` sees each answer (the sync records its rate budget).
"""

from collections.abc import Awaitable, Callable
from urllib.parse import quote

import httpx
from fact.core.access_models import User
from fact.core.enums import AccessRole
from fact.core.github import GitHubError, GitHubForbiddenError, GitHubNotFoundError, split_full_name
from fact.core.github.app import GitHubApp
from fact.core.logging import get_logger
from fact.core.models import Project

log = get_logger(__name__)
MISSING_PERMISSION = (
    "GitHub refused to read a collaborator's permission on the project's home: the GitHub App needs the Metadata "
    "repository permission (read) and must be installed on the home; until then this person's role stays unresolved"
)


ResponseHook = Callable[[httpx.Response], Awaitable[None]]


class AccessUnresolvedError(Exception):
    """GitHub could not be read: the person's role on the project is unknown, and their rows stay as they were."""


def role_for(permission: str | None, role_name: str | None, *, private: bool) -> AccessRole | None:
    """Map GitHub's permission (and role name: `maintain` reads as `write`) to a role; None: no role."""
    if permission == "admin":
        return AccessRole.ADMIN
    if permission in {"write", "maintain"} or role_name == "maintain":
        return AccessRole.MEMBER
    if permission == "read" and private:
        return AccessRole.VIEWER
    return None


async def resolve(
    app: GitHubApp,
    user: User,
    project: Project,
    homes: dict[str, bool] | None = None,
    hook: ResponseHook | None = None,
) -> AccessRole | None:
    """Return `user`'s role on `project` from GitHub; raise `AccessUnresolvedError` when GitHub cannot be read."""
    if not user.github_login:
        return None
    owner, repo = split_full_name(project.home_repo)
    homes = {} if homes is None else homes
    home = project.home_repo.lower()
    try:
        token = await app.installation_token(project.home_repo)
        async with app.api_client(token.token) as client:
            if hook is not None:
                client.event_hooks["response"].insert(0, hook)  # before the hook raising on errors
            if home not in homes:
                homes[home] = bool((await client.get(f"/repos/{owner}/{repo}")).json().get("private"))
            private = homes[home]
            try:
                path = f"/repos/{owner}/{repo}/collaborators/{quote(user.github_login, safe='')}/permission"
                body = (await client.get(path)).json()
            except GitHubNotFoundError:  # no such GitHub user (a login renamed since): no role
                return None
    except GitHubForbiddenError as exc:
        log.error(  # noqa: TRY400 - the hint is what helps, not a traceback
            "access_permission_missing",
            project=project.name,
            home=project.home_repo,
            error=str(exc),
            hint=MISSING_PERMISSION,
        )
        raise AccessUnresolvedError from exc
    except (GitHubError, httpx.HTTPError) as exc:
        log.warning("access_unresolved", project=project.name, home=project.home_repo, error=str(exc))
        raise AccessUnresolvedError from exc
    return role_for(body.get("permission"), body.get("role_name"), private=private)


async def is_repository_admin(app: GitHubApp, login: str, full_name: str) -> bool:
    """
    Whether `login` has `admin` on the repository `full_name` now, read from GitHub with the App's token.

    What registering a project checks, before any row exists. Raise `AccessUnresolvedError` when GitHub cannot be read.
    """
    owner, repo = split_full_name(full_name)
    try:
        token = await app.installation_token(full_name)
        async with app.api_client(token.token) as client:
            path = f"/repos/{owner}/{repo}/collaborators/{quote(login, safe='')}/permission"
            try:
                body = (await client.get(path)).json()
            except GitHubNotFoundError:  # no such GitHub user, or not a collaborator GitHub shows
                return False
    except (GitHubError, httpx.HTTPError) as exc:
        log.warning("home_admin_unresolved", home=full_name, error=str(exc))
        raise AccessUnresolvedError from exc
    return role_for(body.get("permission"), body.get("role_name"), private=True) is AccessRole.ADMIN

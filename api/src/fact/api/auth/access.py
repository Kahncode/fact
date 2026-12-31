"""
Who may do what to a project, and which projects a person's pages list (`docs/spec/access.md`, Auth).

`can(viewer, project, action)` is the only place access is decided; routes and policies ask it and never check again.
`listed(viewer, project)` is what Home, the Inbox, notifications, search and the stream list (`docs/spec/access.md`,
Factory admins reach everything, listed nowhere). Both read the viewer's roles, loaded from the access table
(`project_access`, only the rows that count now: `fact.api.project_access.rows.effective_role`) when its policy
resolved it (`load_access`), never GitHub.

- A factory admin (a person with the `factory_admin` flag) and the factory's own service credential pass `can` on
  every project, internal ones (`Project.internal`) included.
- A person needs `viewer` to read, `member` to write and `admin` for an admin action; their read of a public project
  is never less than an anonymous visitor's.
- An anonymous visitor reads a public project that is not internal, and nothing else (`docs/spec/access.md`, Public
  projects); a runner and a webhook never pass a project policy.
- `listed` is a person's own projects (any role), a factory admin's too: a project that passes `can` but is not listed
  still opens by link. A factory admin also lists the internal projects, on which no one has a role (in a
  dev environment every project, `fact.api.projects`). The service lists every project: it is
  the factory, not a person.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from types import MappingProxyType

from fact.api.project_access.rows import effective_role
from fact.core.access_models import ProjectAccess, User
from fact.core.enums import AccessRole, ChatAllowance, ProjectVisibility
from fact.core.models import Project
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


class Principal(StrEnum):
    USER = "user"  # a person signed in
    RUNNER = "runner"  # a runner worker, with its pool token
    SERVICE = "service"  # the factory itself: its foreman, `fact dev`'s token
    WEBHOOK = "webhook"  # GitHub, by the delivery's signature
    ANONYMOUS = "anonymous"  # no credential


class Action(StrEnum):
    READ = "read"
    WRITE = "write"
    ADMIN = "admin"


# The least role each action needs.
NEEDS: dict[Action, AccessRole] = {Action.READ: AccessRole.VIEWER, Action.WRITE: AccessRole.MEMBER}
NEEDS[Action.ADMIN] = AccessRole.ADMIN
RANK: dict[AccessRole, int] = {AccessRole.VIEWER: 0, AccessRole.MEMBER: 1, AccessRole.ADMIN: 2}
NO_ROLES: Mapping[int, AccessRole] = MappingProxyType({})


@dataclass(frozen=True)
class ChatScope:
    """The chat an API token is for (`fact.api.auth.chat_scope`): its run, its first run, and the projects it may use."""

    run_id: str
    chat_run_id: str
    project_id: int  # the chat's own
    task_key: str
    projects: frozenset[int]  # the chat's own, and each other its person allowed


@dataclass(frozen=True)
class ChatActed:
    """A chat's call let through (`fact.api.auth.chat_gate`), which its audit entries name."""

    request_id: str
    run_id: str
    allowed_by: ChatAllowance
    recorded: list[str] = field(default_factory=list, hash=False, compare=False)  # the actions its route recorded

    def detail(self) -> dict[str, str]:
        return {"run_id": self.run_id, "allowed_by": self.allowed_by.value, "request_id": self.request_id}


@dataclass(frozen=True)
class TokenGrant:
    """The API token a person's request came with (`fact.api.auth.api_tokens`): which one, and its rights."""

    id: int
    name: str
    write: bool  # False: a Read token, refused on every method but GET and HEAD
    admin: bool  # False: the person's admin rights are left out (`api_tokens.narrow`)
    chat: ChatScope | None = None  # a chat's: it reaches the chat's projects alone, and asks before it writes


@dataclass(frozen=True)
class Viewer:
    """
    Who a request is, as access sees it: a person carries their `users` id, flag and roles, a runner its pools.

    `roles` maps a project id to the person's role on it, only the rows that count now and never an internal project;
    `internal` holds the internal projects' ids for a factory admin, who lists them. In a chat, a factory admin has the
    role `admin` on its projects, an internal one included (`fact.api.auth.api_tokens.narrow`).
    """

    principal: Principal
    pools: frozenset[str] | None = None  # a runner's pool tokens' pools (`<project>/<pool>`); None: any
    user_id: int | None = None  # a signed-in person's (`fact.core.access_models.User`)
    supabase_id: str | None = None  # their account's (`users.supabase_id`), which their `users` row must have
    cookie: bool = False  # a person by the session cookie, a session only while a `users` row has both ids
    token: TokenGrant | None = None  # a person by an API token, whose rights narrow theirs
    factory_admin: bool = False  # a person's `users.factory_admin`
    roles: Mapping[int, AccessRole] = field(default=NO_ROLES, hash=False, compare=False)
    internal: frozenset[int] = field(default=frozenset(), hash=False, compare=False)
    whole: Viewer | None = field(default=None, hash=False, compare=False)  # a chat's token: its person, not narrowed
    acted: ChatActed | None = None  # a chat's token on a write: how its person allowed it


ANONYMOUS = Viewer(Principal.ANONYMOUS)


def is_factory_admin(viewer: Viewer) -> bool:
    """Whether the viewer operates the factory: a person with the factory admin flag, or the factory's own service."""
    return viewer.principal is Principal.SERVICE or (viewer.principal is Principal.USER and viewer.factory_admin)


def is_public(project: Project) -> bool:
    """Whether anyone may read the project: public, and not internal."""
    return project.visibility == ProjectVisibility.PUBLIC and not project.internal


def role_of(viewer: Viewer, project: Project) -> AccessRole | None:
    """Return the person's role on the project, None for no role (or no person)."""
    in_chat = viewer.token is not None and viewer.token.chat is not None  # its roles are a factory admin's there
    if viewer.principal is not Principal.USER or (project.internal and not in_chat):
        return None
    return viewer.roles.get(project.id)


def can(viewer: Viewer, project: Project, action: Action) -> bool:
    """Whether `viewer` may `action` `project`."""
    if is_factory_admin(viewer):
        return True
    role = role_of(viewer, project)
    if role is not None and RANK[role] >= RANK[NEEDS[action]]:
        return True
    if viewer.principal in {Principal.USER, Principal.ANONYMOUS}:
        return action is Action.READ and is_public(project)
    return False


def access_of(viewer: Viewer, project: Project) -> Action:
    """Return the most `viewer` may do to a project it reads: `admin`, `write` or `read` (the UI never infers it)."""
    for action in (Action.ADMIN, Action.WRITE):
        if can(viewer, project, action):
            return action
    return Action.READ


def listed(viewer: Viewer, project: Project) -> bool:
    """Whether the viewer's pages list the project: a person's own (any role), a factory admin's too; all for the service."""
    if viewer.principal is Principal.SERVICE:
        return True
    return role_of(viewer, project) is not None or (is_factory_admin(viewer) and project.internal)


def listed_ids(viewer: Viewer) -> frozenset[int] | None:
    """Return the ids of the projects `listed` lets through, None for every one (the service): a query's filter."""
    if viewer.principal is Principal.SERVICE:
        return None
    return frozenset(viewer.roles) | viewer.internal if viewer.principal is Principal.USER else frozenset()


def acts_in(viewer: Viewer) -> frozenset[int]:
    """Return the projects the person's pages list and they may act in."""
    needed = RANK[NEEDS[Action.WRITE]]
    return frozenset(p for p, role in viewer.roles.items() if RANK[role] >= needed) | viewer.internal


def lists_unaddressed(viewer: Viewer) -> bool:
    """Whether the viewer's lists show what is about no project (a factory problem): a factory admin's do."""
    return is_factory_admin(viewer)


async def load_access(session: AsyncSession, viewer: Viewer, max_age: timedelta) -> Viewer | None:
    """
    Return the person `viewer` with their factory admin flag and the roles that count now; any other as it is.

    None when no `users` row has both the person's ids (`user_id` and `supabase_id`): a session cookie of an account
    unknown here, or of a row that is now another account's, which never gets that row's flag or roles.
    """
    if viewer.principal is not Principal.USER:
        return viewer
    if viewer.user_id is None or viewer.supabase_id is None:
        return None
    user = (
        await session.execute(select(User.supabase_id, User.factory_admin).where(User.id == viewer.user_id))
    ).first()
    if user is None or user.supabase_id != viewer.supabase_id:
        return None
    admin = bool(user.factory_admin)
    query = (
        select(ProjectAccess)
        .join(Project, Project.id == ProjectAccess.project_id)
        .where(ProjectAccess.user_id == viewer.user_id, ~Project.internal)
    )
    now = datetime.now(UTC)
    owned = list(await session.scalars(select(Project.id).where(Project.internal))) if admin else []
    roles = {
        row.project_id: role
        for row in await session.scalars(query)
        if (role := effective_role(row, now, max_age)) is not None
    }
    return replace(viewer, factory_admin=admin, roles=MappingProxyType(roles), internal=frozenset(owned))

"""
The audit log (`docs/spec/access.md`, Factory admins reach everything, listed nowhere): who did each action.

`record` appends one `audit_log` row for an action a person takes, in the caller's transaction (the caller commits):
`actor` is their `users` id, and `via` is `factory_admin` when they are a factory admin with no role on the project
acted on. A write made with an API token records the token's id and name in `detail` (`api_token`), so a program's
action is told from the person's own, and one a chat's agent made the chat's run, its request and how it was allowed
(`chat`); such a write is recorded even where a person's own is not (`fact.api.chat_requests.end_act`). Only a person is an actor: for the service or a runner (`Viewer.user_id` None)
it records nothing.

`record_pool` appends what fact did to a runner pool by itself (`pool_audit_log`): the pause of a runner configuration
error a step raised, which no person set.

Every `user`-class route that writes calls it, unless `api/tests/test_audit.py`'s allowlist says why not, so a new
write route is a reviewed diff.
"""

from dataclasses import dataclass
from typing import Any

from fact.api.auth.access import ChatActed, TokenGrant, Viewer
from fact.core.access_models import ProjectAccess, User
from fact.core.audit_models import AuditEntry, PoolAuditEntry
from fact.core.enums import AuditVia
from fact.core.models import Project, Run
from fastapi import Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

SUBJECT_MAX = 300  # `audit_log.subject`


@dataclass(frozen=True)
class Actor:
    """Who an action is recorded for: the person's `users` id, and how they reached the project if not by a role."""

    user_id: int
    via: AuditVia | None = None
    token: TokenGrant | None = None  # the API token they acted with, None for their own session
    acted: ChatActed | None = None  # in a chat, through its agent: which one, and how they allowed it


async def actor_of(session: AsyncSession, viewer: Viewer, project: Project | None) -> Actor | None:
    """
    Return who `viewer` acts as on `project` (None: factory-wide), None when the viewer is not a person.

    A factory admin with no `project_access` row on the project acts `via` `factory_admin`; any role counts, as it
    lists the project for them.
    """
    if viewer.user_id is None:
        return None
    admin = await session.scalar(select(User.factory_admin).where(User.id == viewer.user_id))
    if not admin or project is None:
        return Actor(viewer.user_id, token=viewer.token, acted=viewer.acted)
    role = await session.scalar(
        select(ProjectAccess.id).where(ProjectAccess.user_id == viewer.user_id, ProjectAccess.project_id == project.id)
    )
    return Actor(viewer.user_id, None if role is not None else AuditVia.FACTORY_ADMIN, viewer.token, viewer.acted)


async def record(  # noqa: PLR0913 - the row's fields
    session: AsyncSession,
    who: Request | Viewer | Actor | None,
    action: str,
    subject: str,
    *,
    project: Project | None = None,
    detail: dict[str, Any] | None = None,
) -> None:
    """
    Append the action `who` took on `subject` (in `project`, None for a factory-wide one); nothing for no person.

    `who` is the request (its viewer, and the project its project policy resolved unless `project` is given), a
    viewer, or an `Actor` taken before the project went (`actor_of`), to record a project's deletion with no project.
    """
    if isinstance(who, Request):
        project = project or getattr(who.state, "project", None)
        who = who.state.viewer
    actor = await actor_of(session, who, project) if isinstance(who, Viewer) else who
    if actor is None:
        return
    if actor.token is not None:  # a program's action, told apart from the person's own
        detail = {**(detail or {}), "api_token": {"id": actor.token.id, "name": actor.token.name}}
    if actor.acted is not None:
        detail = {**(detail or {}), "chat": actor.acted.detail()}
        actor.acted.recorded.append(action)
    session.add(
        AuditEntry(
            actor=actor.user_id,
            via=actor.via,
            project_id=project.id if project is not None else None,
            action=action,
            subject=subject,
            detail=detail or {},
        )
    )


def record_pool(session: AsyncSession, pool: str, action: str, run: Run, detail: dict[str, Any]) -> None:
    """Append the action fact took on `pool` by itself, for what a step of `run` raised; the caller commits."""
    session.add(PoolAuditEntry(pool=pool, project_id=run.project_id, run_id=run.id, action=action, detail=detail))

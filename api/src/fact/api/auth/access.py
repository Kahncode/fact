"""
Who may do what to a project: the one decision every project policy asks (`docs/spec/19-cloud.md`, Auth).

`can(viewer, project, action)` is the only place access is decided; routes and policies ask it and never check again.
Today a signed-in account and the factory's own service credential may read and write any project but an internal
one (of the `_factory` organization, `fact.api.organizations`), which only a factory admin reaches (any signed-in
account until roles, and the factory itself). An anonymous visitor may read a public project that is not internal, and
nothing else (`16-decisions.md`, Public projects); a
runner never passes a project policy. Memberships and roles change this module only.
"""

from dataclasses import dataclass
from enum import StrEnum

from fact.api.organizations import is_internal
from fact.core.enums import ProjectVisibility
from fact.core.models import Project


class Principal(StrEnum):
    USER = "user"  # a person signed in
    RUNNER = "runner"  # a runner worker, with its pool token
    SERVICE = "service"  # the factory itself: the control worker, `fact dev`'s token
    WEBHOOK = "webhook"  # GitHub, by the delivery's signature
    ANONYMOUS = "anonymous"  # no credential


class Action(StrEnum):
    READ = "read"
    WRITE = "write"


@dataclass(frozen=True)
class Viewer:
    """Who a request is, as access sees it: a person carries their `users` id, a pool token's runner its pool."""

    principal: Principal
    pool: str | None = None
    user_id: int | None = None  # a signed-in person's (`fact.core.access_models.User`)


ANONYMOUS = Viewer(Principal.ANONYMOUS)


def is_factory_admin(viewer: Viewer) -> bool:
    """Whether the viewer operates the factory: any signed-in account until roles, and the factory's own service."""
    return viewer.principal in {Principal.USER, Principal.SERVICE}


def is_public(project: Project) -> bool:
    """Whether anyone may read the project: public, and never the factory's own."""
    return project.visibility == ProjectVisibility.PUBLIC and not is_internal(project)


def can(viewer: Viewer, project: Project, action: Action) -> bool:
    """Whether `viewer` may `action` `project`."""
    if is_internal(project):
        return is_factory_admin(viewer)
    if viewer.principal is Principal.ANONYMOUS:
        return action is Action.READ and is_public(project)
    return viewer.principal in {Principal.USER, Principal.SERVICE}


def access_of(viewer: Viewer, project: Project) -> Action:
    """Return what `viewer` may do to a project it reads: `write`, else `read` (the UI shows it, never infers it)."""
    return Action.WRITE if can(viewer, project, Action.WRITE) else Action.READ

"""
People's roles on projects, read from GitHub into `project_access` (`16-decisions.md`, Access comes from GitHub, one way).

`resolve` reads one person's role on one project from GitHub (`github`); `effective_role` says whether a stored row
counts now (`rows`, fail closed); `refresh` fills the rows at sign-in, for a webhook and in the task sync; `users`
makes the `users` rows at sign-in. Access checks read the rows only, never GitHub.
"""

from fact.api.project_access.github import AccessUnresolvedError, resolve, role_for
from fact.api.project_access.refresh import (
    Limits,
    Refreshed,
    accessible_projects,
    due_projects,
    refresh_pairs,
    stale_pairs,
)
from fact.api.project_access.rows import effective_role, record
from fact.api.project_access.users import github_identity, has_role, local_user, signed_in_user, uses_github

__all__ = [
    "AccessUnresolvedError",
    "Limits",
    "Refreshed",
    "accessible_projects",
    "due_projects",
    "effective_role",
    "github_identity",
    "has_role",
    "local_user",
    "record",
    "refresh_pairs",
    "resolve",
    "role_for",
    "signed_in_user",
    "stale_pairs",
    "uses_github",
]

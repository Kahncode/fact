"""Auth on every route (`docs/spec/19-cloud.md`, Auth): classes, credentials, the route guard and local sign-in."""

from fact.api.auth.authenticator import Authenticator, authenticator
from fact.api.auth.classes import AuthClass
from fact.api.auth.guard import PUBLIC, RUNNER, SERVICE, USER, WEBHOOK, Requires, UnclassedRouteError, mount

__all__ = [
    "PUBLIC",
    "RUNNER",
    "SERVICE",
    "USER",
    "WEBHOOK",
    "AuthClass",
    "Authenticator",
    "Requires",
    "UnclassedRouteError",
    "authenticator",
    "mount",
]

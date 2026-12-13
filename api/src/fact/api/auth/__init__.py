"""Auth on every route (`docs/spec/19-cloud.md`, Auth): classes, credentials, the route guard and local sign-in."""

from fact.api.auth.authenticator import Authenticator, authenticator, url_signer
from fact.api.auth.classes import AuthClass
from fact.api.auth.guard import POOL, PRESIGNED, PUBLIC, RUNNER, SERVICE, USER, WEBHOOK, Requires, UnclassedRouteError
from fact.api.auth.mounting import mount

__all__ = [
    "POOL",
    "PRESIGNED",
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
    "url_signer",
]

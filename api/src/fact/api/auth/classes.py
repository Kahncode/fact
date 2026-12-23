"""The classes a route declares (`docs/spec/access.md`, Auth), and which credentials each accepts."""

from enum import StrEnum


class AuthClass(StrEnum):
    USER = "user"  # a person: the UI's session cookie
    RUNNER = "runner"  # a runner worker: its pool token (#108)
    SERVICE = "service"  # internal callers: a service token; locally `fact dev`'s token (`fact.core.local_auth`)
    WEBHOOK = "webhook"  # GitHub: the App's webhook signature
    PRESIGNED = "presigned"  # a presigned URL of the local artifact store: its own signature (`fact.core.presign`)
    PUBLIC = (
        "public"  # anyone: `/health`, `/version`, the JWKS and the docs for agents only (read-only, no side effects)
    )
    POOL = "pool"  # a runner of the path's pool (its pool token) or a person: a pool's pause (`pool_writer()`)


# The credential classes each route class accepts. A service is the factory itself: the control worker reads runs as
# the UI does, and locally one worker is both the control worker and the runner, so it also passes user and runner
# routes. A person never passes a runner or service route, nor a runner a user or service one; a `pool` route takes
# both, and its policy (`pool_writer()`) limits a pool token to its own pool.
ACCEPTS: dict[AuthClass, frozenset[AuthClass]] = {
    AuthClass.USER: frozenset({AuthClass.USER, AuthClass.SERVICE}),
    AuthClass.RUNNER: frozenset({AuthClass.RUNNER, AuthClass.SERVICE}),
    AuthClass.SERVICE: frozenset({AuthClass.SERVICE}),
    AuthClass.WEBHOOK: frozenset({AuthClass.WEBHOOK}),
    AuthClass.POOL: frozenset({AuthClass.USER, AuthClass.RUNNER, AuthClass.SERVICE}),
}

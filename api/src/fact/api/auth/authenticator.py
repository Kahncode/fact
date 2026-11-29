"""
Who a request is: the class of its credential, from its Bearer token or, without one, its session cookie.

`app.state.auth` holds it. Tokens map to their class (locally `fact dev`'s token is `service`, accepted only in
`local`, `test` and `dev`); stored pool tokens (#108) are another provider to come. A Supabase Auth JWT is no
credential here: `POST /api/v1/auth/session` verifies it once (`supabase`) and sets the session cookie, which is.
"""

import hmac
from dataclasses import dataclass, field

from fact.api.auth.classes import AuthClass
from fact.api.auth.session import COOKIE, SessionSigner
from fact.api.auth.supabase import SupabaseVerifier, supabase_verifier
from fact.core.local_auth import ensure_local_token
from fact.core.settings import Settings
from fastapi import Request

BEARER = "bearer"


@dataclass(frozen=True)
class Caller:
    """A request's credential: its class, and whether it came as the session cookie (writes then check `Origin`)."""

    auth_class: AuthClass
    cookie: bool = False


class BadCredentialError(Exception):
    """A credential was sent but is not valid: the request is refused, never tried as anonymous."""


@dataclass
class Authenticator:
    tokens: dict[str, AuthClass] = field(default_factory=dict)
    sessions: SessionSigner | None = None
    supabase: SupabaseVerifier | None = None

    def add_token(self, token: str, auth_class: AuthClass) -> None:
        self.tokens[token] = auth_class

    def _token_class(self, token: str) -> AuthClass | None:
        found = [cls for known, cls in self.tokens.items() if hmac.compare_digest(known.encode(), token.encode())]
        return found[0] if found else None

    def identify(self, request: Request) -> Caller | None:
        """Return the caller, None without a credential; raise `BadCredentialError` for one that is not valid."""
        header = request.headers.get("authorization")
        if header is not None:
            scheme, _, token = header.partition(" ")
            cls = self._token_class(token.strip()) if scheme.lower() == BEARER and token.strip() else None
            if cls is None:
                raise BadCredentialError
            return Caller(cls)
        cookie = request.cookies.get(COOKIE)
        if cookie is None:
            return None
        if self.sessions is None or not self.sessions.valid(cookie):
            raise BadCredentialError
        return Caller(AuthClass.USER, cookie=True)


class AuthConfigError(Exception):
    """Supabase sign-in is set up but nothing can sign the session cookie it would set."""


def authenticator(settings: Settings) -> Authenticator:
    """
    Return the API's providers.

    In `local`, `test` and `dev`, the local one, whose token also signs the session cookies; elsewhere
    `session_secret` signs them. With `supabase.url`, a Supabase JWT can be exchanged for one.
    """
    auth = Authenticator(supabase=supabase_verifier(settings.supabase))
    if settings.is_dev_environment():
        token = ensure_local_token(settings)
        auth.add_token(token, AuthClass.SERVICE)
        auth.sessions = SessionSigner(token)
    elif settings.session_secret is not None:
        auth.sessions = SessionSigner(settings.session_secret.get_secret_value())
    if auth.supabase is not None and auth.sessions is None:
        msg = "supabase.url is set but FACT_SESSION_SECRET is not: it signs the session cookie"
        raise AuthConfigError(msg)
    return auth

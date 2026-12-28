"""
Who a request is: the class of its credential, from its Bearer token or, without one, its session cookie.

`app.state.auth` holds it. Tokens map to their class (locally `fact dev`'s token is `service`, accepted only in
`local`, `test` and `dev`); a pool token (`pool_tokens`, stored hashed) is a `runner` credential limited to its pool,
and its runner names its machine in `X-Fact-Machine-Id` on every call. A runner serving several pools sends the
token of each: the first as its Bearer token, the others in `X-Fact-Pool-Tokens` (comma-separated); it reaches the
pools of all of them. A revoked one refuses its own pool alone (`Caller.revoked_pools`, named in the answer), and the
request only when no valid one is beside it (`RevokedTokensError`). An unknown one refuses the request, and so does,
with 403 (`OtherMachineError`), one bound to another machine (`pool_tokens.bind`, by its first heartbeat). A GitHub
runners job's OIDC token
(`fact.core.github.oidc`, verified against GitHub's JWKS with fact's audience) is a `runner` credential that only the
exchange route takes (`Caller.github_job`), and the run token it gets there one limited to its run (`Caller.run_id`,
`run_tokens`). A person's API token (`api_tokens`, stored hashed) is a `user` credential: that person, with the
token's rights (`Caller.api_token`); it is no cookie, so no `Origin` is asked. A Supabase Auth JWT is no credential here: `POST /api/v1/auth/session` verifies it once (`supabase`) and sets the session cookie, which is.
"""

import hmac
import secrets
from dataclasses import dataclass, field

from fact.api.auth import api_tokens, pool_tokens, run_tokens
from fact.api.auth.access import TokenGrant
from fact.api.auth.classes import AuthClass
from fact.api.auth.session import COOKIE, Identity, SessionSigner
from fact.api.auth.supabase import SupabaseVerifier, supabase_verifier
from fact.core.github.oidc import GitHubJob, GitHubOidcVerifier, InvalidOidcTokenError, is_github_oidc
from fact.core.local_auth import ensure_local_token
from fact.core.presign import URLSigner
from fact.core.settings import Settings
from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

BEARER = "bearer"
MACHINE_HEADER = "x-fact-machine-id"  # a pool token's runner names its machine with it on every call
POOL_TOKENS_HEADER = "x-fact-pool-tokens"  # a runner's other pools' tokens, beside its Bearer one, comma-separated
MACHINE_ID_MAX = 200
POOL_TOKENS_MAX = 50  # pools one runner serves, at most


@dataclass(frozen=True)
class Caller:
    """A request's credential: its class, and whether it came as the session cookie (writes then check `Origin`)."""

    auth_class: AuthClass
    cookie: bool = False
    # the pools of a runner's pool tokens (`<project>/<pool>`): the only pools whose runs it reaches (None: any)
    pools: frozenset[str] | None = None
    machine_id: str | None = None  # the runner's machine, with a pool token
    token_ids: tuple[int, ...] = ()  # the ids of its valid pool tokens
    bearer_token_id: int | None = None  # the id of the one sent as Bearer; None: revoked, or no pool token
    revoked_pools: frozenset[str] = frozenset()  # the pools of the revoked ones it sent, which it does not reach
    identity: Identity | None = None  # who signed in, with the session cookie (all None for a local sign-in)
    run_id: str | None = None  # a run token's run: the only run it reaches, on `runner(run=True)` routes only
    github_job: GitHubJob | None = None  # a GitHub runners job's verified OIDC token: the exchange route only
    api_token: TokenGrant | None = None  # a person's API token: who it is in `identity`, its rights here


class BadCredentialError(Exception):
    """A credential was sent but is not valid: the request is refused, never tried as anonymous."""


class RevokedTokensError(BadCredentialError):
    """Every pool token of the call is revoked: `pools`, theirs."""

    def __init__(self, pools: frozenset[str]) -> None:
        self.pools = pools
        super().__init__(f"revoked pool tokens: {', '.join(sorted(pools))}")


class NoMachineIdError(Exception):
    """A pool token came without its runner's machine id."""


@dataclass
class Authenticator:
    tokens: dict[str, AuthClass] = field(default_factory=dict)
    sessions: SessionSigner | None = None
    supabase: SupabaseVerifier | None = None
    pool_sessions: async_sessionmaker[AsyncSession] | None = None  # where pool and run tokens are looked up
    github_oidc: GitHubOidcVerifier | None = None  # GitHub runners jobs' OIDC tokens
    seen_pool_tokens: pool_tokens.SeenTokens = field(default_factory=pool_tokens.SeenTokens)

    def add_token(self, token: str, auth_class: AuthClass) -> None:
        self.tokens[token] = auth_class

    def _token_class(self, token: str) -> AuthClass | None:
        found = [cls for known, cls in self.tokens.items() if hmac.compare_digest(known.encode(), token.encode())]
        return found[0] if found else None

    async def _bearer(self, request: Request, token: str) -> Caller:
        cls = self._token_class(token)
        if cls is not None:
            return Caller(cls)
        if token.startswith(run_tokens.PREFIX) and self.pool_sessions is not None:
            run_id = await run_tokens.run_of(self.pool_sessions, token)
            if run_id is None:
                raise BadCredentialError
            return Caller(AuthClass.RUNNER, run_id=run_id)
        if token.startswith(api_tokens.PREFIX) and self.pool_sessions is not None:
            return await self._api_token(token)
        if self.github_oidc is not None and is_github_oidc(token):
            try:
                return Caller(AuthClass.RUNNER, github_job=await self.github_oidc.verify(token))
            except InvalidOidcTokenError:
                raise BadCredentialError from None
        if not token.startswith(pool_tokens.PREFIX) or self.pool_sessions is None:
            raise BadCredentialError
        machine_id = request.headers.get(MACHINE_HEADER, "").strip()
        if not machine_id or len(machine_id) > MACHINE_ID_MAX:
            raise NoMachineIdError
        used = await self._used([token, *_more_tokens(request)], machine_id)
        valid = [u for u in used if not u.revoked]
        pools = frozenset(u.pool for u in valid)
        revoked = frozenset(u.pool for u in used) - pools
        if not valid:
            raise RevokedTokensError(revoked)
        return Caller(
            AuthClass.RUNNER,
            pools=pools,
            machine_id=machine_id,
            token_ids=tuple(u.id for u in valid),
            bearer_token_id=None if used[0].revoked else used[0].id,
            revoked_pools=revoked,
        )

    async def _api_token(self, token: str) -> Caller:
        """Return the person of a valid API token, with its rights; `BadCredentialError` for one not valid."""
        assert self.pool_sessions is not None  # noqa: S101 - checked by the caller
        used = await api_tokens.use(self.pool_sessions, token)
        if used is None:
            raise BadCredentialError
        identity = Identity(user_id=used.user_id, supabase_id=used.supabase_id)
        return Caller(AuthClass.USER, identity=identity, api_token=used.grant)

    async def _used(self, tokens: list[str], machine_id: str) -> list[pool_tokens.Used]:
        """
        Return the records of the runner's pool tokens, in order, the revoked ones included.

        Raise `BadCredentialError` for any one unknown, `pool_tokens.OtherMachineError` for one bound to another
        machine.
        """
        assert self.pool_sessions is not None  # noqa: S101 - checked by the caller
        if len(tokens) > POOL_TOKENS_MAX:
            raise BadCredentialError
        found: list[pool_tokens.Used] = []
        for token in tokens:
            used = (
                await pool_tokens.use(self.pool_sessions, token, machine_id, seen=self.seen_pool_tokens)
                if token.startswith(pool_tokens.PREFIX)
                else None
            )
            if used is None:
                raise BadCredentialError
            found.append(used)
        return found

    async def identify(self, request: Request) -> Caller | None:
        """
        Return the caller, None without a credential.

        Raise `BadCredentialError` for a credential that is not valid (`RevokedTokensError` when every pool token sent is
        revoked), `NoMachineIdError` for a pool token without
        its machine id, `pool_tokens.OtherMachineError` for a pool token bound to another machine.
        """
        header = request.headers.get("authorization")
        if header is not None:
            scheme, _, token = header.partition(" ")
            if scheme.lower() != BEARER or not token.strip():
                raise BadCredentialError
            return await self._bearer(request, token.strip())
        cookie = request.cookies.get(COOKIE)
        if cookie is None:
            return None
        identity = None if self.sessions is None else self.sessions.read(cookie)
        if identity is None:
            raise BadCredentialError
        return Caller(AuthClass.USER, cookie=True, identity=identity)


def _more_tokens(request: Request) -> list[str]:
    """Return the pool tokens a runner sends beside its Bearer one (`X-Fact-Pool-Tokens`)."""
    return [t.strip() for t in request.headers.get(POOL_TOKENS_HEADER, "").split(",") if t.strip()]


class AuthConfigError(Exception):
    """Supabase sign-in is set up but nothing can sign the session cookie it would set."""


def authenticator(settings: Settings, sessions: async_sessionmaker[AsyncSession] | None = None) -> Authenticator:
    """
    Return the API's providers.

    In `local`, `test` and `dev`, the local one, whose token also signs the session cookies; elsewhere
    `session_secret` signs them. `service_token`, when set, is a `service` credential in every environment. With `supabase.url`, a Supabase JWT can be exchanged for one. Pool tokens are
    looked up in `sessions`' database.
    """
    auth = Authenticator(
        supabase=supabase_verifier(settings.supabase),
        pool_sessions=sessions,
        github_oidc=GitHubOidcVerifier(settings.github_runners.audience),
    )
    if settings.is_dev_environment():
        token = ensure_local_token(settings)
        auth.add_token(token, AuthClass.SERVICE)
        auth.sessions = SessionSigner(token)
    elif settings.session_secret is not None:
        auth.sessions = SessionSigner(settings.session_secret.get_secret_value())
    if settings.service_token is not None:  # hosted internal callers: the task sync, a deploy
        auth.add_token(settings.service_token.get_secret_value(), AuthClass.SERVICE)
    if auth.supabase is not None and auth.sessions is None:
        msg = "supabase.url is set but FACT_SESSION_SECRET is not: it signs the session cookie"
        raise AuthConfigError(msg)
    return auth


def signing_secret(settings: Settings) -> str | None:
    """Return the secret that signs the sessions: `fact dev`'s token in dev, else `session_secret`, None without one."""
    if settings.is_dev_environment():
        return ensure_local_token(settings)
    return settings.session_secret.get_secret_value() if settings.session_secret is not None else None


def url_signer(settings: Settings) -> URLSigner:
    """
    Sign the local artifact store's presigned URLs with the API's secret.

    That is `fact dev`'s token in dev, else `session_secret`, else a key of this process (its URLs then end with it,
    and the runner asks again).
    """
    return URLSigner(signing_secret(settings) or secrets.token_hex(32))

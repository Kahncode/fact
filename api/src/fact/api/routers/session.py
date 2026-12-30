"""
The UI's session, hosted or local (`docs/spec/access.md`, Auth).

- `POST /api/v1/auth/session`: the Supabase Auth access token, as the Bearer token, is verified once against the
  project's JWKS (issuer, audience, expiry) and exchanged for the session cookie (`fact.api.auth.session`), once the
  account's `users` row is made (its GitHub identity read from Supabase Auth) and its roles are read from GitHub
  (`fact.api.auth.admission`); an account with no GitHub identity and no factory admin flag gets 403 and
  no cookie
- `GET /api/v1/auth/session` (`user`): whether the caller is signed in, and who (from the JWT's identity claims,
  carried in the cookie; all null for a local sign-in or a service token), and whether they are a factory admin (the
  UI's Admin entry; the local sign-in is one) and may invite (`fact.api.routers.invitations`), and the factory's halt and breaking upgrade, which every page shows (`fact.api.factory_halt`,
  `fact.api.upgrade_hold`); the person's roles on quiet projects are read again first when they are old, as the sync
  does not (`fact.api.project_access.own`);
  the UI sends a 401 to its login page, which a cookie whose account no `users` row has gets too
  (`fact.api.auth.viewer`)
- `POST /api/v1/auth/logout` (`user`, `signed_in(stale=True)`): clear the session cookie, one of an unknown account
  included

The cookie the exchange sets names the account's `users` row and its Supabase user id (`users.supabase_id`).

The JWT is that first route's credential: without one, or with one that is not valid (badly signed, expired, another
issuer or audience, or no Supabase set up), it answers 401 like any route without valid credentials.
"""

from dataclasses import replace
from http import HTTPStatus
from typing import Annotated

from fact.api import factory_halt, upgrade_hold
from fact.api.auth import USER, AuthClass, Requires
from fact.api.auth.access import is_factory_admin
from fact.api.auth.admission import admit, read_identity
from fact.api.auth.authenticator import BEARER, Caller
from fact.api.auth.guard import INVALID, SIGNED_OUT, unauthorized
from fact.api.auth.policy import signed_in
from fact.api.auth.session import Identity, clear_cookie, set_cookie
from fact.api.auth.supabase import InvalidJwtError
from fact.api.authors import author_of
from fact.api.deps import get_session
from fact.api.factory_halt import HaltOut
from fact.api.project_access.own import refresh_own
from fact.api.upgrade_hold import UpgradeHoldOut
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1/auth")
NOT_SET_UP = "Supabase sign-in is not set up on this factory"
NO_ACCESS = "this account has no GitHub identity: sign in with GitHub"


class SessionOut(BaseModel):
    auth_class: AuthClass  # `user` for the session cookie; `service` for the factory's own token
    name: str | None = None  # the provider's full name (GitHub's, say)
    author: str  # what their messages are signed with (`fact.api.authors`): the UI heads those "You"
    email: str | None = None
    avatar_url: str | None = None  # an https URL
    provider: str | None = None  # how they signed in with Supabase: `github`, `email`, ...
    factory_admin: bool = False  # they operate the factory: the UI shows Admin (`/admin`)
    can_invite: bool = False  # a factory admin of a factory set up to invite: Admin lists Invite beta-tester
    halt: HaltOut | None = None  # the factory's halt (the kill switch): every page shows it in a banner
    upgrade: UpgradeHoldOut | None = None  # a breaking upgrade holding the factory: every page shows it in a banner
    user_id: int | None = None  # fact's id of the person (`users.id`), the UI's analytics person; None for the service


class SupabaseJwt(Requires):
    """The `user` credential of the exchange alone: a Supabase Auth JWT, verified here."""

    def __init__(self) -> None:
        super().__init__(AuthClass.USER)

    async def __call__(self, request: Request) -> None:
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        token = token.strip()
        if scheme.lower() != BEARER or not token:
            raise unauthorized(SIGNED_OUT)
        verifier = request.app.state.auth.supabase
        if verifier is None:
            raise unauthorized(NOT_SET_UP)
        try:
            claims = await verifier.verify(token)
        except InvalidJwtError:
            raise unauthorized(INVALID) from None
        request.state.identity = Identity.from_claims(claims)
        request.state.claims = claims
        request.state.token = token
        request.state.caller = Caller(AuthClass.USER, identity=request.state.identity)  # who `signed_in()` sees


@router.post("/session", status_code=HTTPStatus.NO_CONTENT, dependencies=[Depends(SupabaseJwt()), signed_in()])
async def create_session(request: Request, response: Response) -> None:
    state = request.app.state
    claims = request.state.claims
    identity = await read_identity(state.auth.supabase, request.state.token, claims)
    user = await admit(state.settings, state.sessions, claims, identity)
    if user is None:
        raise HTTPException(HTTPStatus.FORBIDDEN, NO_ACCESS)
    identity = replace(request.state.identity, user_id=user.id, supabase_id=user.supabase_id)
    set_cookie(response, request, state.auth.sessions.issue(identity))


@router.get("/session", dependencies=[USER, signed_in()])
async def read_session(request: Request, session: Annotated[AsyncSession, Depends(get_session)]) -> SessionOut:
    caller = request.state.caller
    identity = caller.identity or Identity()
    admin = is_factory_admin(request.state.viewer)
    if (user_id := request.state.viewer.user_id) is not None:
        await refresh_own(request.app.state.settings, session, user_id)
    return SessionOut(
        auth_class=caller.auth_class,
        name=identity.name,
        author=await author_of(request, session),
        email=identity.email,
        avatar_url=identity.avatar_url,
        provider=identity.provider,
        factory_admin=admin,
        can_invite=admin and request.app.state.inviter is not None,
        halt=await factory_halt.read(session),
        upgrade=await upgrade_hold.read(session),
        user_id=user_id,
    )


@router.post("/logout", status_code=HTTPStatus.NO_CONTENT, dependencies=[USER, signed_in(stale=True)])
async def logout(request: Request, response: Response) -> None:
    clear_cookie(response, request)

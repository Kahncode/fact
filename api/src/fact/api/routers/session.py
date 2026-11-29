"""
The UI's session, hosted or local (`docs/spec/19-cloud.md`, Auth).

- `POST /api/v1/auth/session`: the Supabase Auth access token, as the Bearer token, is verified once against the
  project's JWKS (issuer, audience, expiry) and exchanged for the session cookie (`fact.api.auth.session`)
- `GET /api/v1/auth/session` (`user`): whether the caller is signed in; the UI sends a 401 to its login page
- `POST /api/v1/auth/logout` (`user`): clear the session cookie

The JWT is that first route's credential: without one, or with one that is not valid (badly signed, expired, another
issuer or audience, or no Supabase set up), it answers 401 like any route without valid credentials.
"""

from http import HTTPStatus

from fact.api.auth import USER, AuthClass, Requires
from fact.api.auth.authenticator import BEARER
from fact.api.auth.guard import INVALID, SIGNED_OUT, unauthorized
from fact.api.auth.session import clear_cookie, set_cookie
from fact.api.auth.supabase import InvalidJwtError
from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel

router = APIRouter(prefix="/api/v1/auth")
NOT_SET_UP = "Supabase sign-in is not set up on this factory"


class SessionOut(BaseModel):
    auth_class: AuthClass  # `user` for the session cookie; `service` for the factory's own token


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
            await verifier.verify(token)
        except InvalidJwtError:
            raise unauthorized(INVALID) from None


@router.post("/session", status_code=HTTPStatus.NO_CONTENT, dependencies=[Depends(SupabaseJwt())])
async def create_session(request: Request, response: Response) -> None:
    set_cookie(response, request, request.app.state.auth.sessions.issue())


@router.get("/session", dependencies=[USER])
async def read_session(request: Request) -> SessionOut:
    return SessionOut(auth_class=request.app.state.auth.identify(request).auth_class)


@router.post("/logout", status_code=HTTPStatus.NO_CONTENT, dependencies=[USER])
async def logout(request: Request, response: Response) -> None:
    clear_cookie(response, request)

"""
Local sign-in, mounted only in `local`, `test` and `dev`, with the local provider.

- `POST /api/v1/auth/local/codes` (`service`): a one-time code, for `fact dev` to open `/auth/local?code=<code>`
- `GET /auth/local?code=...`: exchange the code, once and within minutes, for the session cookie of the `local` user (a
  factory admin, `fact.api.project_access.users.local_user`), then go to the UI

The code is the sign-in URL's credential: without it, or with one used or expired, the exchange answers 401 like any
route without valid credentials.
"""

from datetime import UTC, datetime
from http import HTTPStatus

from fact.api.auth import SERVICE, AuthClass, Requires
from fact.api.auth.authenticator import Caller
from fact.api.auth.guard import unauthorized
from fact.api.auth.policy import service, signed_in
from fact.api.auth.session import Identity, set_cookie
from fact.api.auth.sign_in import create_code, redeem
from fact.api.project_access.users import local_user
from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

router = APIRouter()
SIGN_IN_PATH = "/auth/local"
USED_OR_EXPIRED = "this sign-in link was used or has expired: `fact dev` prints a new one at each start"


class SignInCodeOut(BaseModel):
    code: str
    path: str  # the sign-in URL's path and query, on the UI's origin
    expires_at: datetime


class SignInCode(Requires):
    """The `user` credential of the sign-in URL alone: its one-time code, used here."""

    def __init__(self) -> None:
        super().__init__(AuthClass.USER)

    async def __call__(self, request: Request) -> None:
        code = request.query_params.get("code")
        if not code or not await redeem(request.app.state.sessions, code):
            raise unauthorized(USED_OR_EXPIRED)
        request.state.caller = Caller(AuthClass.USER)  # who `signed_in()` sees


@router.post("/api/v1/auth/local/codes", status_code=HTTPStatus.CREATED, dependencies=[SERVICE, service()])
async def create_sign_in_code(request: Request) -> SignInCodeOut:
    code, expires_at = await create_code(request.app.state.sessions)
    return SignInCodeOut(code=code, path=f"{SIGN_IN_PATH}?code={code}", expires_at=expires_at)


@router.get(SIGN_IN_PATH, dependencies=[Depends(SignInCode()), signed_in()], include_in_schema=False)
async def sign_in_locally(request: Request) -> RedirectResponse:
    async with request.app.state.sessions() as session:
        user = await local_user(session, datetime.now(UTC))
        await session.commit()
    response = RedirectResponse("/", status_code=HTTPStatus.SEE_OTHER)
    set_cookie(
        response,
        request,
        request.app.state.auth.sessions.issue(Identity(user_id=user.id, supabase_id=user.supabase_id)),
    )
    return response

"""
A person's API tokens (`docs/spec/access.md`, API tokens; `docs/spec/ui-settings.md`, API tokens), `user` routes.

Each is the person's own session alone (`account()`): an API token gets 403 on all three, and the service, which is no
person, has no tokens.

- `GET /api/v1/account/api-tokens`: their tokens not revoked, expired ones included, never a token itself nor its hash;
  and whether a token of theirs may carry Admin (`admin_offered`), so the UI never infers it.
- `POST /api/v1/account/api-tokens`: make one (201), Read or Read and write, with or without Admin, for 30, 90 or 365
  days; the response is the only time the token is shown. Admin is 403 for a person with no admin right.
- `DELETE /api/v1/account/api-tokens/{api_token_id}`: revoke one of theirs (204), expired or not; 404 for another
  person's. Its row stays.
"""

from datetime import UTC, datetime
from typing import Annotated, Literal

from fact.api import audit
from fact.api.auth import USER
from fact.api.auth import api_tokens as tokens
from fact.api.auth.access import Viewer
from fact.api.auth.policy import account
from fact.api.deps import get_session
from fact.core.auth_models import ApiToken
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1/account", dependencies=[USER, account()])

Session = Annotated[AsyncSession, Depends(get_session)]
TOKEN_NAME_MAX_CHARS = 200
NO_ADMIN_RIGHT = "you have no admin right for a token to carry: you are admin on no project"


class ApiTokenOut(BaseModel):
    id: int
    name: str
    write: bool  # False: Read
    admin: bool  # it carries its person's admin rights
    created_at: datetime
    expires_at: datetime
    expired: bool  # it no longer works: listed until removed
    last_used_at: datetime | None


class ApiTokensOut(BaseModel):
    tokens: list[ApiTokenOut]
    admin_offered: bool  # the person has an admin right, so Create token offers Admin


class ApiTokenCreate(BaseModel):
    name: str = Field(min_length=1, max_length=TOKEN_NAME_MAX_CHARS)
    write: bool = False
    admin: bool = False
    days: Literal[30, 90, 365] = 90


class ApiTokenCreated(BaseModel):
    """The new token's record, and the token itself: shown this once, never again."""

    record: ApiTokenOut
    token: str


def _out(row: ApiToken, now: datetime) -> ApiTokenOut:
    created, expires = tokens.aware(row.created_at), tokens.aware(row.expires_at)
    assert created is not None  # noqa: S101 (a NOT NULL column)
    assert expires is not None  # noqa: S101 (a NOT NULL column)
    return ApiTokenOut(
        id=row.id,
        name=row.name,
        write=row.write,
        admin=row.admin,
        created_at=created,
        expires_at=expires,
        expired=tokens.expired(row, now),
        last_used_at=tokens.aware(row.last_used_at),
    )


def _person(request: Request) -> tuple[Viewer, int]:
    viewer: Viewer = request.state.viewer
    assert viewer.user_id is not None  # noqa: S101 - `account()` passes a person alone
    return viewer, viewer.user_id


@router.get("/api-tokens")
async def list_api_tokens(request: Request, session: Session) -> ApiTokensOut:
    viewer, user_id = _person(request)
    now = datetime.now(UTC)
    rows = await tokens.listed(session, user_id)
    return ApiTokensOut(tokens=[_out(r, now) for r in rows], admin_offered=tokens.offers_admin(viewer))


@router.post("/api-tokens", status_code=status.HTTP_201_CREATED)
async def create_api_token(body: ApiTokenCreate, request: Request, session: Session) -> ApiTokenCreated:
    viewer, user_id = _person(request)
    if body.admin and not tokens.offers_admin(viewer):
        raise HTTPException(status.HTTP_403_FORBIDDEN, NO_ADMIN_RIGHT)
    name = body.name.strip() or body.name
    created = await tokens.create(session, user_id, name, write=body.write, admin=body.admin, days=body.days)
    detail = {"token_id": created.row.id, "write": body.write, "admin": body.admin, "days": body.days}
    await audit.record(session, request, "api_token.create", name, detail=detail)
    await session.commit()
    return ApiTokenCreated(record=_out(created.row, datetime.now(UTC)), token=created.token)


@router.delete("/api-tokens/{api_token_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_api_token(api_token_id: int, request: Request, session: Session) -> Response:
    _viewer, user_id = _person(request)
    row = await tokens.revoke(session, user_id, api_token_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"You have no API token {api_token_id}")
    await audit.record(session, request, "api_token.revoke", row.name, detail={"token_id": api_token_id})
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)

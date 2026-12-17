"""
Invitations (`docs/spec/access.md`, Sign-in is GitHub, by invitation): a factory admin invites a person by email.

- `POST /api/v1/invitations` (`{email}`, `factory_admin()`): create the person's account on Supabase, confirmed, unless
  it has one, and send them fact's invitation (`fact.api.invitations.inviter`). Answer whether the account is new.
  Without the Supabase secret key, Resend's key or the UI's URL, 503: inviting is not set up. When Supabase or Resend
  refuses, 502 naming which; inviting again is always safe and finishes the invitation.

The audit row records the invitation without the address, and the request log masks it (`fact.api.body_capture`).
"""

from http import HTTPStatus
from typing import Annotated

from fact.api import audit
from fact.api.auth import USER
from fact.api.auth.policy import factory_admin
from fact.api.deps import get_session
from fact.api.invitations.inviter import SUPABASE, InvitationError, Inviter
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1/invitations", dependencies=[USER, factory_admin()])
NOT_SET_UP = "Inviting is not set up on this factory: it needs supabase.secret_key, email.resend_api_key and ui.url"
EMAIL_MAX = 320  # the longest address RFC 3696 allows


class InvitationIn(BaseModel):
    email: str = Field(min_length=3, max_length=EMAIL_MAX, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class InvitationOut(BaseModel):
    account_created: bool  # false: the address already had an account, and the email went again


def _failure(error: InvitationError) -> str:
    if error.service == SUPABASE:
        return f"Supabase did not create the account ({error}). Nothing was sent: try again."
    return f"The account is ready, but Resend did not send the email ({error}). Try again to send it."


@router.post("", status_code=HTTPStatus.OK)
async def invite(
    body: InvitationIn, request: Request, session: Annotated[AsyncSession, Depends(get_session)]
) -> InvitationOut:
    """Create the person's account unless it exists, then email them fact's invitation."""
    inviter: Inviter | None = request.app.state.inviter
    if inviter is None:
        raise HTTPException(HTTPStatus.SERVICE_UNAVAILABLE, NOT_SET_UP)
    try:
        created = await inviter.invite(body.email)
    except InvitationError as exc:
        raise HTTPException(HTTPStatus.BAD_GATEWAY, _failure(exc)) from None
    await audit.record(session, request, "invitation.send", "invitation", detail={"account_created": created})
    await session.commit()
    return InvitationOut(account_created=created)

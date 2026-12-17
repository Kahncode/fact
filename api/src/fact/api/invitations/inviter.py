"""
Inviting a person: their account on Supabase, confirmed, then fact's invitation through Resend.

`Inviter.invite` creates the account with Supabase Auth's admin API (`POST <url>/auth/v1/admin/users`, the secret key,
`email_confirm: true`); an address that already has an account is no error. It then sends the invitation
(`emails.invitation`), whose button opens the UI's `/login` and carries no token. Both steps can run again, so
inviting the same address again finishes an invitation that failed halfway and sends the email once more.

Neither key nor the address is ever logged: a failure logs which service refused and its status code alone, since an
answer's body may repeat the address.
"""

from dataclasses import dataclass, field
from http import HTTPStatus
from typing import Any

import httpx
from fact.api.invitations.emails import invitation
from fact.core.logging import get_logger
from fact.core.settings import Settings

RESEND_URL = "https://api.resend.com/emails"
SUPABASE = "Supabase"
RESEND = "Resend"
TIMEOUT = 15.0
# GoTrue's codes for an address that already has an account (its 422 answer's `error_code`)
EXISTING_ACCOUNT = frozenset({"email_exists", "user_already_exists"})

log = get_logger(__name__)


class InvitationError(Exception):
    """One of the two services refused or could not be reached: `service` names it, `Supabase` or `Resend`."""

    def __init__(self, service: str, status: int | None) -> None:
        self.service = service
        self.status = status
        answer = f"answered {status}" if status is not None else "could not be reached"
        super().__init__(f"{service} {answer}")


@dataclass(frozen=True)
class Inviter:
    supabase_url: str
    secret_key: str = field(repr=False)
    resend_api_key: str = field(repr=False)
    sender: str
    ui_url: str
    transport: httpx.AsyncBaseTransport | None = None  # tests serve a fake Supabase and Resend

    async def invite(self, email: str) -> bool:
        """Create `email`'s account unless it has one, then send the invitation; return whether the account is new."""
        async with httpx.AsyncClient(transport=self.transport, timeout=TIMEOUT) as client:
            created = await self._create_account(client, email)
            await self._send(client, email)
        return created

    async def _create_account(self, client: httpx.AsyncClient, email: str) -> bool:
        url = f"{self.supabase_url.rstrip('/')}/auth/v1/admin/users"
        headers = {"apikey": self.secret_key, "Authorization": f"Bearer {self.secret_key}"}
        response = await _post(client, SUPABASE, url, headers, {"email": email, "email_confirm": True})
        if response.is_success:
            return True
        if response.status_code == HTTPStatus.UNPROCESSABLE_CONTENT and _error_code(response) in EXISTING_ACCOUNT:
            return False
        raise _refused(SUPABASE, response.status_code)

    async def _send(self, client: httpx.AsyncClient, email: str) -> None:
        message = invitation(self.ui_url)
        body = {"from": self.sender, "to": [email], "subject": message.subject, "html": message.html}
        body["text"] = message.text
        headers = {"Authorization": f"Bearer {self.resend_api_key}"}
        response = await _post(client, RESEND, RESEND_URL, headers, body)
        if not response.is_success:
            raise _refused(RESEND, response.status_code)


async def _post(
    client: httpx.AsyncClient, service: str, url: str, headers: dict[str, str], body: dict[str, Any]
) -> httpx.Response:
    try:
        return await client.post(url, headers=headers, json=body)
    except httpx.HTTPError as exc:
        log.warning("invitation_failed", service=service, error=type(exc).__name__)
        raise InvitationError(service, None) from None


def _refused(service: str, status: int) -> InvitationError:
    log.warning("invitation_failed", service=service, status=status)
    return InvitationError(service, status)


def _error_code(response: httpx.Response) -> str | None:
    try:
        answer = response.json()
    except ValueError:
        return None
    return answer.get("error_code") if isinstance(answer, dict) else None


def inviter(settings: Settings) -> Inviter | None:
    """Return the factory's inviter; None unless Supabase, its secret key, Resend's key and the UI's URL are all set."""
    supabase, email = settings.supabase, settings.email
    if not (supabase.url and supabase.secret_key and email.resend_api_key and settings.ui.url):
        return None
    return Inviter(
        supabase_url=supabase.url,
        secret_key=supabase.secret_key.get_secret_value(),
        resend_api_key=email.resend_api_key.get_secret_value(),
        sender=email.sender,
        ui_url=settings.ui.url,
    )

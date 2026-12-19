"""
Invitations (`docs/spec/access.md`, Sign-in is GitHub, by invitation): an account on Supabase, then fact's email.

`POST /api/v1/invitations` creates the account on a fake Supabase and sends fact's invitation through a fake Resend,
both served by an `httpx.MockTransport`.

Who may invite is the route matrix's (`route_matrix_oracle`, `Rule.ADMIN`).
"""

import json
import logging
from http import HTTPStatus
from pathlib import Path
from typing import Any

import httpx
import pytest
from fact.api.invitations.emails import supabase_templates
from fact.api.invitations.inviter import RESEND_URL, Inviter
from fact.core.audit_models import AuditEntry
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from people import admin_cookie, cookie_headers
from sqlalchemy import select
from structlog.testing import capture_logs

SUPABASE = "https://project.supabase.co"
UI = "https://app.example"
SECRET_KEY = "sb_secret_for_tests"  # noqa: S105 - made up
RESEND_KEY = "re_key_for_tests"
ADDRESS = "ada@example.com"
TEMPLATES = Path(__file__).resolve().parents[2] / "deploy" / "supabase" / "emails"


class FakeServices:
    """Supabase Auth's admin users and Resend's emails, with what each holds; `down` names one that answers 500."""

    def __init__(self) -> None:
        self.accounts: dict[str, dict[str, Any]] = {}
        self.emails: list[dict[str, Any]] = []
        self.down: str | None = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if str(request.url) == f"{SUPABASE}/auth/v1/admin/users":
            return self._account(request, body)
        assert str(request.url) == RESEND_URL
        assert request.headers["authorization"] == f"Bearer {RESEND_KEY}"
        if self.down == "Resend":
            return httpx.Response(HTTPStatus.INTERNAL_SERVER_ERROR)
        self.emails.append(body)
        return httpx.Response(HTTPStatus.OK, json={"id": f"email-{len(self.emails)}"})

    def _account(self, request: httpx.Request, body: dict[str, Any]) -> httpx.Response:
        assert request.headers["apikey"] == SECRET_KEY
        if self.down == "Supabase":
            return httpx.Response(HTTPStatus.INTERNAL_SERVER_ERROR, json={"msg": f"{body['email']} broke us"})
        if body["email"] in self.accounts:
            error = {"code": 422, "error_code": "email_exists", "msg": "A user with this email address has already"}
            return httpx.Response(HTTPStatus.UNPROCESSABLE_CONTENT, json=error)
        self.accounts[body["email"]] = body
        return httpx.Response(HTTPStatus.OK, json={"id": "user-uuid", "email": body["email"]})


@pytest.fixture
def services(app: FastAPI) -> FakeServices:
    fake = FakeServices()
    app.state.inviter = Inviter(
        SUPABASE, SECRET_KEY, RESEND_KEY, "fact <no-reply@sofact.dev>", UI, httpx.MockTransport(fake)
    )
    return fake


@pytest.fixture
async def admin(app: FastAPI) -> AsyncClient:
    headers = cookie_headers(await admin_cookie(app), origin="http://test")
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test", headers=headers) as client:
        yield client


def _links(html: str) -> set[str]:
    return {href.split('"')[0] for href in html.split('href="')[1:]}


async def _invite(client: AsyncClient) -> httpx.Response:
    return await client.post("/api/v1/invitations", json={"email": ADDRESS})


async def test_an_invitation_creates_a_confirmed_account_and_emails_the_login_page_without_a_token(
    app: FastAPI, admin: AsyncClient, services: FakeServices, caplog: pytest.LogCaptureFixture
) -> None:
    assert (await admin.get("/api/v1/auth/session")).json()["can_invite"] is True
    caplog.set_level(logging.DEBUG)
    with capture_logs() as logs:
        response = await _invite(admin)
    assert response.status_code == HTTPStatus.OK, response.text
    assert response.json() == {"account_created": True}
    assert services.accounts[ADDRESS]["email_confirm"] is True
    [email] = services.emails
    assert email["to"] == [ADDRESS]
    assert _links(email["html"]) == {f"{UI}/login"}  # the one button, no token
    assert f"{UI}/login\n" in email["text"]
    async with app.state.sessions() as session:
        [entry] = await session.scalars(select(AuditEntry))
    logged = f"{logs} {caplog.text} {entry.subject} {entry.detail}"
    assert all(secret not in logged for secret in (ADDRESS, SECRET_KEY, RESEND_KEY))


async def test_inviting_an_address_that_has_an_account_sends_the_email_again(
    admin: AsyncClient, services: FakeServices
) -> None:
    assert (await _invite(admin)).status_code == HTTPStatus.OK
    response = await _invite(admin)
    assert response.status_code == HTTPStatus.OK, response.text
    assert response.json() == {"account_created": False}
    assert len(services.emails) == 2  # noqa: PLR2004 - once per invitation


@pytest.mark.parametrize("service", ["Supabase", "Resend"])
async def test_a_refusal_names_the_service_and_inviting_again_completes_the_invitation(
    admin: AsyncClient, services: FakeServices, service: str
) -> None:
    services.down = service
    with capture_logs() as logs:
        response = await _invite(admin)
    assert response.status_code == HTTPStatus.BAD_GATEWAY
    assert service in response.json()["detail"]
    assert ADDRESS not in f"{logs} {response.text}"
    services.down = None
    assert (await _invite(admin)).status_code == HTTPStatus.OK
    assert ADDRESS in services.accounts
    assert len(services.emails) == 1


async def test_without_the_keys_inviting_is_not_set_up(app: FastAPI, admin: AsyncClient) -> None:
    assert app.state.inviter is None  # the test settings hold neither key
    assert (await admin.get("/api/v1/auth/session")).json()["can_invite"] is False
    response = await _invite(admin)
    assert response.status_code == HTTPStatus.SERVICE_UNAVAILABLE
    assert "not set up" in response.json()["detail"]


def test_supabase_templates_are_committed_as_written_and_only_the_magic_link_signs_in() -> None:
    """Set on Supabase by every deploy: an invitation opens the GitHub sign-in, an admin's magic link signs in."""
    templates = supabase_templates()
    subjects = json.loads((TEMPLATES / "subjects.json").read_text(encoding="utf-8"))
    committed = {
        name: (email["subject"], (TEMPLATES / email["html"]).read_text(encoding="utf-8"))
        for name, email in subjects.items()
    }
    assert committed == {name: (email.subject, email.html) for name, email in templates.items()}, (
        "run `uv run python scripts/supabase_emails.py`"
    )
    assert len(list(TEMPLATES.glob("*.html"))) == len(templates) == 6  # noqa: PLR2004 - Supabase's six, none stale
    assert _links(templates.pop("magic_link").html) == {"{{ .ConfirmationURL }}"}
    for email in templates.values():
        assert _links(email.html) == {"{{ .SiteURL }}/login"}
        assert not any(code in email.html for code in (".ConfirmationURL", ".Token", ".TokenHash"))

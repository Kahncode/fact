"""`fact dev`'s sign-in link against the real API: the CLI's token gets a code, and the link signs a browser in."""

import asyncio
from http import HTTPStatus

import httpx
import pytest
from api_bridge import serve_api
from fact.cli import api_client
from fact.cli.sign_in import SignInLink
from fact.cli.web_dev import ui_url
from fact.core.local_auth import ensure_local_token
from fact.core.settings import Settings


async def test_the_link_is_opened_once_and_signs_the_browser_in(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[str] = []
    logged: list[str] = []
    async with serve_api(settings, monkeypatch) as app:
        link = SignInLink(settings, logged.append, ready=lambda: True, open_url=opened.append)
        await asyncio.to_thread(link)
        await asyncio.to_thread(link)  # asked once
        (url,) = opened
        assert url.startswith(f"{ui_url()}/auth/local?code=")
        assert url in logged[0]
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as browser:
            signed_in = await browser.get(url.removeprefix(ui_url()))
            assert signed_in.status_code == HTTPStatus.SEE_OTHER
            assert (await browser.get("/api/v1/notifications/count")).status_code == HTTPStatus.OK


def test_the_cli_sends_fact_devs_token(settings: Settings) -> None:
    token = ensure_local_token(settings)
    with api_client.make_client(None) as client:
        assert client.headers["authorization"] == f"Bearer {token}"

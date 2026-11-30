"""`fact dev`'s sign-in links against the real API: the CLI's token gets a code per origin, and each signs a browser in."""

import asyncio
from http import HTTPStatus

import httpx
import pytest
from api_bridge import serve_api
from fact.cli.sign_in import SignInLink
from fact.core.settings import Settings

VITE = "http://localhost:5173"
BUILT = "http://127.0.0.1:8000"


async def test_each_origin_gets_its_own_link_and_the_first_is_opened_once(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[str] = []
    logged: list[str] = []
    async with serve_api(settings, monkeypatch) as app:
        link = SignInLink(settings, logged.append, ready=lambda: True, open_url=opened.append, origins=[VITE, BUILT])
        await asyncio.to_thread(link)
        await asyncio.to_thread(link)  # asked once
        assert len(opened) == 1
        assert opened[0].startswith(f"{VITE}/auth/local?code=")
        built = next(line.split(": ", 1)[1] for line in logged if BUILT in line)
        assert built.startswith(f"{BUILT}/auth/local?code=")
        transport = httpx.ASGITransport(app=app)
        for origin, url in ((VITE, opened[0]), (BUILT, built)):  # one code each: neither used up the other
            async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as browser:
                signed_in = await browser.get(url.removeprefix(origin))
                assert signed_in.status_code == HTTPStatus.SEE_OTHER
                assert (await browser.get("/api/v1/notifications", params={"limit": 0})).status_code == HTTPStatus.OK

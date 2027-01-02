"""A fake push service that reads what each browser is sent, and the helpers that sign people in on browsers of theirs."""

import json
from collections.abc import AsyncIterator, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import timedelta
from http import HTTPStatus
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fact.api.push.delivery import deliver
from fact.api.push.web_push import b64url, unb64url
from fact.core.conversation_models import TaskMessage
from fact.core.model_columns import utcnow
from fact.core.models import Notification, Project
from fact.core.push_models import PushCheck
from fact.core.settings import Settings, reset_settings
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from people import cookie_headers, person
from planning_env import FakeTemporal, new_task, planner_settings, planning_app
from sqlalchemy import select, update
from task_repo import PROJECT

DEVICES = "/api/v1/account/devices"
VIEW = "/api/v1/account/views/tab-00000001"
AUTH = b"0123456789abcdef"
SAID = "What an agent said, which no notification quotes"


def browser_id(name: str) -> str:
    """Return the id the browser `name` made for itself."""
    return f"browser-{name}"


async def use(
    client: AsyncClient, browser: str, chat_run_id: str | None = None, *, used_s_ago: float = 0, view: str = VIEW
) -> None:
    """Say that the person has fact before them in `browser`, a chat in view maybe, as its tab `view` does."""
    word = {"browser": browser_id(browser), "chat_run_id": chat_run_id, "used_s_ago": used_s_ago}
    said = await client.put(view, json=word)
    assert said.status_code == HTTPStatus.NO_CONTENT, said.text


def _hkdf(secret: bytes, salt: bytes, info: bytes, length: int) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(secret)


@dataclass
class Browser:
    """One browser's subscription, with the private key only it holds."""

    name: str
    key: ec.EllipticCurvePrivateKey = field(default_factory=lambda: ec.generate_private_key(ec.SECP256R1()))

    @property
    def point(self) -> bytes:
        point = serialization.PublicFormat.UncompressedPoint
        return self.key.public_key().public_bytes(serialization.Encoding.X962, point)

    @property
    def body(self) -> dict:
        endpoint = f"https://fcm.googleapis.com/fcm/send/{self.name}"
        credentials = {"endpoint": endpoint, "p256dh": b64url(self.point), "auth_secret": b64url(AUTH)}
        return {"credentials": credentials, "browser": browser_id(self.name)}

    def read(self, sent: bytes) -> dict:
        """Decrypt a message as the browser does (RFC 8291)."""
        salt, size = sent[:16], sent[20]
        sender, sealed = sent[21 : 21 + size], sent[21 + size :]
        shared = self.key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), sender))
        secret = _hkdf(shared, AUTH, b"WebPush: info\x00" + self.point + sender, 32)
        key = _hkdf(secret, salt, b"Content-Encoding: aes128gcm\x00", 16)
        nonce = _hkdf(secret, salt, b"Content-Encoding: nonce\x00", 12)
        return json.loads(AESGCM(key).decrypt(nonce, sealed, None).removesuffix(b"\x02"))


@dataclass
class PushService:
    """Holds the messages each of `browsers` was sent, signed with `public_key`, or answers `status` instead."""

    public_key: str
    browsers: dict[str, Browser] = field(default_factory=dict)
    sent: list[tuple[str, dict]] = field(default_factory=list)
    status: HTTPStatus = HTTPStatus.CREATED

    def __call__(self, request: httpx.Request) -> httpx.Response:
        token, key = request.headers["authorization"].removeprefix("vapid t=").split(", k=")
        assert key == self.public_key
        signer = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), unb64url(key))
        jwt.decode(token, signer, algorithms=["ES256"], audience="https://fcm.googleapis.com")
        if self.status is HTTPStatus.CREATED:
            name = urlsplit(str(request.url)).path.rsplit("/", 1)[-1]
            self.sent.append((name, self.browsers[name].read(request.content)))
        return httpx.Response(self.status)

    def take(self) -> list[tuple[str, dict]]:
        """Return what was sent since the last call, as (browser, message)."""
        taken, self.sent = self.sent, []
        return taken


def fake_service(app: FastAPI) -> PushService:
    service = PushService(app.state.push.public_key)
    app.state.push.transport = httpx.MockTransport(service)
    return service


async def roles_count(app: FastAPI, projects: Iterable[str]) -> None:
    """Make `projects` not internal, so a person's role on them counts: each start of a dev environment's API makes them so."""
    async with app.state.sessions() as session, session.begin():
        await session.execute(update(Project).where(Project.name.in_(projects)).values(internal=False))


async def signed_in(app: FastAPI, name: str, roles: dict[str, str]) -> AsyncClient:
    """Return a client signed in as a new person with `roles`, their GitHub login their name."""
    await roles_count(app, roles)
    headers = cookie_headers(await person(app, name, roles, login=name), "http://test")
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test", headers=headers)


async def turn_on(service: PushService, client: AsyncClient, name: str) -> int:
    """Turn Notify this device on in a new browser of the person; return the device's id."""
    browser = service.browsers[name] = Browser(name)
    added = await client.post(DEVICES, json=browser.body)
    assert added.status_code == HTTPStatus.CREATED, added.text
    return added.json()["id"]


async def notify(client: AsyncClient, notification_type: str, title: str, **more: str) -> int:
    body = {"notification_type": notification_type, "title": title, "dedupe_key": title, "project": PROJECT, **more}
    created = await client.post("/api/v1/notifications", json=body)
    assert created.status_code == HTTPStatus.CREATED, created.text
    return created.json()["id"]


async def after_a_minute(app: FastAPI, minutes: float = 1) -> None:
    """Do what is due once `minutes` passed since what happened: its moments are moved back instead of waiting."""
    past = timedelta(minutes=minutes)
    async with app.state.sessions() as session, session.begin():
        for item in await session.scalars(select(Notification)):
            item.created_at -= past
        for message in await session.scalars(select(TaskMessage)):
            message.at -= past
    async with app.state.sessions() as session, session.begin():  # apart: the first asks for checks of its own
        for check in await session.scalars(select(PushCheck)):
            check.due_at -= past
    await deliver(app.state)


async def say(client: AsyncClient, run_id: str, key: str, author_type: str = "agent", author: str = "Plan") -> None:
    """Record a message of a chat, said now."""
    body = {"author_type": author_type, "author": author, "source": "session", "body": SAID, "at": utcnow().isoformat()}
    said = await client.put(f"/api/v1/runs/{run_id}/messages/{key}", json=body)
    assert said.status_code == HTTPStatus.OK, said.text


async def start_chat(client: AsyncClient, title: str = "Export runs") -> tuple[str, str]:
    """Start a chat Ada wrote in; return its run and task key."""
    started = await new_task(client, title)
    await say(client, started["run"]["run_id"], "m1", "person", "ada")
    return started["run"]["run_id"], started["key"]


async def resolve(app: FastAPI, *ids: int) -> None:
    async with app.state.sessions() as session, session.begin():
        for item in await session.scalars(select(Notification).where(Notification.id.in_(ids))):
            item.resolved_at = item.created_at
    await deliver(app.state)


@pytest.fixture
def settings(tmp_path: Path, acme_home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    yield planner_settings(tmp_path, acme_home, monkeypatch)
    reset_settings()


@pytest.fixture
async def app(settings: Settings) -> AsyncIterator[FastAPI]:
    async with planning_app(settings, FakeTemporal()) as application:
        yield application


@pytest.fixture
def service(app: FastAPI) -> PushService:
    return fake_service(app)


@pytest.fixture
async def ada(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with await signed_in(app, "ada", {PROJECT: "member"}) as person:
        yield person

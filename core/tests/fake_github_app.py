"""A fake GitHub answering the endpoints `GitHubApp` uses, a settable clock and the fixtures of the GitHub App tests."""

import asyncio
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fact.core.github import GitHubApp

APP_ID = 4242
INSTALLATION_ID = 777
BOT_USER_ID = 9001
NOW = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)


def make_rsa_key() -> tuple[str, rsa.RSAPublicKey]:
    """Throwaway RSA key: the private PEM and its public key."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    return pem, key.public_key()


@dataclass
class FakeGitHub:
    """Answers the endpoints `GitHubApp` uses. Each minted token is distinct: `ghs_secret_<n>`."""

    token_ttl: timedelta = timedelta(hours=1)
    installed: set[str] = field(default_factory=lambda: {"kahncode/fact"})
    requests: list[httpx.Request] = field(default_factory=list)
    minted: list[str] = field(default_factory=list)
    page_size: int = 100  # of `/installation/repositories`
    more_installations: list[int] = field(default_factory=list)  # listed besides INSTALLATION_ID, with no repository
    suspended: set[int] = field(default_factory=set)  # installations whose tokens are refused
    public: set[str] = field(default_factory=set)  # installed repositories that are public; the others are private

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    async def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        await asyncio.sleep(0)  # yield like real I/O, so concurrent callers interleave
        path = request.url.path
        if path == "/app":
            return httpx.Response(200, json={"id": APP_ID, "slug": "fact-factory", "name": "fact factory"})
        if path.startswith("/repos/") and path.endswith("/installation"):
            repo = path.removeprefix("/repos/").removesuffix("/installation").lower()
            if repo not in self.installed:
                return httpx.Response(404, json={"message": "Not Found"})
            return httpx.Response(200, json={"id": INSTALLATION_ID, "account": {"login": "Kahncode"}})
        if path.startswith("/app/installations/") and path.endswith("/access_tokens") and request.method == "POST":
            return self._mint(int(path.split("/")[3]), json.loads(request.content or b"{}").get("repositories", []))
        if path == "/users/fact-factory[bot]":
            return httpx.Response(200, json={"id": BOT_USER_ID, "login": "fact-factory[bot]"})
        return self._listing(request)

    def _mint(self, installation_id: int, repositories: list[str]) -> httpx.Response:
        if installation_id in self.suspended:
            return httpx.Response(403, json={"message": "This installation has been suspended"})
        if installation_id != INSTALLATION_ID:
            return httpx.Response(404, json={"message": "Not Found"})
        if any(f"kahncode/{name}".lower() not in self.installed for name in repositories):
            message = "There is at least one repository that does not exist or is not accessible"
            return httpx.Response(422, json={"message": message})
        token = f"ghs_secret_{len(self.minted)}"
        self.minted.append(token)
        expires = (NOW + self.token_ttl).isoformat().replace("+00:00", "Z")
        return httpx.Response(201, json={"token": token, "expires_at": expires})

    def _listing(self, request: httpx.Request) -> httpx.Response:
        """Answer the listings of the App's installations and of its one installation's repositories, and a repository."""
        repo = request.url.path.removeprefix("/repos/").lower()
        if request.url.path.startswith("/repos/") and repo.count("/") == 1:
            visibility = "public" if repo in self.public else "private"
            return httpx.Response(
                200, json={"full_name": repo, "private": repo not in self.public, "visibility": visibility}
            )
        if request.url.path == "/app/installations":
            listed = [INSTALLATION_ID, *self.more_installations]
            return httpx.Response(200, json=[{"id": i, "account": {"login": "Kahncode"}} for i in listed])
        if request.url.path == "/installation/repositories":
            page = int(request.url.params.get("page", "1"))
            start = (page - 1) * self.page_size
            names = sorted(self.installed)[start : start + self.page_size]
            next_url = request.url.copy_set_param("page", page + 1)
            more = start + self.page_size < len(self.installed)
            headers = {"Link": f'<{next_url}>; rel="next"'} if more else {}
            return httpx.Response(200, json={"repositories": [{"full_name": n} for n in names]}, headers=headers)
        return httpx.Response(404, json={"message": "Not Found"})

    def paths(self) -> list[str]:
        return [f"{r.method} {r.url.path}" for r in self.requests]


class Clock:
    def __init__(self, now: datetime = NOW) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture(scope="module")
def rsa_key() -> tuple[str, rsa.RSAPublicKey]:
    return make_rsa_key()


@pytest.fixture
def fake() -> FakeGitHub:
    return FakeGitHub()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def gh(rsa_key: tuple[str, rsa.RSAPublicKey], fake: FakeGitHub, clock: Clock) -> GitHubApp:
    return GitHubApp(APP_ID, rsa_key[0], api_url="https://gh.test", transport=fake.transport, clock=clock)

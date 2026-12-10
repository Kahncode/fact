"""
A stateful fake of the GitHub API for the push and PR steps: tokens, the repository, its branches and its PRs.

Each write token it mints is new (`WRITE_TOKEN` and a number), as the API mints one per push; a revoked token
(`DELETE /installation/token`) is refused from then on, with 401 as GitHub answers.
"""

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fact.core.github import GitHubApp
from fact.core.github.run_access import PERMISSIONS, Access

FULL_NAME = "acme/widget"
READ_TOKEN = "ghs_changeset_read_41"  # noqa: S105 - fake
WRITE_TOKEN = "ghs_changeset_write_42"  # noqa: S105 - fake
BOT_ID = 4321
PR_NUMBER = 12
BRANCH_REF = f"/repos/{FULL_NAME}/git/ref/heads/"


def private_key() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()


@dataclass
class AppRunGitHub:
    """A runner's GitHub (`fact.worker.run_github.RunGitHub`) minting from an App, as the API does for it."""

    app: GitHubApp
    read: dict[str, list[str]] = field(default_factory=dict)  # run -> the read tokens it gave

    async def token(self, run_id: str, repositories: Sequence[str], access: Access) -> str:
        fresh = access == "write"  # as the API mints them
        token = (await self.app.repositories_token(repositories, PERMISSIONS[access], fresh=fresh)).token
        if access == "read" and token not in self.read.setdefault(run_id, []):
            self.read[run_id].append(token)
        return token

    async def revoke(self, token: str) -> None:
        await self.app.revoke_token(token)

    def held(self) -> dict[str, str]:
        return {}

    def held_tokens(self, run_id: str) -> list[str]:
        return list(self.read.get(run_id, []))

    async def identity(self) -> tuple[str, str]:
        bot = await self.app.bot_identity()
        return bot.name, bot.email


@dataclass
class FakeGitHub:
    """`branch_sha` reads a branch's head from the bare repository standing in for GitHub's; None when it has none."""

    branch_sha: Callable[[str], str | None]
    open_prs: list[dict] = field(default_factory=list)
    requests: list[tuple[str, str, dict | None]] = field(default_factory=list)
    reject_create: bool = False  # answer 422 like GitHub does for a branch with no commits
    refuse_revoke: bool = False  # answer 502 to a revocation
    write_tokens: list[str] = field(default_factory=list)  # minted, in order
    revoked: list[str] = field(default_factory=list)

    def app(self, key: str) -> GitHubApp:
        return GitHubApp(1, key, api_url="https://gh.test", transport=httpx.MockTransport(self.handle))

    def posted_prs(self) -> list[dict]:
        return [b for m, p, b in self.requests if m == "POST" and p.endswith("/pulls") and b]

    async def handle(self, request: httpx.Request) -> httpx.Response:  # noqa: PLR0911
        path, method = request.url.path, request.method
        body = json.loads(request.content) if request.content else None
        self.requests.append((method, path, body))
        if (refused := self._token_use(request)) is not None:
            return refused
        if path == "/app":
            return httpx.Response(200, json={"id": 1, "slug": "fact", "name": "fact"})
        if path == "/users/fact[bot]":
            return httpx.Response(200, json={"id": BOT_ID})
        if path == f"/repos/{FULL_NAME}/installation":
            return httpx.Response(200, json={"id": 7, "account": {"login": "acme"}})
        if path == "/app/installations/7/access_tokens":
            write = (body or {}).get("permissions", {}).get("contents") == "write"
            token = f"{WRITE_TOKEN}_{len(self.write_tokens)}" if write else READ_TOKEN
            if write:
                self.write_tokens.append(token)
            return httpx.Response(201, json={"token": token, "expires_at": "2099-01-01T00:00:00Z"})
        if path == f"/repos/{FULL_NAME}":
            return httpx.Response(200, json={"default_branch": "main", "html_url": f"https://github.com/{FULL_NAME}"})
        if path.startswith(BRANCH_REF) and method == "GET":
            sha = self.branch_sha(path.removeprefix(BRANCH_REF))
            if sha is None:
                return httpx.Response(404, json={"message": "Not Found"})
            return httpx.Response(200, json={"object": {"sha": sha, "type": "commit"}})
        return self._pulls(path, method, request)

    def _token_use(self, request: httpx.Request) -> httpx.Response | None:
        """Refuse a revoked token, and revoke one; None for any other request."""
        bearer = request.headers.get("Authorization", "").removeprefix("Bearer ")
        if bearer in self.revoked:
            return httpx.Response(401, json={"message": "Bad credentials"})
        if request.url.path != "/installation/token" or request.method != "DELETE":
            return None
        if self.refuse_revoke:
            return httpx.Response(502, json={"message": "Server Error"})
        self.revoked.append(bearer)
        return httpx.Response(204)

    def _pulls(self, path: str, method: str, request: httpx.Request) -> httpx.Response:
        if path == f"/repos/{FULL_NAME}/pulls" and method == "GET":
            assert request.url.params["base"] == "main"
            head = request.url.params["head"].removeprefix("acme:")
            return httpx.Response(200, json=[pr for pr in self.open_prs if pr["head"] == head])
        if path == f"/repos/{FULL_NAME}/pulls" and method == "POST" and self.reject_create:
            return httpx.Response(422, json={"message": "No commits between main and the branch"})
        if path == f"/repos/{FULL_NAME}/pulls" and method == "POST":
            head = json.loads(request.content)["head"]
            pr = {"number": PR_NUMBER, "html_url": f"https://github.com/{FULL_NAME}/pull/12", "head": head}
            self.open_prs.append(pr)
            return httpx.Response(201, json=pr)
        if path == f"/repos/{FULL_NAME}/pulls/{PR_NUMBER}" and method == "PATCH":
            return httpx.Response(200, json=self.open_prs[0])
        return httpx.Response(404, json={"message": "Not Found"})

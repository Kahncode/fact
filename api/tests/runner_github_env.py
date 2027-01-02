"""
A fake GitHub App and a runner's pool token, shared by the API tests of the GitHub routes for runners.

Its own module rather than `test_runner_github`: `worker/tests` has a `test_runner_github` too, and both test folders
are on `sys.path`, so a test importing helpers from that name may get the worker's module.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

from fact.api.auth import pool_tokens
from fact.core.github import BotIdentity, GitHubError, Installation, InstallationToken
from fastapi import FastAPI
from project_homes import HomesApp

REPO = "Kahncode/fact"
TOKEN = "ghs_" + "api_minted_31"
T0 = datetime(2026, 1, 1, tzinfo=UTC)


class FakeApp(HomesApp):
    def __init__(self, ungranted: frozenset[str] = frozenset()) -> None:
        self.minted: list[tuple[list[str], dict[str, str]]] = []
        self.fresh: list[bool] = []
        self.ungranted = ungranted  # "<permission>:<level>" the installation lacks: GitHub refuses them with a 422

    async def repositories_token(
        self, full_names: list[str], permissions: dict[str, str], *, fresh: bool = False
    ) -> InstallationToken:
        if any(f"{name}:{level}" in self.ungranted for name, level in permissions.items()):
            msg = "The permissions requested are not granted to this installation."
            raise GitHubError(msg, 422)
        self.minted.append((list(full_names), dict(permissions)))
        self.fresh.append(fresh)
        return InstallationToken(TOKEN, T0 + timedelta(hours=1), Installation(7, "Kahncode"))

    async def bot_identity(self) -> BotIdentity:
        return BotIdentity(slug="fact", name="fact[bot]", email="7+fact[bot]@users.noreply.github.com")


# a config version with nothing in it, as a runner reports one (`PUT .../repositories`): every field is required
EMPTY_VERSION: dict[str, Any] = {
    "repositories": [],
    "base": None,
    "scorers": [],
    "config_version": "v0",
    "chat_choices": [],
}


async def runner_headers(app: FastAPI, pool: str, machine: str = "machine-1") -> dict[str, str]:
    """Return the headers of a runner of `pool`, with a fresh pool token."""
    async with app.state.sessions() as session:
        token = (await pool_tokens.create(session, pool, machine)).token
    return {"Authorization": f"Bearer {token}", "X-Fact-Machine-Id": machine}

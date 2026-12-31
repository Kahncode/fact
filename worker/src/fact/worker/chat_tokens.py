"""
The tokens this runner gets for its chats' turns (`docs/spec/chat-access.md`), each held until it expires.

The value comes in the API's answer alone and goes into the chat's workspace; `held()` gives it to the scrub of
everything the runner uploads (`fact.worker.version_activities`), as `ApiGitHub.held` does for GitHub's.
"""

from collections.abc import Callable
from datetime import UTC, datetime

import httpx
from fact.core.api_paths import api_path


class ChatTokens:
    """The API's `chat-token` route, asked with the runner's own credential."""

    def __init__(
        self, http: httpx.AsyncClient, api_url: str, clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    ) -> None:
        self._http, self._api_url, self._clock = http, api_url, clock
        self._given: dict[tuple[str, int], tuple[str, datetime]] = {}  # (run, person) -> the token and its expiry

    async def token(self, run_id: str, user_id: int) -> str:
        """Return the person's token in the chat; `httpx.HTTPError` when the API does not give it."""
        url = api_path(self._api_url, f"/runner/runs/{run_id}/chat-token")
        response = await self._http.post(url, json={"user_id": user_id})
        response.raise_for_status()
        answer = response.json()
        now = self._clock()
        self._given = {key: given for key, given in self._given.items() if given[1] > now}
        self._given[run_id, user_id] = (answer["token"], datetime.fromisoformat(answer["expires_at"]))
        return answer["token"]

    def held(self) -> dict[str, str]:
        """Every token it was given that has not expired, by name."""
        now = self._clock()
        given = self._given.items()
        return {f"token of person {user} in chat {run}": value for (run, user), (value, end) in given if end > now}

"""The API's GitHub App, reading project `fact`'s home: its `.fact/project.yaml` is this repository's."""

from datetime import UTC, datetime, timedelta

import httpx
from fact.core.github import Installation, InstallationToken, github_client
from fact.core.settings import REPO_ROOT

PROJECT_YAML = ".fact/project.yaml"


def _serve(request: httpx.Request) -> httpx.Response:
    if request.url.path == f"/repos/Kahncode/fact/contents/{PROJECT_YAML}":
        return httpx.Response(200, text=(REPO_ROOT / PROJECT_YAML).read_text("utf-8"))
    return httpx.Response(404, json={"message": "Not Found"})


class HomeApp:
    async def installation_token(self, _full_name: str) -> InstallationToken:
        return InstallationToken("home-token", datetime.now(UTC) + timedelta(hours=1), Installation(7, "Kahncode"))

    def api_client(self, token: str | None) -> httpx.AsyncClient:
        return github_client(token, api_url="https://gh.test", transport=httpx.MockTransport(_serve))

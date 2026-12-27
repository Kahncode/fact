"""
A runner's read token of a project's home or base, asked of the API once GitHub refused git without one.

`POST /api/v1/runner/projects/{project}/base-token` mints it, `contents: read` and narrowed to that one repository
(`fact.api.routers.runner_bases`); `fact.worker.remote_git` runs git with it.
"""

from collections.abc import Awaitable, Callable
from urllib.parse import quote

import httpx
from fact.core.api_paths import api_path
from fact.worker.load_errors import WorkflowLoadError

ReadToken = Callable[[str, str], Awaitable[str | None]]  # (project, `owner/name`) to a read token, None: refused


def api_read_token(http: httpx.AsyncClient, api_url: str) -> ReadToken:
    """Ask the API for a read token of a project's home or base (its runner's route); None when it refuses."""

    async def token(project: str, repository: str) -> str | None:
        url = api_path(api_url, f"/runner/projects/{quote(project, safe='')}/base-token")
        try:
            response = await http.post(url, json={"repository": repository})
        except httpx.HTTPError as exc:  # the API restarting: a `machine` failure, tried again next round
            msg = f"cannot ask the API for a read token of {repository}: {exc}"
            raise WorkflowLoadError(msg) from exc
        if response.status_code in {403, 404, 503}:
            return None
        if response.is_error:
            msg = f"cannot ask the API for a read token of {repository}: {response.status_code} {response.text}"
            raise WorkflowLoadError(msg)
        return str(response.json()["token"])

    return token

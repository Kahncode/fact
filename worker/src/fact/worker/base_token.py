"""A runner's read token of a project's base, asked of the API when git was refused without one (`fact.worker.bases`)."""

from urllib.parse import quote

import httpx
from fact.core.api_paths import api_path
from fact.worker.bases import BaseToken
from fact.worker.load_errors import WorkflowLoadError


def api_base_token(http: httpx.AsyncClient, api_url: str) -> BaseToken:
    """Ask the API for a read token of a project's base (its runner's route); None when it refuses."""

    async def token(project: str, base: str) -> str | None:
        url = api_path(api_url, f"/runner/projects/{quote(project, safe='')}/base-token")
        try:
            response = await http.post(url, json={"repository": base})
        except httpx.HTTPError as exc:  # the API restarting: a `machine` failure, tried again next round
            msg = f"cannot ask the API for a token of the base {base}: {exc}"
            raise WorkflowLoadError(msg) from exc
        if response.status_code in {403, 404, 503}:
            return None
        if response.is_error:
            msg = f"cannot ask the API for a token of the base {base}: {response.status_code} {response.text}"
            raise WorkflowLoadError(msg)
        return str(response.json()["token"])

    return token

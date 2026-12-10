"""
A new config version's repositories, recorded by the API before the control worker serves it.

`admit` sends the repositories the version's `.fact/project.yaml` lists to `PUT /api/v1/projects/{project}/repositories`
(`fact.api.routers.project_repositories`), which records them: one the version adds waits for an admin of it to confirm
it in the project's Settings, and no run gets a token for it until then (`docs/spec/19-cloud.md`, A repository is
confirmed once), so the version is served all the same. A call that fails (the API restarting) decides nothing: a
`machine` failure, the version tried again next round.
"""

from urllib.parse import quote

import httpx
from fact.core.refusals import RefusalClass
from fact.worker.load_errors import LOAD, WorkflowLoadError
from fact.worker.loader import ProjectWorkflows


async def admit(http: httpx.AsyncClient, api_url: str, version: ProjectWorkflows) -> None:
    """Have the API record the version's repositories; `WorkflowLoadError` when it cannot now."""
    url = f"{api_url.rstrip('/')}/api/v1/projects/{quote(version.project, safe='')}/repositories"
    body = {"repositories": [r.model_dump(mode="json") for r in version.repositories]}
    try:
        response = await http.put(url, json=body)
    except httpx.HTTPError as exc:
        raise _refused(version, f"cannot record the repositories of {version.project}'s new version: {exc}") from exc
    if response.is_error:
        msg = (
            f"cannot record the repositories of {version.project}'s new version: {response.status_code} {response.text}"
        )
        raise _refused(version, msg)


def _refused(version: ProjectWorkflows, message: str) -> WorkflowLoadError:
    error = WorkflowLoadError(message, home_sha=version.home_sha, refusal_class=RefusalClass.MACHINE, cause=LOAD)
    error.pool = version.pool.name
    return error
